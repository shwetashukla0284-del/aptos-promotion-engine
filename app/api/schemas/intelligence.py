from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class ConflictFindingOut(BaseModel):
    rule_a: str
    rule_b: str | None
    severity: str
    type: str
    evidence: str
    explanation: str
    recommendation: str


class ConflictReportOut(BaseModel):
    version: int
    findings: list[ConflictFindingOut]


class CounterfactualOut(BaseModel):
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


class OptimizerMetricsOut(BaseModel):
    quotes_analyzed: int
    avg_duration_ms: float
    p95_duration_ms: float | None
    avg_nodes_explored: float
    avg_pruning_percentage: float
    budget_exhausted_count: int
    budget_exhausted_rate: float
    optimal_proven_rate: float


class SimulateRequest(BaseModel):
    draft_rule_codes: list[str] | None = None
    offset: int = 0
    limit: int = 200


class PriceChangeBucket(BaseModel):
    range_label: str
    count: int


class SimulationResultOut(BaseModel):
    published_version_id: int
    carts_evaluated: int
    carts_changed: int
    original_revenue_minor: int
    simulated_revenue_minor: int
    original_discount_minor: int
    simulated_discount_minor: int
    average_discount_per_cart_original: float
    average_discount_per_cart_simulated: float
    promotion_utilization_original: dict[str, int]
    promotion_utilization_simulated: dict[str, int]
    customers_affected: int
    largest_increase_minor: int
    largest_decrease_minor: int
    price_change_distribution: list[PriceChangeBucket]
    newly_applied_rules: list[str]
    no_longer_applied_rules: list[str]
    margin_impact_minor: int | None
    margin_impact_available: bool
    offset: int
    limit: int
    next_offset: int | None
