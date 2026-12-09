from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict


class DiagnosticsOut(BaseModel):
    quote_id: int
    candidate_count: int
    valid_combinations_considered: int
    nodes_explored: int
    branches_pruned: int
    pruning_percentage: float
    duration_ms: float
    search_budget: int
    budget_exhausted: bool
    optimal_proven: bool
    runner_up: dict[str, Any] | None

    model_config = ConfigDict(from_attributes=True)
