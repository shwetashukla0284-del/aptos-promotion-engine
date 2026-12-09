"""Builds the human/machine-readable explanation trace for a quote
(official requirement #15). Reused by the counterfactual module (Feature B)
to describe both the selected and the alternative combination."""
from __future__ import annotations

from dataclasses import dataclass

from app.pricing.allocation import AllocationResult
from app.pricing.optimizer.branch_and_bound import OptimizerResult
from app.pricing.rules.base import RuleApplication


@dataclass(frozen=True)
class RuleConsideration:
    rule_code: str
    rule_type: str
    eligible: bool
    reason_excluded: str | None
    would_discount_minor: int | None
    included_in_result: bool


def describe_application(app_: RuleApplication) -> dict:
    return {
        "rule_code": app_.rule_code,
        "rule_type": app_.rule_type,
        "priority": app_.priority,
        "exclusivity_group": app_.exclusivity_group,
        "stackable": app_.stackable,
        "discount_minor": app_.total_discount_minor,
        "affected_units": sorted(app_.affected_unit_refs),
        "explanation": app_.explanation,
    }


def build_trace(
    considerations: list[RuleConsideration],
    optimizer_result: OptimizerResult,
    allocation_result: AllocationResult,
) -> dict:
    return {
        "considered_rules": [
            {
                "rule_code": c.rule_code,
                "rule_type": c.rule_type,
                "eligible": c.eligible,
                "reason_excluded": c.reason_excluded,
                "would_discount_minor": c.would_discount_minor,
                "included_in_result": c.included_in_result,
            }
            for c in considerations
        ],
        "selected_rules": [describe_application(a) for a in optimizer_result.selected],
        "optimizer": {
            "candidate_count": optimizer_result.candidate_count,
            "valid_combinations_considered": optimizer_result.valid_combinations_considered,
            "nodes_explored": optimizer_result.nodes_explored,
            "branches_pruned": optimizer_result.branches_pruned,
            "search_budget": optimizer_result.search_budget,
            "budget_exhausted": optimizer_result.budget_exhausted,
            "optimal_proven": optimizer_result.optimal_proven,
            "duration_ms": optimizer_result.duration_ms,
        },
        "allocation": [
            {
                "unit_ref": u.unit_ref,
                "unit_price_minor": u.unit_price_minor,
                "discount_minor": u.discount_minor,
                "final_price_minor": u.final_price_minor,
                "contributions": [
                    {"rule_code": code, "discount_minor": amt} for code, amt in u.contributions
                ],
            }
            for u in allocation_result.units
        ],
        "subtotal_minor": allocation_result.subtotal_minor,
        "discount_minor": allocation_result.discount_minor,
        "total_minor": allocation_result.total_minor,
    }
