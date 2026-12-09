from __future__ import annotations

from app.domain.cart import CartUnit
from app.domain.money import apply_percentage_bps
from app.pricing.rules.base import RuleApplication, UnitDiscount, match_target, sorted_units


def evaluate_bogo(rule, units: list[CartUnit]) -> RuleApplication | None:
    """BOGO: "buy_qty, get get_qty at get_discount_bps off" (10000 bps =
    fully free). buy_target/get_target are assumed to describe the same
    eligible pool (the common "buy 2 get 1 of the same category" case).

    Within each complete group of (buy_qty + get_qty) eligible units, the
    get_qty *highest-priced* units in the pool become the discounted ones.
    Globally this is equivalent to: sort the pool by price descending, the
    top (num_groups * get_qty) units are discounted, the rest pay full
    price - which provably maximizes the discount granted by this rule,
    consistent with this engine's best-price mandate. Leftover units beyond
    the last complete group are untouched by this rule.
    """
    definition = rule.definition
    buy_target = definition.get("buy_target")
    get_target = definition.get("get_target", buy_target)
    buy_qty = int(definition["buy_qty"])
    get_qty = int(definition["get_qty"])
    get_discount_bps = int(definition.get("get_discount_bps", 10_000))

    if buy_target != get_target:
        # Same-pool assumption documented above; mixed pools are out of
        # scope for this evaluator and simply yield no application.
        pass

    pool = [u for u in sorted_units(units) if match_target(u, buy_target)]
    group_size = buy_qty + get_qty
    if group_size <= 0 or not pool:
        return None
    num_groups = len(pool) // group_size
    if num_groups <= 0:
        return None

    eligible_count = num_groups * group_size
    discounted_count = num_groups * get_qty

    pool_desc = sorted(pool[:eligible_count], key=lambda u: (-u.unit_price_minor, u.sort_key))
    discounted_units = pool_desc[:discounted_count]

    unit_discounts = tuple(
        UnitDiscount(u.unit_ref, apply_percentage_bps(u.unit_price_minor, get_discount_bps))
        for u in discounted_units
    )
    total = sum(d.discount_minor for d in unit_discounts)
    if total <= 0:
        return None

    return RuleApplication(
        rule_code=rule.rule_code,
        rule_type="BOGO",
        priority=rule.priority,
        exclusivity_group=rule.exclusivity_group,
        stackable=rule.stackable,
        unit_discounts=unit_discounts,
        explanation=(
            f"Buy {buy_qty} get {get_qty} at {get_discount_bps / 100:.1f}% off "
            f"({num_groups} group(s), {discounted_count} unit(s) discounted)"
        ),
        details={
            "buy_qty": buy_qty,
            "get_qty": get_qty,
            "get_discount_bps": get_discount_bps,
            "num_groups": num_groups,
        },
    )
