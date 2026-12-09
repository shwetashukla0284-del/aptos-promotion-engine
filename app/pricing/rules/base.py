"""Shared types and helpers for rule evaluators.

Each rule evaluator inspects the full cart in isolation (as if no other
promotion existed) and produces at most one deterministic `RuleApplication`
candidate - which specific units it would touch and how much discount it
would grant. The Branch & Bound optimizer (app/pricing/optimizer) then
decides which subset of these independently-generated candidates to keep,
enforcing exclusivity groups and non-stackable unit conflicts.

This split keeps each rule type's internal unit-selection logic simple and
independently testable, while the optimizer owns the cross-rule combination
problem that actually defines "best price".
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.domain.cart import CartUnit


@dataclass(frozen=True)
class UnitDiscount:
    unit_ref: str
    discount_minor: int


@dataclass(frozen=True)
class RuleApplication:
    rule_code: str
    rule_type: str
    priority: int
    exclusivity_group: str | None
    stackable: bool
    unit_discounts: tuple[UnitDiscount, ...]
    explanation: str
    details: dict[str, Any] = field(default_factory=dict)

    @property
    def affected_unit_refs(self) -> frozenset[str]:
        return frozenset(d.unit_ref for d in self.unit_discounts)

    @property
    def total_discount_minor(self) -> int:
        return sum(d.discount_minor for d in self.unit_discounts)


def match_target(unit: CartUnit, target: dict | None) -> bool:
    """Empty/missing target == matches everything. Otherwise matches if the
    unit's SKU or category is explicitly listed."""
    if not target:
        return True
    skus = target.get("skus") or []
    categories = target.get("categories") or []
    if not skus and not categories:
        return True
    return unit.sku in skus or unit.category_id in categories


def sorted_units(units: list[CartUnit]) -> list[CartUnit]:
    """Canonical deterministic ordering used by every rule evaluator:
    earliest line, then earliest unit index within the line."""
    return sorted(units, key=lambda u: u.sort_key)
