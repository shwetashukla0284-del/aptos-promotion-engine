from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.schemas.admin_rules import PublishRequest, PublishResponse, RuleCreateRequest, RuleOut
from app.db.models import PromotionRule, RuleStatus
from app.db.session import get_db
from app.pricing.rule_repository import PublishError, create_draft_rule, publish_draft_rules

router = APIRouter(prefix="/admin/rules")


@router.post("", response_model=RuleOut, status_code=201)
def create_rule(request: RuleCreateRequest, db: Session = Depends(get_db)):
    row = create_draft_rule(
        db,
        rule_code=request.rule_code,
        name=request.name,
        rule_type=request.rule_type,
        definition=request.definition,
        priority=request.priority,
        exclusivity_group=request.exclusivity_group,
        stackable=request.stackable,
        nth_visit=request.nth_visit,
        cooldown_days=request.cooldown_days,
        max_uses_per_customer=request.max_uses_per_customer,
        valid_from=request.valid_from,
        valid_to=request.valid_to,
    )
    db.commit()
    return row


@router.get("", response_model=list[RuleOut])
def list_rules(status: str | None = None, db: Session = Depends(get_db)):
    query = db.query(PromotionRule)
    if status is not None:
        query = query.filter(PromotionRule.status == RuleStatus(status))
    return query.order_by(PromotionRule.rule_code, PromotionRule.version_number).all()


@router.post("/publish", response_model=PublishResponse)
def publish_rules(request: PublishRequest, db: Session = Depends(get_db)):
    draft_query = db.query(PromotionRule).filter(PromotionRule.status == RuleStatus.DRAFT)
    if request.rule_codes is not None:
        draft_query = draft_query.filter(PromotionRule.rule_code.in_(request.rule_codes))
    published_codes = sorted({r.rule_code for r in draft_query.all()})

    try:
        version = publish_draft_rules(db, rule_codes=request.rule_codes, note=request.note)
    except PublishError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))

    db.commit()
    return PublishResponse(rule_set_version_id=version.id, published_rule_codes=published_codes)
