"""Per-customer eligibility: Nth-visit-in-a-month and
once-per-customer-per-N-days promotions, enforced in a way that is safe
when multiple application replicas write concurrently.

Both operations below follow the same pattern: an idempotent UPSERT to
guarantee a row exists, followed by an atomic `UPDATE ... WHERE <condition
that must still hold>`. The WHERE clause is re-evaluated by the database
after acquiring the row lock, so of two concurrent replicas racing on the
same (customer, rule) or (customer, month) row, only one can ever see the
condition hold and win - the other gets rowcount 0 and is correctly
rejected. No in-process locking or distributed lock service is needed;
correctness comes from the database's own row-level locking.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.db.models import CustomerMonthlyVisit, CustomerRedemption
from app.pricing.compiled import CompiledRule


def _upsert_noop(db: Session, model, defaults: dict, **keys) -> None:
    """Insert a row with `defaults` if one matching `keys` doesn't exist yet.
    Dialect-aware so it works on both SQLite (tests/dev) and Postgres (prod).
    """
    bind = db.get_bind()
    dialect = bind.dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        stmt = pg_insert(model).values(**keys, **defaults)
        stmt = stmt.on_conflict_do_nothing(index_elements=list(keys.keys()))
    else:
        from sqlalchemy.dialects.sqlite import insert as sqlite_insert
        stmt = sqlite_insert(model).values(**keys, **defaults)
        stmt = stmt.on_conflict_do_nothing(index_elements=list(keys.keys()))
    db.execute(stmt)


def visit_number_eligible(rule: CompiledRule, visit_number_in_month: int | None) -> bool:
    if rule.nth_visit is None:
        return True
    return visit_number_in_month == rule.nth_visit


def increment_monthly_visit(db: Session, *, customer_id: int, now: datetime) -> int:
    """Atomically increments and returns this customer's visit number for
    now's calendar month. Call exactly once per quote-creating request."""
    month_key = now.strftime("%Y-%m")

    _upsert_noop(
        db,
        CustomerMonthlyVisit,
        {"visit_count": 0, "updated_at": now},
        customer_id=customer_id,
        month_key=month_key,
    )
    db.flush()

    stmt = (
        update(CustomerMonthlyVisit)
        .where(
            CustomerMonthlyVisit.customer_id == customer_id,
            CustomerMonthlyVisit.month_key == month_key,
        )
        .values(visit_count=CustomerMonthlyVisit.visit_count + 1, updated_at=now)
    )
    db.execute(stmt)
    db.flush()

    row = (
        db.query(CustomerMonthlyVisit)
        .filter_by(customer_id=customer_id, month_key=month_key)
        .one()
    )
    return row.visit_count


def is_redemption_available(db: Session, *, customer_id: int, rule: CompiledRule, now: datetime) -> bool:
    """Read-only check (no reservation) used during candidate generation,
    so ineligible rules never even enter the optimizer's search space."""
    if not rule.has_per_customer_limit():
        return True
    row = (
        db.query(CustomerRedemption)
        .filter_by(customer_id=customer_id, rule_code=rule.rule_code)
        .one_or_none()
    )
    if row is None:
        return True
    if rule.cooldown_days is not None:
        cutoff = now - timedelta(days=rule.cooldown_days)
        if row.last_redeemed_at > cutoff:
            return False
    if rule.max_uses_per_customer is not None:
        if row.use_count >= rule.max_uses_per_customer:
            return False
    return True


def reserve_redemption(
    db: Session, *, customer_id: int, rule: CompiledRule, now: datetime, quote_id: int
) -> bool:
    """Atomically reserves this customer's use of rule.rule_code at `now`.
    Returns True if reserved (eligible), False if blocked. Must be called
    inside the same DB transaction as the quote it protects, only for rules
    actually included in the final chosen combination.
    """
    if not rule.has_per_customer_limit():
        return True

    _upsert_noop(
        db,
        CustomerRedemption,
        {"use_count": 0, "last_redeemed_at": datetime.min, "last_quote_id": None},
        customer_id=customer_id,
        rule_code=rule.rule_code,
    )
    db.flush()

    conditions = [
        CustomerRedemption.customer_id == customer_id,
        CustomerRedemption.rule_code == rule.rule_code,
    ]
    if rule.cooldown_days is not None:
        cutoff = now - timedelta(days=rule.cooldown_days)
        conditions.append(CustomerRedemption.last_redeemed_at <= cutoff)
    if rule.max_uses_per_customer is not None:
        conditions.append(CustomerRedemption.use_count < rule.max_uses_per_customer)

    stmt = (
        update(CustomerRedemption)
        .where(*conditions)
        .values(
            use_count=CustomerRedemption.use_count + 1,
            last_redeemed_at=now,
            last_quote_id=quote_id,
        )
    )
    result = db.execute(stmt)
    db.flush()
    return result.rowcount == 1
