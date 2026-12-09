"""Partial (or full) returns against an existing quote.

A return refunds exactly what was allocated to the returned units at
purchase time - the quote's stored per-unit final price never changes, so
computing a return is a filter over already-exact numbers, not a fresh
pricing computation. This matches standard retail practice: returning part
of a bundled/BOGO/threshold deal does not retroactively change the price
of units the customer kept, and it guarantees the refund is always exactly
reproducible from the immutable quote record.
"""
from __future__ import annotations

from app.db.models import Quote


class ReturnError(ValueError):
    pass


def compute_return(quote: Quote, returned_unit_refs: list[str], already_returned_refs: list[str]) -> dict:
    if not returned_unit_refs:
        raise ReturnError("returned_unit_refs must be non-empty")

    allocation_rows = {row["unit_ref"]: row for row in quote.result["allocation"]}
    already_returned = set(already_returned_refs)

    unknown = [ref for ref in returned_unit_refs if ref not in allocation_rows]
    if unknown:
        raise ReturnError(f"unit_ref(s) not in this quote: {sorted(unknown)}")

    duplicate = [ref for ref in returned_unit_refs if ref in already_returned]
    if duplicate:
        raise ReturnError(f"unit_ref(s) already returned: {sorted(duplicate)}")

    duplicate_in_request = [
        ref for ref in set(returned_unit_refs) if returned_unit_refs.count(ref) > 1
    ]
    if duplicate_in_request:
        raise ReturnError(f"unit_ref(s) repeated in request: {sorted(duplicate_in_request)}")

    returned_rows = [allocation_rows[ref] for ref in returned_unit_refs]
    refund_minor = sum(row["final_price_minor"] for row in returned_rows)

    remaining_refs = sorted(
        ref for ref in allocation_rows
        if ref not in already_returned and ref not in returned_unit_refs
    )
    remaining_total_minor = sum(allocation_rows[ref]["final_price_minor"] for ref in remaining_refs)

    return {
        "quote_id": quote.id,
        "returned_unit_refs": sorted(returned_unit_refs),
        "refund_minor": refund_minor,
        "remaining_unit_refs": remaining_refs,
        "remaining_total_minor": remaining_total_minor,
    }
