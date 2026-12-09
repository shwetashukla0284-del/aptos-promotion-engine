"""The in-process compiled form of a published rule set.

Compiling once per rule_set_version and caching it keeps the quoting hot
path free of per-request JSON parsing / ORM overhead, which matters at the
30-line-cart / 500-rule / 200rps performance target.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.db.models import PromotionRule, RuleStatus


@dataclass(frozen=True)
class CompiledRule:
    rule_code: str
    rule_type: str
    priority: int
    exclusivity_group: str | None
    stackable: bool
    definition: dict[str, Any]
    nth_visit: int | None
    cooldown_days: int | None
    max_uses_per_customer: int | None
    valid_from: datetime | None
    valid_to: datetime | None

    def is_time_valid(self, now: datetime) -> bool:
        if self.valid_from and now < self.valid_from:
            return False
        if self.valid_to and now > self.valid_to:
            return False
        return True

    def has_per_customer_limit(self) -> bool:
        return self.cooldown_days is not None or self.max_uses_per_customer is not None


@dataclass(frozen=True)
class CompiledRuleSet:
    version_id: int
    rules: tuple[CompiledRule, ...]


def _to_compiled_rule(r: PromotionRule) -> CompiledRule:
    return CompiledRule(
        rule_code=r.rule_code,
        rule_type=r.rule_type.value if hasattr(r.rule_type, "value") else r.rule_type,
        priority=r.priority,
        exclusivity_group=r.exclusivity_group,
        stackable=r.stackable,
        definition=r.definition,
        nth_visit=r.nth_visit,
        cooldown_days=r.cooldown_days,
        max_uses_per_customer=r.max_uses_per_customer,
        valid_from=r.valid_from,
        valid_to=r.valid_to,
    )


def compile_rule_set(version_id: int, db_rules: list[PromotionRule]) -> CompiledRuleSet:
    """`db_rules` must already be the set of PromotionRule rows that are
    members of `version_id` (see app.pricing.rule_repository for the
    membership query) - this function only shapes them into the
    lightweight in-process form used by the pricing hot path."""
    compiled = tuple(
        _to_compiled_rule(r) for r in db_rules if r.status == RuleStatus.PUBLISHED
    )
    return CompiledRuleSet(version_id=version_id, rules=compiled)


def compile_arbitrary_rules(label: int, db_rules: list[PromotionRule]) -> CompiledRuleSet:
    """For analytics that must inspect rules regardless of status (e.g.
    the conflict analyzer on a DRAFT set, Feature A) - no PUBLISHED
    filter, and `label` is just an identifying number for the result, not
    a real rule_set_version_id. Never used on the real pricing/quoting
    path, which only ever prices against a genuine published version."""
    compiled = tuple(_to_compiled_rule(r) for r in db_rules)
    return CompiledRuleSet(version_id=label, rules=compiled)
