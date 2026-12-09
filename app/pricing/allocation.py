"""Combines the winning set of RuleApplications into a final per-unit price.

Multiple *stackable* rules may touch the same unit; their discounts sum, but
are capped so a unit's price never goes negative. If capping is needed, the
contributing rules' shares are scaled down using the exact largest-remainder
method (never floats) so the per-rule breakdown in the explanation still
sums exactly to the capped total - ties broken by rule_code, so the result
is reproducible.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.domain.cart import CartUnit
from app.domain.money import largest_remainder_allocate
from app.pricing.rules.base import RuleApplication


@dataclass(frozen=True)
class UnitPricing:
    unit_ref: str
    unit_price_minor: int
    discount_minor: int
    final_price_minor: int
    contributions: tuple[tuple[str, int], ...]  # (rule_code, discount_minor), sorted by rule_code


@dataclass(frozen=True)
class AllocationResult:
    units: tuple[UnitPricing, ...]
    subtotal_minor: int
    discount_minor: int
    total_minor: int


def allocate(units: list[CartUnit], applications: list[RuleApplication]) -> AllocationResult:
    unit_by_ref = {u.unit_ref: u for u in units}
    per_unit_contribs: dict[str, list[tuple[str, int]]] = {u.unit_ref: [] for u in units}

    for app_ in applications:
        for ud in app_.unit_discounts:
            per_unit_contribs[ud.unit_ref].append((app_.rule_code, ud.discount_minor))

    unit_pricings: list[UnitPricing] = []
    for unit in sorted(units, key=lambda u: u.sort_key):
        contribs = sorted(per_unit_contribs[unit.unit_ref], key=lambda c: c[0])
        raw_total = sum(d for _, d in contribs)
        capped_total = min(raw_total, unit.unit_price_minor)

        if raw_total > 0 and capped_total < raw_total:
            weights = [d for _, d in contribs]
            parts = largest_remainder_allocate(capped_total, weights)
            contribs = [(code, part) for (code, _), part in zip(contribs, parts)]

        final_discount = sum(d for _, d in contribs)
        unit_pricings.append(
            UnitPricing(
                unit_ref=unit.unit_ref,
                unit_price_minor=unit.unit_price_minor,
                discount_minor=final_discount,
                final_price_minor=unit.unit_price_minor - final_discount,
                contributions=tuple(contribs),
            )
        )

    subtotal = sum(u.unit_price_minor for u in units)
    discount = sum(up.discount_minor for up in unit_pricings)
    total = subtotal - discount
    return AllocationResult(
        units=tuple(unit_pricings),
        subtotal_minor=subtotal,
        discount_minor=discount,
        total_minor=total,
    )
