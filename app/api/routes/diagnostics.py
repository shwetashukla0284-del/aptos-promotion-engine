from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.schemas.diagnostics import DiagnosticsOut
from app.db.models import OptimizerDiagnostics, Quote
from app.db.session import get_db

router = APIRouter()


@router.get("/quotes/{quote_id}/diagnostics", response_model=DiagnosticsOut)
def get_diagnostics(quote_id: int, db: Session = Depends(get_db)):
    quote = db.get(Quote, quote_id)
    if quote is None:
        raise HTTPException(status_code=404, detail="quote not found")
    diag = db.query(OptimizerDiagnostics).filter_by(quote_id=quote_id).one_or_none()
    if diag is None:
        raise HTTPException(status_code=404, detail="no diagnostics recorded for this quote")
    return diag
