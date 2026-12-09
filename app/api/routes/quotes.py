from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.schemas.quotes import QuoteOut, QuoteRequest, QuoteResponse
from app.db.models import Customer, CustomerMonthlyVisit, Quote
from app.db.session import get_db
from app.domain.cart import Cart, CartLine, cart_from_dict
from app.domain.clock import utcnow
from app.pricing import eligibility
from app.pricing.engine import PricingContext, get_compiled_rule_set, get_published_version_id, price_cart
from app.pricing.finalize import RedemptionRaceError, create_quote

router = APIRouter()


def _get_or_create_customer(db: Session, external_ref: str) -> Customer:
    """Safe under concurrent replicas: two requests for the same brand-new
    external_ref can both see no existing row and both try to insert one.
    Rather than let the loser crash on the unique-constraint violation, use
    an idempotent UPSERT (dialect-aware, like eligibility._upsert_noop) and
    then always SELECT - guaranteed to find the row either way."""
    bind = db.get_bind()
    if bind.dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        stmt = pg_insert(Customer).values(external_ref=external_ref)
        stmt = stmt.on_conflict_do_nothing(index_elements=["external_ref"])
    else:
        from sqlalchemy.dialects.sqlite import insert as sqlite_insert
        stmt = sqlite_insert(Customer).values(external_ref=external_ref)
        stmt = stmt.on_conflict_do_nothing(index_elements=["external_ref"])
    db.execute(stmt)
    db.flush()
    return db.query(Customer).filter_by(external_ref=external_ref).one()


def _build_cart(request: QuoteRequest) -> Cart:
    return Cart(
        lines=[
            CartLine(
                line_index=l.line_index,
                sku=l.sku,
                category_id=l.category_id,
                unit_price_minor=l.unit_price_minor,
                quantity=l.quantity,
            )
            for l in request.cart.lines
        ]
    )


def _to_response(quote_id: int | None, rule_set_version_id: int, result, is_preview: bool) -> QuoteResponse:
    return QuoteResponse(
        quote_id=quote_id,
        rule_set_version_id=rule_set_version_id,
        subtotal_minor=result.allocation.subtotal_minor,
        discount_minor=result.allocation.discount_minor,
        total_minor=result.allocation.total_minor,
        selected_rule_codes=result.selected_rule_codes,
        trace=result.trace,
        is_preview=is_preview,
    )


def _resolve_customer_and_visit(db: Session, request: QuoteRequest, now, *, is_preview: bool) -> tuple[int | None, int | None]:
    if request.customer_external_ref is None:
        return None, None

    customer = _get_or_create_customer(db, request.customer_external_ref)
    if not is_preview:
        visit_number = eligibility.increment_monthly_visit(db, customer_id=customer.id, now=now)
    else:
        # A preview must never consume a visit slot; peek at what the next
        # visit number *would* be without reserving it.
        row = (
            db.query(CustomerMonthlyVisit)
            .filter_by(customer_id=customer.id, month_key=now.strftime("%Y-%m"))
            .one_or_none()
        )
        visit_number = (row.visit_count if row else 0) + 1
    return customer.id, visit_number


def _preview(db: Session, request: QuoteRequest) -> QuoteResponse:
    """Read-only: computes a price with NO Quote/diagnostics persistence
    (unlike a real quote, there is nothing here to roll back - this path
    never writes the expensive trace JSON at all, which matters under
    concurrent load). The only possible write is an idempotent customer
    upsert, harmless and worth keeping for a known customer_external_ref.
    """
    now = request.now or utcnow()
    version_id = get_published_version_id(db)
    if version_id is None:
        raise HTTPException(status_code=409, detail="no published rule set version exists yet")
    rule_set = get_compiled_rule_set(db, version_id)

    customer_id, visit_number = _resolve_customer_and_visit(db, request, now, is_preview=True)
    cart = _build_cart(request)
    ctx = PricingContext(customer_id=customer_id, visit_number_in_month=visit_number, now=now)

    result = price_cart(db, cart, rule_set, ctx)
    db.commit()

    return _to_response(None, rule_set.version_id, result, is_preview=True)


def _create_quote(db: Session, request: QuoteRequest) -> QuoteResponse:
    now = request.now or utcnow()
    version_id = get_published_version_id(db)
    if version_id is None:
        raise HTTPException(status_code=409, detail="no published rule set version exists yet")
    rule_set = get_compiled_rule_set(db, version_id)

    customer_id, visit_number = _resolve_customer_and_visit(db, request, now, is_preview=False)
    cart = _build_cart(request)
    ctx = PricingContext(customer_id=customer_id, visit_number_in_month=visit_number, now=now)

    quote, result = create_quote(db, cart, rule_set, ctx, is_preview=False)
    db.commit()

    return _to_response(quote.id, rule_set.version_id, result, is_preview=False)


@router.post("/quotes/preview", response_model=QuoteResponse)
def preview_quote(request: QuoteRequest, db: Session = Depends(get_db)):
    return _preview(db, request)


@router.post("/quotes", response_model=QuoteResponse)
def create_quote_endpoint(request: QuoteRequest, db: Session = Depends(get_db)):
    try:
        return _create_quote(db, request)
    except RedemptionRaceError:
        db.rollback()
        try:
            return _create_quote(db, request)
        except RedemptionRaceError:
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail="redemption eligibility changed concurrently; please retry",
            )


@router.get("/quotes/{quote_id}", response_model=QuoteOut)
def get_quote(quote_id: int, db: Session = Depends(get_db)):
    quote = db.get(Quote, quote_id)
    if quote is None:
        raise HTTPException(status_code=404, detail="quote not found")
    return quote


@router.get("/quotes/{quote_id}/replay", response_model=QuoteResponse)
def replay_quote(quote_id: int, db: Session = Depends(get_db)):
    """Reproduces the original quote's result using only immutable/pinned
    inputs: the exact rule_set_version used, the stored cart snapshot, the
    visit number pinned at creation time, and the per-customer cooldown
    eligibility actually in effect at that time (read back from the stored
    trace rather than re-queried live, since live redemption state keeps
    changing after the quote is created)."""
    quote = db.get(Quote, quote_id)
    if quote is None:
        raise HTTPException(status_code=404, detail="quote not found")

    cart = cart_from_dict(quote.cart_snapshot)
    rule_set = get_compiled_rule_set(db, quote.rule_set_version_id)

    pinned_eligible = {
        c["rule_code"] for c in quote.result["considered_rules"] if c["eligible"]
    }
    ctx = PricingContext(
        customer_id=quote.customer_id,
        visit_number_in_month=quote.visit_number_in_month,
        now=quote.pricing_now,
    )
    result = price_cart(db, cart, rule_set, ctx, pinned_eligible_rule_codes=pinned_eligible)

    return _to_response(quote.id, rule_set.version_id, result, is_preview=True)
