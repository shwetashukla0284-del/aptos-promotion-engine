from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.api.schemas.cart import CartIn


class QuoteRequest(BaseModel):
    cart: CartIn
    customer_external_ref: str | None = None
    now: datetime | None = None  # injectable for deterministic testing


class QuoteResponse(BaseModel):
    quote_id: int | None  # None for preview quotes (not persisted)
    rule_set_version_id: int
    subtotal_minor: int
    discount_minor: int
    total_minor: int
    selected_rule_codes: list[str]
    trace: dict[str, Any]
    is_preview: bool


class QuoteOut(BaseModel):
    id: int
    customer_id: int | None
    rule_set_version_id: int
    subtotal_minor: int
    discount_minor: int
    total_minor: int
    is_preview: bool
    created_at: datetime
    result: dict[str, Any]

    model_config = ConfigDict(from_attributes=True)
