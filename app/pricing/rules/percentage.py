from __future__ import annotations

from app.domain.cart import CartUnit
from app.domain.money import apply_percentage_bps
from app.pricing.rules.base import RuleApplication, UnitDiscount, match_target, sorted_units


def evaluate_percentage(rule, units: list[CartUnit]) -> RuleApplication | None:
    definition = rule.definition
    target = definition.get("target")
    percent_bps = int(definition["percent_bps"])

    matching = [u for u in sorted_units(units) if match_target(u, target)]
    if not matching:
        return None

    unit_discounts = tuple(
        UnitDiscount(u.unit_ref, apply_percentage_bps(u.unit_price_minor, percent_bps))
        for u in matching
    )
    total = sum(d.discount_minor for d in unit_discounts)
    if total <= 0:
        return None

    return RuleApplication(
        rule_code=rule.rule_code,
        rule_type="PERCENTAGE",
        priority=rule.priority,
        exclusivity_group=rule.exclusivity_group,
        stackable=rule.stackable,
        unit_discounts=unit_discounts,
        explanation=(
            f"{percent_bps / 100:.2f}% off {len(matching)} matching unit(s)"
        ),
        details={"percent_bps": percent_bps, "matched_units": len(matching)},
    )
