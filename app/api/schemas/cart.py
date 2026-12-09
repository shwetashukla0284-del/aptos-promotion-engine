from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class CartLineIn(BaseModel):
    line_index: int = Field(ge=0)
    sku: str
    category_id: int
    unit_price_minor: int = Field(ge=0)
    quantity: int = Field(ge=1)

    @field_validator("unit_price_minor", "category_id", mode="before")
    @classmethod
    def reject_float(cls, v):
        if isinstance(v, float):
            raise ValueError("monetary and id fields must be integers, not floats")
        return v


class CartIn(BaseModel):
    lines: list[CartLineIn]

    @field_validator("lines")
    @classmethod
    def non_empty(cls, v):
        if not v:
            raise ValueError("cart must have at least one line")
        return v
