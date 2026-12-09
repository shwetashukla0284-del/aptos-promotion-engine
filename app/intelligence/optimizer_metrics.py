"""Feature D - Optimizer Diagnostics (aggregate view).

Per-quote diagnostics already exist on the core quoting path
(app.db.models.OptimizerDiagnostics, written once at quote-creation time,
served by GET /quotes/{id}/diagnostics) - this module adds nothing to that
write path. It only aggregates the rows already stored there, across every
real (non-preview) quote, into fleet-wide search-health metrics: average
search cost, how often the search proves true optimality vs. exhausts its
node budget, and how effective pruning is in practice. Read-only; it never
recomputes or re-runs the optimizer.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.db.models import OptimizerDiagnostics


@dataclass(frozen=True)
class OptimizerMetrics:
    quotes_analyzed: int
    avg_duration_ms: float
    p95_duration_ms: float | None
    avg_nodes_explored: float
    avg_pruning_percentage: float
    budget_exhausted_count: int
    budget_exhausted_rate: float
    optimal_proven_rate: float

    def to_dict(self) -> dict:
        return {
            "quotes_analyzed": self.quotes_analyzed,
            "avg_duration_ms": self.avg_duration_ms,
            "p95_duration_ms": self.p95_duration_ms,
            "avg_nodes_explored": self.avg_nodes_explored,
            "avg_pruning_percentage": self.avg_pruning_percentage,
            "budget_exhausted_count": self.budget_exhausted_count,
            "budget_exhausted_rate": self.budget_exhausted_rate,
            "optimal_proven_rate": self.optimal_proven_rate,
        }


def aggregate_metrics(db: Session) -> OptimizerMetrics:
    rows = db.query(OptimizerDiagnostics).all()
    n = len(rows)
    if n == 0:
        return OptimizerMetrics(
            quotes_analyzed=0, avg_duration_ms=0.0, p95_duration_ms=None,
            avg_nodes_explored=0.0, avg_pruning_percentage=0.0,
            budget_exhausted_count=0, budget_exhausted_rate=0.0, optimal_proven_rate=0.0,
        )

    durations = sorted(r.duration_ms for r in rows)
    p95_index = min(int(n * 0.95), n - 1)
    exhausted_count = sum(1 for r in rows if r.budget_exhausted)
    proven_count = sum(1 for r in rows if r.optimal_proven)

    return OptimizerMetrics(
        quotes_analyzed=n,
        avg_duration_ms=sum(durations) / n,
        p95_duration_ms=durations[p95_index],
        avg_nodes_explored=sum(r.nodes_explored for r in rows) / n,
        avg_pruning_percentage=sum(r.pruning_percentage for r in rows) / n,
        budget_exhausted_count=exhausted_count,
        budget_exhausted_rate=exhausted_count / n,
        optimal_proven_rate=proven_count / n,
    )
