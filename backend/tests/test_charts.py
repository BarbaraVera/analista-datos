"""Reglas de gráficos. Cada especificación se valida contra el esquema oficial de Vega-Lite."""

import datetime as dt
from decimal import Decimal
from typing import Any

import altair as alt
import pytest

from app.agent.charts import VEGA_LITE_SCHEMA, build_chart, classify
from app.sql.executor import QueryResult


def vega(chart: dict[str, Any] | None) -> dict[str, Any]:
    assert chart is not None and chart["kind"] == "vega-lite"
    spec: dict[str, Any] = chart["spec"]
    alt.Chart.from_dict(spec)  # lanza ValidationError si no cumple el esquema
    return spec


def test_schema_version_matches_validator() -> None:
    assert VEGA_LITE_SCHEMA.split("/")[-1].startswith(alt.SCHEMA_VERSION.split(".")[0])


def test_single_value_is_a_kpi() -> None:
    chart = build_chart(QueryResult(["ventas"], [(Decimal("5962902.01"),)]), "¿Ventas de 2017?")
    assert chart == {
        "kind": "kpi",
        "title": "¿Ventas de 2017?",
        "value": 5962902.01,
        "label": "ventas",
    }


def test_labeled_single_value_uses_the_label() -> None:
    chart = build_chart(QueryResult(["estado", "n"], [("SP", 41746)]), "¿Estado con más clientes?")
    assert chart is not None and chart["label"] == "SP" and chart["value"] == 41746


def test_monthly_series_is_a_line_with_ordinal_axis() -> None:
    result = QueryResult(["mes", "ventas"], [(m, Decimal(m * 1000)) for m in range(1, 13)])
    spec = vega(build_chart(result, "Ventas por mes de 2017"))
    assert spec["mark"]["type"] == "line"
    assert spec["encoding"]["x"] == {"field": "mes", "type": "ordinal", "title": "mes"}
    assert spec["data"]["values"][0] == {"mes": 1, "ventas": 1000.0}  # Decimal → float


def test_dates_are_temporal() -> None:
    result = QueryResult(["dia", "pedidos"], [(dt.date(2018, 1, d), d * 10) for d in range(1, 8)])
    spec = vega(build_chart(result, "Pedidos por día"))
    assert spec["encoding"]["x"]["type"] == "temporal"
    assert spec["data"]["values"][0]["dia"] == "2018-01-01"


def test_series_with_category_gets_colors() -> None:
    rows = [(m, s, m * 10) for m in range(1, 4) for s in ("SP", "RJ")]
    spec = vega(build_chart(QueryResult(["mes", "estado", "ventas"], rows), "Ventas"))
    assert spec["encoding"]["color"]["field"] == "estado"


def test_ranking_is_a_sorted_horizontal_bar() -> None:
    result = QueryResult(
        ["categoria", "ventas"],
        [("health_beauty", Decimal("755724.50")), ("watches_gifts", Decimal("687855.20"))],
    )
    spec = vega(build_chart(result, "Top categorías"))
    assert spec["mark"] == {"type": "bar"}
    assert spec["encoding"]["y"]["sort"] == "-x"
    assert spec["encoding"]["x"]["field"] == "ventas"


def test_year_is_a_period_not_a_magnitude() -> None:
    result = QueryResult(["anio", "pedidos"], [(2016, 329), (2017, 45101), (2018, 54011)])
    assert classify(result, 0) == "period"
    assert vega(build_chart(result, "Pedidos por año"))["mark"]["type"] == "line"


@pytest.mark.parametrize(
    "result",
    [
        QueryResult(["n"], []),  # vacío
        QueryResult(["ciudad", "n"], [(f"c{i}", i) for i in range(31)]),  # demasiadas barras
        QueryResult(["seller_id"], [("a",), ("b",)]),  # sin números
        QueryResult(["anio", "mes", "ventas"], [(2017, m, m) for m in range(1, 13)]),  # 2 periodos
        QueryResult(["mes", "estado", "n"], [(1, f"E{i}", i) for i in range(9)]),  # >8 series
    ],
)
def test_shapes_without_a_chart(result: QueryResult) -> None:
    assert build_chart(result, "pregunta") is None


def test_long_titles_are_shortened() -> None:
    chart = build_chart(QueryResult(["n"], [(1,)]), "x" * 200 + "\nAclaración: ventas")
    assert chart is not None and len(chart["title"]) == 88
