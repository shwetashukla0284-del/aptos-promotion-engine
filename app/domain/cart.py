"""Cart domain model used by the pricing engine.

A cart is expanded to individual *units* (one row per physical item) because
promotions, exclusivity and non-stackable allocation all operate at the
unit level, not the line level (e.g. "buy 2 get 1 free" on a line of 5
units needs to pick exactly which 2+1 units are involved).
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class CartUnit:
    """A single physical unit of a product in the cart."""
    unit_ref: str  # unique within the cart, e.g. "line0#2"
    line_index: int
    index_in_line: int
    sku: str
    category_id: int
    unit_price_minor: int

    @property
    def sort_key(self) -> tuple[int, int]:
        """Canonical deterministic ordering: earliest line, then earliest
        position within the line. Never sort on unit_ref as a string -
        'line10#0' would sort before 'line2#0' lexicographically."""
        return (self.line_index, self.index_in_line)


@dataclass(frozen=True)
class CartLine:
    line_index: int
    sku: str
    category_id: int
    unit_price_minor: int
    quantity: int

    def expand_units(self) -> list[CartUnit]:
        return [
            CartUnit(
                unit_ref=f"line{self.line_index}#{i}",
                line_index=self.line_index,
                index_in_line=i,
                sku=self.sku,
                category_id=self.category_id,
                unit_price_minor=self.unit_price_minor,
            )
            for i in range(self.quantity)
        ]


@dataclass(frozen=True)
class Cart:
    lines: list[CartLine]

    def units(self) -> list[CartUnit]:
        result: list[CartUnit] = []
        for line in self.lines:
            result.extend(line.expand_units())
        return result

    def subtotal_minor(self) -> int:
        return sum(u.unit_price_minor for u in self.units())


def cart_to_dict(cart: Cart) -> dict:
    return {
        "lines": [
            {
                "line_index": l.line_index,
                "sku": l.sku,
                "category_id": l.category_id,
                "unit_price_minor": l.unit_price_minor,
                "quantity": l.quantity,
            }
            for l in cart.lines
        ]
    }


def cart_from_dict(data: dict) -> Cart:
    return Cart(
        lines=[
            CartLine(
                line_index=l["line_index"],
                sku=l["sku"],
                category_id=l["category_id"],
                unit_price_minor=l["unit_price_minor"],
                quantity=l["quantity"],
            )
            for l in data["lines"]
        ]
    )


@dataclass
class CustomerContext:
    customer_id: int | None = None
    visit_number_in_month: int | None = None  # precomputed by eligibility layer
    now: object = None  # datetime, injected for deterministic testing
