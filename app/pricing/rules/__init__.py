from __future__ import annotations

from app.domain.cart import CartUnit
from app.pricing.rules.base import RuleApplication
from app.pricing.rules.bogo import evaluate_bogo
from app.pricing.rules.bundle import evaluate_bundle
from app.pricing.rules.fixed import evaluate_fixed
from app.pricing.rules.percentage import evaluate_percentage
from app.pricing.rules.threshold import evaluate_threshold

_EVALUATORS = {
    "PERCENTAGE": evaluate_percentage,
    "FIXED": evaluate_fixed,
    "BOGO": evaluate_bogo,
    "BUNDLE": evaluate_bundle,
    "THRESHOLD": evaluate_threshold,
}


def evaluate_rule(rule, units: list[CartUnit]) -> RuleApplication | None:
    rule_type = rule.rule_type.value if hasattr(rule.rule_type, "value") else rule.rule_type
    evaluator = _EVALUATORS.get(rule_type)
    if evaluator is None:
        raise ValueError(f"Unknown rule_type: {rule_type}")
    return evaluator(rule, units)
