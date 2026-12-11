import datetime as dt
from decimal import Decimal

import pytest

from app.agent.formatting import (
    detect_language,
    format_number,
    format_result_table,
    format_value,
    result_status,
)
from app.sql.executor import QueryResult


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("¿Cuántos pedidos hubo en 2017?", "es"),
        ("Ventas por mes", "es"),
        ("ticket medio de las categorías", "es"),
        ("What were the 2017 sales of the health_beauty category?", "en"),
        ("What is the highest item price ever sold?", "en"),
    ],
)
def test_detect_language(text: str, language: str) -> None:
    assert detect_language(text) == language


def test_spanish_number_format() -> None:
    assert format_number(Decimal("5962902.01"), "es") == "5.962.902,01"
    assert format_number(99441, "es") == "99.441"
    assert format_number(Decimal("12.00"), "es") == "12"


def test_english_number_format() -> None:
    assert format_number(Decimal("5962902.01"), "en") == "5,962,902.01"
    assert format_number(3.5071554, "en") == "3.51"


def test_small_numbers_keep_precision() -> None:
    assert format_number(0.031187, "es") == "0,0312"


def test_format_value_handles_nulls_and_dates() -> None:
    assert format_value(None, "es") == "(nulo)"
    assert format_value(dt.date(2018, 9, 1), "es") == "2018-09-01"
    assert format_value("SP", "es") == "SP"


def test_result_status() -> None:
    assert result_status(QueryResult(["n"], [])) == "empty"
    assert result_status(QueryResult(["avg"], [(None,)])) == "null"
    assert result_status(QueryResult(["n"], [(0,)])) == "ok"


def test_table_mentions_hidden_rows() -> None:
    result = QueryResult(["estado", "n"], [(f"E{i}", i) for i in range(40)])
    text = format_result_table(result, "es", max_rows=5)
    assert text.splitlines()[0] == "estado | n"
    assert "y 35 filas más (40 en total)" in text
