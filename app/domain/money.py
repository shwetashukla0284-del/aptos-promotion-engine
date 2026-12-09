"""Integer-minor-unit money helpers.

Every monetary amount in this system is an int counted in minor units
(e.g. paise, cents). No float is ever used for money: float arithmetic is
not exact for currency and would violate the exact-sum allocation
requirement. Percentages are applied as integer basis-point math, and
remainders are distributed deterministically (largest-remainder method),
never dropped or rounded away silently.
"""
from __future__ import annotations

from typing import Sequence


class MoneyError(ValueError):
    pass


def require_minor_int(value: int, *, field: str = "amount") -> int:
    """Reject anything that is not a plain int (floats included)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise MoneyError(f"{field} must be an integer minor-unit amount, got {type(value).__name__}")
    return value


def apply_percentage_bps(amount_minor: int, basis_points: int) -> int:
    """Apply a percentage expressed in basis points (1/100 of a percent).

    E.g. 15.5% == 1550 basis points. Uses integer floor division; any
    remainder is handled by the caller via largest-remainder allocation
    when splitting across multiple units.
    """
    require_minor_int(amount_minor, field="amount_minor")
    if basis_points < 0:
        raise MoneyError("basis_points must be non-negative")
    return (amount_minor * basis_points) // 10_000


def largest_remainder_allocate(total_minor: int, weights: Sequence[int]) -> list[int]:
    """Split total_minor across len(weights) buckets proportional to weights,
    using the largest-remainder method so the parts sum EXACTLY to total_minor.

    Deterministic: ties in remainder size are broken by earliest index first.
    """
    require_minor_int(total_minor, field="total_minor")
    n = len(weights)
    if n == 0:
        if total_minor != 0:
            raise MoneyError("cannot allocate nonzero total across zero buckets")
        return []
    weight_sum = sum(weights)
    if weight_sum <= 0:
        raise MoneyError("weights must sum to a positive value")

    raw = [(total_minor * w, w) for w in weights]
    base = [r // weight_sum for r, _ in raw]
    remainders = [r - base[i] * weight_sum for i, (r, _) in enumerate(raw)]

    allocated_sum = sum(base)
    shortfall = total_minor - allocated_sum

    # Distribute the remaining minor units to the buckets with the largest
    # remainder fraction first; ties broken by earliest index (deterministic).
    order = sorted(range(n), key=lambda i: (-remainders[i], i))
    result = list(base)
    for i in range(shortfall):
        result[order[i % n]] += 1
    return result


def minor_to_display(amount_minor: int, minor_per_major: int = 100) -> str:
    sign = "-" if amount_minor < 0 else ""
    amount_minor = abs(amount_minor)
    major, minor = divmod(amount_minor, minor_per_major)
    return f"{sign}{major}.{minor:02d}"
