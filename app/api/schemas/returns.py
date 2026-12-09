from __future__ import annotations

from pydantic import BaseModel


class ReturnRequest(BaseModel):
    returned_unit_refs: list[str]


class ReturnResponse(BaseModel):
    return_id: int
    quote_id: int
    returned_unit_refs: list[str]
    refund_minor: int
    remaining_unit_refs: list[str]
    remaining_total_minor: int
