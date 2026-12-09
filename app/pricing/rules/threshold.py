from __future__ import annotations

from app.domain.cart import CartUnit
from app.domain.money import apply_percentage_bps, largest_remainder_allocate
from app.pricing.rules.base import RuleApplication, UnitDiscount, match_target, sorted_units


def evaluate_threshold(rule, units: list[CartUnit]) -> RuleApplication | None:
    """THRESHOLD: an order-level discount once the (optionally targeted)
    subtotal reaches min_subtotal_minor. Exactly one of discount_bps or
    amount_off_minor must be present in the definition.
    """
    definition = rule.definition
    target = definition.get("target")
    min_subtotal_minor = int(definition["min_subtotal_minor"])
    discount_bps = definition.get("discount_bps")
    amount_off_minor = definition.get("amount_off_minor")

    eligible = [u for u in sorted_units(units) if match_target(u, target)]
    eligible_subtotal = sum(u.unit_price_minor for u in eligible)
    if eligible_subtotal < min_subtotal_minor or not eligible:
        return None

    if discount_bps is not None:
        discount_total = apply_percentage_bps(eligible_subtotal, int(discount_bps))
    else:
        discount_total = min(int(amount_off_minor), eligible_subtotal)

    if discount_total <= 0:
        return None

    weights = [u.unit_price_minor for u in eligible]
    parts = largest_remainder_allocate(discount_total, weights)
    unit_discounts = tuple(
        UnitDiscount(u.unit_ref, part) for u, part in zip(eligible, parts)
    )

    return RuleApplication(
        rule_code=rule.rule_code,
        rule_type="THRESHOLD",
        priority=rule.priority,
        exclusivity_group=rule.exclusivity_group,
        stackable=rule.stackable,
        unit_discounts=unit_discounts,
        explanation=(
            f"Order subtotal {eligible_subtotal} >= threshold {min_subtotal_minor}: "
            f"{discount_total} minor units off"
        ),
        details={"min_subtotal_minor": min_subtotal_minor, "eligible_subtotal": eligible_subtotal},
    )
