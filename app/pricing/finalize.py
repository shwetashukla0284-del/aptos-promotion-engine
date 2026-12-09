"""Persists a priced quote as an immutable record, together with its
optimizer diagnostics and (only for real, non-preview quotes) the
per-customer redemption reservations for every rule actually selected -
all within the caller's single DB transaction, so a quote and the
redemption effects it causes are atomic together.

Simulation (Feature C) and any other read-only "what if" check must call
app.pricing.engine.price_cart directly instead of this module, since this
is the only place that writes real redemption state.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.db.models import OptimizerDiagnostics, Quote
from app.domain.cart import Cart, cart_to_dict
from app.pricing import eligibility
from app.pricing.compiled import CompiledRuleSet
from app.pricing.engine import PricingContext, PricingResult, price_cart
from app.pricing.optimizer.branch_and_bound import OptimizerResult


class RedemptionRaceError(RuntimeError):
    """A concurrent replica won the race to redeem a per-customer-limited
    rule between candidate generation and finalization. The caller should
    retry pricing from scratch - eligibility will now correctly exclude
    the rule that was just claimed."""

    def __init__(self, rule_code: str):
        super().__init__(f"redemption for rule {rule_code} was claimed concurrently")
        self.rule_code = rule_code


def _serialize_runner_up(optimizer_result: OptimizerResult) -> dict | None:
    if optimizer_result.runner_up is None:
        return None
    return {
        "rule_codes": sorted(a.rule_code for a in optimizer_result.runner_up),
        "discount_minor": optimizer_result.runner_up_discount_minor,
    }


def create_quote(
    db: Session,
    cart: Cart,
    rule_set: CompiledRuleSet,
    ctx: PricingContext,
    *,
    is_preview: bool,
    node_budget: int | None = None,
) -> tuple[Quote, PricingResult]:
    result = price_cart(db, cart, rule_set, ctx, node_budget=node_budget)

    quote = Quote(
        customer_id=ctx.customer_id,
        rule_set_version_id=rule_set.version_id,
        cart_snapshot=cart_to_dict(cart),
        result=result.trace,
        subtotal_minor=result.allocation.subtotal_minor,
        discount_minor=result.allocation.discount_minor,
        total_minor=result.allocation.total_minor,
        is_preview=is_preview,
        visit_number_in_month=ctx.visit_number_in_month,
        pricing_now=ctx.now,
    )
    db.add(quote)
    db.flush()

    opt = result.optimizer_result
    db.add(
        OptimizerDiagnostics(
            quote_id=quote.id,
            candidate_count=opt.candidate_count,
            valid_combinations_considered=opt.valid_combinations_considered,
            nodes_explored=opt.nodes_explored,
            branches_pruned=opt.branches_pruned,
            pruning_percentage=(
                100.0 * opt.branches_pruned / opt.nodes_explored if opt.nodes_explored else 0.0
            ),
            duration_ms=opt.duration_ms,
            search_budget=opt.search_budget,
            budget_exhausted=opt.budget_exhausted,
            optimal_proven=opt.optimal_proven,
            runner_up=_serialize_runner_up(opt),
        )
    )

    if not is_preview and ctx.customer_id is not None:
        rules_by_code = {r.rule_code: r for r in rule_set.rules}
        for app_ in opt.selected:
            rule = rules_by_code[app_.rule_code]
            if not rule.has_per_customer_limit():
                continue
            reserved = eligibility.reserve_redemption(
                db, customer_id=ctx.customer_id, rule=rule, now=ctx.now, quote_id=quote.id
            )
            if not reserved:
                raise RedemptionRaceError(app_.rule_code)

    db.flush()
    return quote, result
