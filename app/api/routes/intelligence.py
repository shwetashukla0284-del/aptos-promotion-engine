from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.schemas.intelligence import (
    ConflictReportOut,
    CounterfactualOut,
    OptimizerMetricsOut,
    SimulateRequest,
    SimulationResultOut,
)
from app.db.models import Quote
from app.db.session import get_db
from app.intelligence.conflict_analyzer import analyze
from app.intelligence.counterfactual import CounterfactualError, explain_counterfactual
from app.intelligence.optimizer_metrics import aggregate_metrics
from app.intelligence.simulation import SimulationError, simulate
from app.pricing.compiled import compile_arbitrary_rules
from app.pricing.engine import get_published_version_id
from app.pricing.rule_repository import current_draft_rules, rules_for_version

router = APIRouter()


@router.get("/admin/promotions/conflicts", response_model=ConflictReportOut)
def get_conflicts(
    source: str = Query("published", pattern="^(published|draft)$"),
    db: Session = Depends(get_db),
):
    """Feature A - analyzes either the currently PUBLISHED rule set, or the
    current DRAFT rules (what the next publish would add), for conflicts."""
    if source == "draft":
        drafts = current_draft_rules(db)
        if not drafts:
            raise HTTPException(status_code=404, detail="no draft rules exist")
        rule_set = compile_arbitrary_rules(-1, drafts)
    else:
        version_id = get_published_version_id(db)
        if version_id is None:
            raise HTTPException(status_code=404, detail="no published rule set version exists yet")
        published_rows = rules_for_version(db, version_id)
        rule_set = compile_arbitrary_rules(version_id, published_rows)

    report = analyze(rule_set)
    return report.to_dict()


@router.get("/quotes/{quote_id}/counterfactual", response_model=CounterfactualOut)
def get_counterfactual(quote_id: int, db: Session = Depends(get_db)):
    """Feature B - the best distinct alternative combination the optimizer's
    own search found for this quote's cart, reusing its tracked runner-up."""
    quote = db.get(Quote, quote_id)
    if quote is None:
        raise HTTPException(status_code=404, detail="quote not found")
    try:
        result = explain_counterfactual(db, quote)
    except CounterfactualError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return result.to_dict()


@router.get("/admin/promotions/optimizer-metrics", response_model=OptimizerMetricsOut)
def get_optimizer_metrics(db: Session = Depends(get_db)):
    """Feature D - fleet-wide search-health aggregates over every stored
    per-quote OptimizerDiagnostics row (see GET /quotes/{id}/diagnostics
    for the single-quote view this aggregates)."""
    return aggregate_metrics(db).to_dict()


@router.post("/admin/promotions/simulate", response_model=SimulationResultOut)
def post_simulate(request: SimulateRequest, db: Session = Depends(get_db)):
    """Feature C - replays historical carts through the current DRAFT rule
    set (what publishing it now would have produced) vs. what actually
    happened, read-only, paginated."""
    try:
        result = simulate(
            db,
            draft_rule_codes=request.draft_rule_codes,
            offset=request.offset,
            limit=request.limit,
        )
    except SimulationError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return result.to_dict()
