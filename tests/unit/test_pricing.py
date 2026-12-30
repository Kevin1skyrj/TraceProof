from decimal import Decimal

from traceproof_core.pricing import estimate_cost, total_or_unknown


def test_cost_uses_each_price_per_million_tokens() -> None:
    # 2,000 * $3/M + 500 * $15/M = $0.006 + $0.0075
    assert estimate_cost(2_000, 500, Decimal(3), Decimal(15)) == Decimal("0.0135")


def test_unknown_inputs_give_an_unknown_cost() -> None:
    assert estimate_cost(None, 5, Decimal(3), Decimal(15)) is None
    assert estimate_cost(5, 5, Decimal(3), None) is None


def test_a_price_is_not_needed_for_zero_tokens() -> None:
    assert estimate_cost(1_000_000, 0, Decimal(2), None) == Decimal(2)


def test_totals_never_hide_a_missing_part() -> None:
    assert total_or_unknown([1, 2]) == 3
    assert total_or_unknown([1, None]) is None
    assert total_or_unknown([]) is None
