"""DB access for rule authoring, version membership, and atomic
publishing. This is the only module that writes PromotionRule/RuleSetVersion
rows, and it never mutates a row that has already been published."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import PromotionRule, RuleSetVersion, RuleStatus, rule_set_version_members
from app.pricing.engine import invalidate_rule_cache


class PublishError(ValueError):
    pass


def rules_for_version(db: Session, version_id: int) -> list[PromotionRule]:
    stmt = (
        select(PromotionRule)
        .join(
            rule_set_version_members,
            rule_set_version_members.c.promotion_rule_id == PromotionRule.id,
        )
        .where(rule_set_version_members.c.rule_set_version_id == version_id)
    )
    return list(db.scalars(stmt).all())


def latest_version_id(db: Session) -> int | None:
    row = db.query(RuleSetVersion).order_by(RuleSetVersion.id.desc()).first()
    return row.id if row else None


def current_draft_rules(db: Session) -> list[PromotionRule]:
    return db.query(PromotionRule).filter(PromotionRule.status == RuleStatus.DRAFT).all()


def next_version_number(db: Session, rule_code: str) -> int:
    row = (
        db.query(PromotionRule)
        .filter(PromotionRule.rule_code == rule_code)
        .order_by(PromotionRule.version_number.desc())
        .first()
    )
    return (row.version_number + 1) if row else 1


def create_draft_rule(
    db: Session,
    *,
    rule_code: str,
    name: str,
    rule_type: str,
    definition: dict[str, Any],
    priority: int = 0,
    exclusivity_group: str | None = None,
    stackable: bool = False,
    nth_visit: int | None = None,
    cooldown_days: int | None = None,
    max_uses_per_customer: int | None = None,
    valid_from: datetime | None = None,
    valid_to: datetime | None = None,
) -> PromotionRule:
    """Always inserts a brand new row (the immutable-versions model never
    updates an existing rule row in place, draft or published)."""
    row = PromotionRule(
        rule_code=rule_code,
        version_number=next_version_number(db, rule_code),
        status=RuleStatus.DRAFT,
        name=name,
        rule_type=rule_type,
        definition=definition,
        priority=priority,
        exclusivity_group=exclusivity_group,
        stackable=stackable,
        nth_visit=nth_visit,
        cooldown_days=cooldown_days,
        max_uses_per_customer=max_uses_per_customer,
        valid_from=valid_from,
        valid_to=valid_to,
    )
    db.add(row)
    db.flush()
    return row


def publish_draft_rules(
    db: Session, rule_codes: list[str] | None = None, note: str | None = None
) -> RuleSetVersion:
    """Atomically creates a new RuleSetVersion containing the newly
    published rows for every targeted draft rule_code, plus every other
    rule_code's most recent published row carried forward unchanged. The
    only mutation is the brand-new draft rows' one-time DRAFT->PUBLISHED
    flip; nothing previously published is ever touched. The whole operation
    runs in the caller's transaction, so the new version becomes visible to
    other requests all at once on commit, never partially.
    """
    query = db.query(PromotionRule).filter(PromotionRule.status == RuleStatus.DRAFT)
    if rule_codes is not None:
        query = query.filter(PromotionRule.rule_code.in_(rule_codes))
    drafts = query.all()
    if not drafts:
        raise PublishError("no matching draft rules to publish")

    touched_codes = {d.rule_code for d in drafts}

    prior_version_id = latest_version_id(db)
    carried_forward_rows: list[PromotionRule] = []
    if prior_version_id is not None:
        prior_rules = rules_for_version(db, prior_version_id)
        carried_forward_rows = [r for r in prior_rules if r.rule_code not in touched_codes]

    new_version = RuleSetVersion(note=note)
    db.add(new_version)
    db.flush()

    for row in drafts:
        row.status = RuleStatus.PUBLISHED

    db.flush()

    for row in drafts + carried_forward_rows:
        db.execute(
            rule_set_version_members.insert().values(
                rule_set_version_id=new_version.id, promotion_rule_id=row.id
            )
        )

    db.flush()
    invalidate_rule_cache()
    return new_version
