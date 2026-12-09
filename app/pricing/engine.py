"""Orchestrates one price quote:
candidate generation -> eligibility filtering -> Branch & Bound
optimization -> exact allocation -> explanation trace.

This module is read-only / side-effect-free with respect to the database
(it only reads rules and redemption state) so it can be reused unchanged by
the simulation engine (Feature C), which must never create redemptions.
Actually reserving a redemption happens in app/pricing/finalize.py, only for
real (non-preview) quotes.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import RuleSetVersion
from app.domain.cart import Cart
from app.pricing import eligibility
from app.pricing.allocation import AllocationResult, allocate
from app.pricing.compiled import CompiledRuleSet, compile_rule_set
from app.pricing.explain import RuleConsideration, build_trace
from app.pricing.optimizer.branch_and_bound import OptimizerResult
from app.pricing.optimizer.decompose import optimize_decomposed
from app.pricing.rules import evaluate_rule
from app.pricing.rules.base import RuleApplication

_rule_set_cache: dict[int, CompiledRuleSet] = {}


def get_published_version_id(db: Session) -> int | None:
    row = db.query(RuleSetVersion).order_by(RuleSetVersion.id.desc()).first()
    return row.id if row else None


def get_compiled_rule_set(db: Session, version_id: int) -> CompiledRuleSet:
    """Compiled rule sets are immutable once published, so caching by
    version_id is always safe - including for historical replay of old
    versions. invalidate_rule_cache() is called on every new publish."""
    if settings.rule_cache_enabled and version_id in _rule_set_cache:
        return _rule_set_cache[version_id]
    from app.pricing.rule_repository import rules_for_version  # local import: avoid a cycle

    db_rules = rules_for_version(db, version_id)
    compiled = compile_rule_set(version_id, db_rules)
    if settings.rule_cache_enabled:
        _rule_set_cache[version_id] = compiled
    return compiled


def invalidate_rule_cache() -> None:
    _rule_set_cache.clear()


@dataclass
class PricingContext:
    customer_id: int | None
    visit_number_in_month: int | None
    now: datetime


@dataclass
class PricingResult:
    rule_set_version_id: int
    allocation: AllocationResult
    optimizer_result: OptimizerResult
    trace: dict
    selected_rule_codes: list[str]
    candidates: tuple[RuleApplication, ...]


def _gather_candidates(
    db: Session,
    cart: Cart,
    rule_set: CompiledRuleSet,
    ctx: PricingContext,
    *,
    pinned_eligible_rule_codes: set[str] | None = None,
) -> tuple[list[RuleApplication], list[RuleConsideration]]:
    """`pinned_eligible_rule_codes`, when given, replaces the live
    per-customer cooldown/use-limit DB check with a fixed answer. This is
    used only by historical replay: the DB's redemption state keeps
    changing after a quote is created, so re-querying it would make replay
    non-reproducible. The other eligibility factors (rule time-validity,
    Nth-visit) are already pure functions of immutable/pinned inputs and
    need no override.
    """
    units = cart.units()
    candidates: list[RuleApplication] = []
    considerations: list[RuleConsideration] = []

    for rule in rule_set.rules:
        if not rule.is_time_valid(ctx.now):
            considerations.append(
                RuleConsideration(rule.rule_code, rule.rule_type, False, "outside valid date range", None, False)
            )
            continue

        if not eligibility.visit_number_eligible(rule, ctx.visit_number_in_month):
            considerations.append(
                RuleConsideration(
                    rule.rule_code, rule.rule_type, False,
                    f"requires visit #{rule.nth_visit} in month", None, False,
                )
            )
            continue

        if rule.has_per_customer_limit():
            if pinned_eligible_rule_codes is not None:
                is_eligible = rule.rule_code in pinned_eligible_rule_codes
            elif ctx.customer_id is None:
                is_eligible = False
            else:
                is_eligible = eligibility.is_redemption_available(
                    db, customer_id=ctx.customer_id, rule=rule, now=ctx.now
                )
            if not is_eligible:
                considerations.append(
                    RuleConsideration(
                        rule.rule_code, rule.rule_type, False,
                        "per-customer cooldown/use-limit not satisfied", None, False,
                    )
                )
                continue

        application = evaluate_rule(rule, units)
        if application is None:
            considerations.append(
                RuleConsideration(
                    rule.rule_code, rule.rule_type, True,
                    "no matching/eligible cart units", None, False,
                )
            )
            continue

        candidates.append(application)
        considerations.append(
            RuleConsideration(
                rule.rule_code, rule.rule_type, True, None,
                application.total_discount_minor, False,
            )
        )

    return candidates, considerations


def price_cart(
    db: Session,
    cart: Cart,
    rule_set: CompiledRuleSet,
    ctx: PricingContext,
    *,
    node_budget: int | None = None,
    pinned_eligible_rule_codes: set[str] | None = None,
) -> PricingResult:
    units = cart.units()
    budget = node_budget if node_budget is not None else settings.optimizer_node_budget

    candidates, considerations = _gather_candidates(
        db, cart, rule_set, ctx, pinned_eligible_rule_codes=pinned_eligible_rule_codes
    )

    optimizer_result = optimize_decomposed(candidates, node_budget=budget)
    selected_codes = {a.rule_code for a in optimizer_result.selected}

    considerations = [
        RuleConsideration(c.rule_code, c.rule_type, c.eligible, c.reason_excluded, c.would_discount_minor, True)
        if c.rule_code in selected_codes
        else c
        for c in considerations
    ]

    allocation_result = allocate(units, list(optimizer_result.selected))
    trace = build_trace(considerations, optimizer_result, allocation_result)

    return PricingResult(
        rule_set_version_id=rule_set.version_id,
        allocation=allocation_result,
        optimizer_result=optimizer_result,
        trace=trace,
        selected_rule_codes=sorted(selected_codes),
        candidates=tuple(candidates),
    )
