import datetime as dt
from decimal import Decimal

from evals.compare import normalize, results_match


def test_numbers_are_normalized() -> None:
    assert normalize(5) == normalize(Decimal("5.00")) == normalize(5.0)
    assert normalize(Decimal("12.558217098")) == normalize(12.5582)
    assert normalize(12.56) != normalize(12.1)


def test_rounding_to_two_decimals_is_accepted() -> None:
    assert results_match([(Decimal("4.0864206240425703"),)], [(Decimal("4.09"),)])
    assert results_match([(Decimal("3.5071554137639169"),)], [(3.51,)])
    assert not results_match([(Decimal("4.0864"),)], [(Decimal("4.1"),)])


def test_small_values_keep_three_significant_digits() -> None:
    assert normalize(0.031187) == normalize(0.0312)
    assert normalize(0.031187) != normalize(0.03)


def test_dates_are_normalized() -> None:
    assert normalize(dt.datetime(2017, 1, 2, 3, 4, 5)) == (2, "2017-01-02T03:04:05")


def test_extra_columns_are_allowed() -> None:
    reference = [("SP",)]
    predicted = [("SP", 41746)]
    assert results_match(reference, predicted)


def test_columns_can_be_in_any_order() -> None:
    reference = [("a", 1), ("b", 2)]
    predicted = [(2, "b"), (1, "a")]
    assert results_match(reference, predicted)


def test_row_order_only_matters_when_requested() -> None:
    reference = [("a", 2), ("b", 1)]
    predicted = [("b", 1), ("a", 2)]
    assert results_match(reference, predicted)
    assert not results_match(reference, predicted, order_matters=True)


def test_ties_created_by_rounding_can_be_in_any_order() -> None:
    reference = [("AM", Decimal("4.1837")), ("PR", Decimal("4.1800")), ("SP", Decimal("4.10"))]
    predicted = [("PR", Decimal("4.18")), ("AM", Decimal("4.18")), ("SP", Decimal("4.10"))]
    assert results_match(reference, predicted, order_matters=True)


def test_reversed_ranking_fails() -> None:
    reference = [("a", 3), ("b", 2), ("c", 1)]
    predicted = [("c", 1), ("b", 2), ("a", 3)]
    assert not results_match(reference, predicted, order_matters=True)


def test_order_of_text_only_results_is_checked() -> None:
    assert not results_match([("a",), ("b",)], [("b",), ("a",)], order_matters=True)


def test_values_must_stay_together_in_the_same_row() -> None:
    # Mismos valores por columna, pero emparejados de otra forma: es otro resultado.
    reference = [("a", 1), ("b", 2)]
    predicted = [("a", 2), ("b", 1)]
    assert not results_match(reference, predicted)


def test_different_row_count_fails() -> None:
    assert not results_match([(1,), (2,)], [(1,)])


def test_missing_reference_column_fails() -> None:
    assert not results_match([("SP", 10)], [("SP",)])


def test_wrong_value_fails() -> None:
    assert not results_match([(Decimal("5962902.01"),)], [(Decimal("6100000.00"),)])


def test_empty_results_match() -> None:
    assert results_match([], [])
