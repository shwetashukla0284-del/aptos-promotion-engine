from __future__ import annotations

from app.domain.cart import CartUnit
from app.domain.money import largest_remainder_allocate
from app.pricing.rules.base import RuleApplication, UnitDiscount, match_target, sorted_units


def evaluate_fixed(rule, units: list[CartUnit]) -> RuleApplication | None:
    """FIXED: a flat amount_off_minor.

    mode="per_unit": the amount is deducted from every matching unit
    (capped at that unit's price).
    mode="total" (default): the amount is a single discount distributed
    across matching units proportional to price, via the exact
    largest-remainder method, capped at the matched subtotal.
    """
    definition = rule.definition
    target = definition.get("target")
    amount_off_minor = int(definition["amount_off_minor"])
    mode = definition.get("mode", "total")

    matching = [u for u in sorted_units(units) if match_target(u, target)]
    if not matching or amount_off_minor <= 0:
        return None

    if mode == "per_unit":
        unit_discounts = tuple(
            UnitDiscount(u.unit_ref, min(amount_off_minor, u.unit_price_minor))
            for u in matching
        )
    else:
        matched_subtotal = sum(u.unit_price_minor for u in matching)
        capped_total = min(amount_off_minor, matched_subtotal)
        weights = [u.unit_price_minor for u in matching]
        parts = largest_remainder_allocate(capped_total, weights)
        unit_discounts = tuple(
            UnitDiscount(u.unit_ref, part) for u, part in zip(matching, parts)
        )

    total = sum(d.discount_minor for d in unit_discounts)
    if total <= 0:
        return None

    return RuleApplication(
        rule_code=rule.rule_code,
        rule_type="FIXED",
        priority=rule.priority,
        exclusivity_group=rule.exclusivity_group,
        stackable=rule.stackable,
        unit_discounts=unit_discounts,
        explanation=f"Flat {amount_off_minor} minor units off ({mode})",
        details={"amount_off_minor": amount_off_minor, "mode": mode},
    )
