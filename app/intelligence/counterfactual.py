"""Feature B - Counterfactual Pricing Explanation.

Extends a quote's explanation with the best *alternative* valid
combination the optimizer actually found during its own search - the
runner-up tracked by Branch & Bound (see app/pricing/optimizer), not a
freshly invented one. No extra unbounded search is performed: the
alternative comes from the same search budget as the original quote, and
`search_exhaustive` honestly reports whether that search proved
optimality or was budget-bounded.

This module is read-only: it recomputes pricing (via the same deterministic
replay path used for historical quotes) to recover the full search result,
including the runner-up, then describes it. It never mutates the quote,
never creates a redemption, and never changes stored data.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.db.models import Quote
from app.domain.cart import cart_from_dict
from app.pricing.allocation import allocate
from app.pricing.engine import PricingContext, get_compiled_rule_set, price_cart


class CounterfactualError(ValueError):
    pass


@dataclass(frozen=True)
class Counterfactual:
    quote_id: int
    selected_total_minor: int
    alternative_total_minor: int | None
    additional_saving_minor: int | None
    selected_rules: list[str]
    alternative_rules: list[str] | None
    affected_units: list[str]
    exclusivity_influence: list[str]
    search_exhaustive: bool
    explanation: str

    def to_dict(self) -> dict:
        return {
            "quote_id": self.quote_id,
            "selected_total_minor": self.selected_total_minor,
            "alternative_total_minor": self.alternative_total_minor,
            "additional_saving_minor": self.additional_saving_minor,
            "selected_rules": self.selected_rules,
            "alternative_rules": self.alternative_rules,
            "affected_units": self.affected_units,
            "exclusivity_influence": self.exclusivity_influence,
            "search_exhaustive": self.search_exhaustive,
            "explanation": self.explanation,
        }


def explain_counterfactual(db: Session, quote: Quote) -> Counterfactual:
    cart = cart_from_dict(quote.cart_snapshot)
    rule_set = get_compiled_rule_set(db, quote.rule_set_version_id)
    pinned_eligible = {c["rule_code"] for c in quote.result["considered_rules"] if c["eligible"]}
    ctx = PricingContext(
        customer_id=quote.customer_id,
        visit_number_in_month=quote.visit_number_in_month,
        now=quote.pricing_now,
    )
    result = price_cart(db, cart, rule_set, ctx, pinned_eligible_rule_codes=pinned_eligible)
    opt = result.optimizer_result

    selected_rules = sorted(a.rule_code for a in opt.selected)
    exclusivity_influence = sorted({
        a.exclusivity_group for a in opt.selected if a.exclusivity_group
    })

    if opt.runner_up is None:
        return Counterfactual(
            quote_id=quote.id,
            selected_total_minor=result.allocation.total_minor,
            alternative_total_minor=None,
            additional_saving_minor=None,
            selected_rules=selected_rules,
            alternative_rules=None,
            affected_units=[],
            exclusivity_influence=exclusivity_influence,
            search_exhaustive=opt.optimal_proven,
            explanation="No distinct valid alternative combination exists for this cart under the published rules.",
        )

    alt_allocation = allocate(cart.units(), list(opt.runner_up))
    alternative_rules = sorted(a.rule_code for a in opt.runner_up)
    additional_saving = alt_allocation.total_minor - result.allocation.total_minor

    affected_units = sorted(
        {u for a in opt.selected for u in a.affected_unit_refs}
        | {u for a in opt.runner_up for u in a.affected_unit_refs}
    )

    if additional_saving > 0:
        explanation = (
            f"The alternative combination ({', '.join(alternative_rules)}) would have cost "
            f"{additional_saving} more minor units than the selected combination "
            f"({', '.join(selected_rules)})."
        )
    elif additional_saving < 0:
        explanation = (
            f"A better combination ({', '.join(alternative_rules)}) exists and was selected; "
            f"it saves {-additional_saving} more minor units than the next-best alternative."
        )
    else:
        explanation = (
            f"The selected and alternative combinations produce the same total price; "
            "the selected one was chosen by this engine's deterministic tie-break rule."
        )

    return Counterfactual(
        quote_id=quote.id,
        selected_total_minor=result.allocation.total_minor,
        alternative_total_minor=alt_allocation.total_minor,
        additional_saving_minor=additional_saving,
        selected_rules=selected_rules,
        alternative_rules=alternative_rules,
        affected_units=affected_units,
        exclusivity_influence=exclusivity_influence,
        search_exhaustive=opt.optimal_proven,
        explanation=explanation,
    )
