from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.schemas.returns import ReturnRequest, ReturnResponse
from app.db.models import Quote, ReturnRecord
from app.db.session import get_db
from app.pricing.returns import ReturnError, compute_return

router = APIRouter()


@router.post("/quotes/{quote_id}/returns", response_model=ReturnResponse)
def create_return(quote_id: int, request: ReturnRequest, db: Session = Depends(get_db)):
    quote = db.get(Quote, quote_id)
    if quote is None:
        raise HTTPException(status_code=404, detail="quote not found")
    if quote.is_preview:
        raise HTTPException(status_code=400, detail="cannot return against a preview quote")

    prior_returns = db.query(ReturnRecord).filter_by(quote_id=quote_id).all()
    already_returned_refs = [ref for r in prior_returns for ref in r.returned_unit_refs]

    try:
        outcome = compute_return(quote, request.returned_unit_refs, already_returned_refs)
    except ReturnError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    record = ReturnRecord(
        quote_id=quote_id,
        returned_unit_refs=outcome["returned_unit_refs"],
        result=outcome,
        refund_minor=outcome["refund_minor"],
    )
    db.add(record)
    db.commit()
    db.refresh(record)

    return ReturnResponse(
        return_id=record.id,
        quote_id=quote_id,
        returned_unit_refs=outcome["returned_unit_refs"],
        refund_minor=outcome["refund_minor"],
        remaining_unit_refs=outcome["remaining_unit_refs"],
        remaining_total_minor=outcome["remaining_total_minor"],
    )
