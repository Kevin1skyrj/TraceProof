"""Cost estimation from prices the user configured. No prices are built in."""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal

MILLION = Decimal(1_000_000)


def estimate_cost(
    input_tokens: int | None,
    output_tokens: int | None,
    input_usd_per_million: Decimal | None,
    output_usd_per_million: Decimal | None,
) -> Decimal | None:
    """Estimated USD, or None when a token count or a price that matters is unknown."""
    total = Decimal(0)
    for tokens, price in (
        (input_tokens, input_usd_per_million),
        (output_tokens, output_usd_per_million),
    ):
        if tokens is None:
            return None
        if tokens:
            if price is None:
                return None
            total += tokens * price / MILLION
    return total


def total_or_unknown[N: (int, Decimal)](values: Iterable[N | None]) -> N | None:
    """Sum that is unknown when empty or when any part of it is unknown."""
    total: N | None = None
    for value in values:
        if value is None:
            return None
        total = value if total is None else total + value
    return total
