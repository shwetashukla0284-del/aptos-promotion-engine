from __future__ import annotations

from app.domain.cart import CartUnit
from app.domain.money import largest_remainder_allocate
from app.pricing.rules.base import RuleApplication, UnitDiscount, sorted_units


def evaluate_bundle(rule, units: list[CartUnit]) -> RuleApplication | None:
    """BUNDLE: a fixed bundle_price_minor for one of each component SKU
    (qty per component). As many complete bundles are formed as cart
    quantities allow; units are selected earliest-first (deterministic).
    The combined discount (component subtotal - bundle price, across all
    bundles formed) is distributed over the selected units proportional to
    price using the exact largest-remainder method.
    """
    definition = rule.definition
    components: list[dict] = definition["components"]
    bundle_price_minor = int(definition["bundle_price_minor"])

    by_sku: dict[str, list[CartUnit]] = {}
    for u in sorted_units(units):
        by_sku.setdefault(u.sku, []).append(u)

    possible_counts = []
    for comp in components:
        sku = comp["sku"]
        qty = int(comp["qty"])
        available = len(by_sku.get(sku, []))
        possible_counts.append(available // qty if qty > 0 else 0)
    if not possible_counts:
        return None
    num_bundles = min(possible_counts)
    if num_bundles <= 0:
        return None

    selected: list[CartUnit] = []
    cursor: dict[str, int] = {comp["sku"]: 0 for comp in components}
    for _ in range(num_bundles):
        for comp in components:
            sku = comp["sku"]
            qty = int(comp["qty"])
            start = cursor[sku]
            chosen = by_sku[sku][start:start + qty]
            selected.extend(chosen)
            cursor[sku] = start + qty

    component_subtotal = sum(u.unit_price_minor for u in selected)
    total_bundle_charge = bundle_price_minor * num_bundles
    discount_total = component_subtotal - total_bundle_charge
    if discount_total <= 0:
        return None

    weights = [u.unit_price_minor for u in selected]
    parts = largest_remainder_allocate(discount_total, weights)
    unit_discounts = tuple(
        UnitDiscount(u.unit_ref, part) for u, part in zip(selected, parts)
    )

    return RuleApplication(
        rule_code=rule.rule_code,
        rule_type="BUNDLE",
        priority=rule.priority,
        exclusivity_group=rule.exclusivity_group,
        stackable=rule.stackable,
        unit_discounts=unit_discounts,
        explanation=(
            f"{num_bundles} bundle(s) at {bundle_price_minor} minor units each "
            f"(saved {discount_total})"
        ),
        details={"num_bundles": num_bundles, "bundle_price_minor": bundle_price_minor},
    )
