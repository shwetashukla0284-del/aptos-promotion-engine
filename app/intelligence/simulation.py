"""Feature C - Advanced Promotion Impact Simulator.

Compares the currently PUBLISHED rule set against a hypothetical set built
from the current DRAFT rules (exactly what publishing them now would
produce - draft rows plus whatever published rules they don't touch,
carried forward unchanged, mirroring app.pricing.rule_repository's own
publish logic without writing anything) - run against the same historical
cart snapshots (real, past, non-preview Quote rows).

Strictly read-only and side-effect-free:
  * Uses app.pricing.engine.price_cart directly, never
    app.pricing.finalize.create_quote - no Quote row, no
    OptimizerDiagnostics row, no redemption reservation is ever written.
  * The "original" figures are the ACTUAL stored values from each
    historical Quote (real collected revenue), never recomputed - this is
    what keeps simulated revenue honestly distinct from actual revenue.
  * Paginated (offset/limit) so a large historical quote table can be
    simulated in batches rather than loaded all at once.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.db.models import Product, PromotionRule, Quote, RuleStatus
from app.domain.cart import cart_from_dict
from app.pricing.compiled import compile_arbitrary_rules
from app.pricing.engine import PricingContext, get_compiled_rule_set, get_published_version_id, price_cart
from app.pricing.rule_repository import rules_for_version


class SimulationError(ValueError):
    pass


def build_draft_rule_set(db: Session, draft_rule_codes: list[str] | None = None):
    """A hypothetical rule set: the targeted draft rows, plus every other
    rule_code's current published row carried forward unchanged - i.e.
    "what the next publish would look like" without publishing it."""
    query = db.query(PromotionRule).filter(PromotionRule.status == RuleStatus.DRAFT)
    if draft_rule_codes is not None:
        query = query.filter(PromotionRule.rule_code.in_(draft_rule_codes))
    drafts = query.all()
    touched_codes = {d.rule_code for d in drafts}

    published_version_id = get_published_version_id(db)
    carried_forward = []
    if published_version_id is not None:
        carried_forward = [
            r for r in rules_for_version(db, published_version_id) if r.rule_code not in touched_codes
        ]

    return compile_arbitrary_rules(-1, drafts + carried_forward)


def _bucket_label(original_minor: int, delta_minor: int) -> str:
    if delta_minor == 0:
        return "unchanged"
    if original_minor == 0:
        return "increased >10%" if delta_minor > 0 else "decreased >10%"
    pct = (delta_minor / original_minor) * 100
    if pct > 10:
        return "increased >10%"
    if pct > 0:
        return "increased 0-10%"
    if pct > -10:
        return "decreased 0-10%"
    return "decreased >10%"


@dataclass
class SimulationResult:
    published_version_id: int
    carts_evaluated: int = 0
    carts_changed: int = 0
    original_revenue_minor: int = 0
    simulated_revenue_minor: int = 0
    original_discount_minor: int = 0
    simulated_discount_minor: int = 0
    customers_affected: int = 0
    largest_increase_minor: int = 0
    largest_decrease_minor: int = 0
    utilization_original: dict[str, int] = field(default_factory=dict)
    utilization_simulated: dict[str, int] = field(default_factory=dict)
    price_change_distribution: dict[str, int] = field(default_factory=dict)
    margin_impact_minor: int | None = None
    margin_impact_available: bool = False
    offset: int = 0
    limit: int = 0
    next_offset: int | None = None

    def average_discount_per_cart_original(self) -> float:
        return self.original_discount_minor / self.carts_evaluated if self.carts_evaluated else 0.0

    def average_discount_per_cart_simulated(self) -> float:
        return self.simulated_discount_minor / self.carts_evaluated if self.carts_evaluated else 0.0

    def to_dict(self) -> dict:
        newly_applied = sorted(set(self.utilization_simulated) - set(self.utilization_original))
        no_longer_applied = sorted(set(self.utilization_original) - set(self.utilization_simulated))
        return {
            "published_version_id": self.published_version_id,
            "carts_evaluated": self.carts_evaluated,
            "carts_changed": self.carts_changed,
            "original_revenue_minor": self.original_revenue_minor,
            "simulated_revenue_minor": self.simulated_revenue_minor,
            "original_discount_minor": self.original_discount_minor,
            "simulated_discount_minor": self.simulated_discount_minor,
            "average_discount_per_cart_original": self.average_discount_per_cart_original(),
            "average_discount_per_cart_simulated": self.average_discount_per_cart_simulated(),
            "promotion_utilization_original": self.utilization_original,
            "promotion_utilization_simulated": self.utilization_simulated,
            "customers_affected": self.customers_affected,
            "largest_increase_minor": self.largest_increase_minor,
            "largest_decrease_minor": self.largest_decrease_minor,
            "price_change_distribution": [
                {"range_label": k, "count": v} for k, v in sorted(self.price_change_distribution.items())
            ],
            "newly_applied_rules": newly_applied,
            "no_longer_applied_rules": no_longer_applied,
            "margin_impact_minor": self.margin_impact_minor,
            "margin_impact_available": self.margin_impact_available,
            "offset": self.offset,
            "limit": self.limit,
            "next_offset": self.next_offset,
        }


def _product_cost_lookup(db: Session) -> dict[str, int] | None:
    rows = db.query(Product).filter(Product.cost_minor.isnot(None)).all()
    if not rows:
        return None
    return {r.sku: r.cost_minor for r in rows}


def simulate(db: Session, *, draft_rule_codes: list[str] | None, offset: int, limit: int) -> SimulationResult:
    published_version_id = get_published_version_id(db)
    if published_version_id is None:
        raise SimulationError("no published rule set version exists yet")
    published_rule_set = get_compiled_rule_set(db, published_version_id)
    draft_rule_set = build_draft_rule_set(db, draft_rule_codes)

    cost_by_sku = _product_cost_lookup(db)
    result = SimulationResult(published_version_id=published_version_id, offset=offset, limit=limit)

    quotes_page = (
        db.query(Quote)
        .filter(Quote.is_preview.is_(False))
        .order_by(Quote.id)
        .offset(offset)
        .limit(limit)
        .all()
    )
    total_quotes = db.query(Quote).filter(Quote.is_preview.is_(False)).count()

    customers_affected: set[int] = set()
    margin_delta_total = 0
    margin_available_for_any = cost_by_sku is not None

    for quote in quotes_page:
        cart = cart_from_dict(quote.cart_snapshot)
        ctx = PricingContext(
            customer_id=quote.customer_id,
            visit_number_in_month=quote.visit_number_in_month,
            now=quote.pricing_now,
        )

        pinned_eligible = {c["rule_code"] for c in quote.result["considered_rules"] if c["eligible"]}
        original_result = price_cart(
            db, cart, published_rule_set, ctx, pinned_eligible_rule_codes=pinned_eligible
        )
        simulated_result = price_cart(db, cart, draft_rule_set, ctx)

        original_total = quote.total_minor
        simulated_total = simulated_result.allocation.total_minor
        delta = simulated_total - original_total

        result.carts_evaluated += 1
        result.original_revenue_minor += original_total
        result.simulated_revenue_minor += simulated_total
        result.original_discount_minor += quote.discount_minor
        result.simulated_discount_minor += simulated_result.allocation.discount_minor

        for code in original_result.selected_rule_codes:
            result.utilization_original[code] = result.utilization_original.get(code, 0) + 1
        for code in simulated_result.selected_rule_codes:
            result.utilization_simulated[code] = result.utilization_simulated.get(code, 0) + 1

        if delta != 0:
            result.carts_changed += 1
            if quote.customer_id is not None:
                customers_affected.add(quote.customer_id)
        result.largest_increase_minor = max(result.largest_increase_minor, delta)
        result.largest_decrease_minor = min(result.largest_decrease_minor, delta)

        bucket = _bucket_label(original_total, delta)
        result.price_change_distribution[bucket] = result.price_change_distribution.get(bucket, 0) + 1

        if cost_by_sku is not None:
            try:
                cost_total = sum(
                    cost_by_sku[line["sku"]] * line["quantity"] for line in quote.cart_snapshot["lines"]
                )
            except KeyError:
                pass  # a line's SKU has no cost data - skip this cart's margin contribution
            else:
                original_margin = original_total - cost_total
                simulated_margin = simulated_total - cost_total
                margin_delta_total += simulated_margin - original_margin

    result.customers_affected = len(customers_affected)
    if margin_available_for_any:
        result.margin_impact_minor = margin_delta_total
        result.margin_impact_available = True

    next_offset = offset + len(quotes_page)
    result.next_offset = next_offset if next_offset < total_quotes else None

    return result
