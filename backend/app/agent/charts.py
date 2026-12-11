"""Elección del gráfico a partir de la forma del resultado (reglas deterministas, sin LLM).

    1 fila con un número                          → tarjeta KPI
    columna temporal + número(s)                  → líneas (una serie por categoría, si la hay)
    categoría + número (≤ 30 filas)                → barras horizontales ordenadas
    cualquier otra forma                          → sin gráfico (basta la tabla)

Devuelve {"kind": "kpi", ...} o {"kind": "vega-lite", "spec": {...}} (Vega-Lite v6).
"""

import datetime as dt
import re
from decimal import Decimal
from typing import Any, Literal

from app.sql.executor import QueryResult

VEGA_LITE_SCHEMA = "https://vega.github.io/schema/vega-lite/v6.json"
MAX_BAR_CATEGORIES = 30
MAX_LINE_POINTS = 500
MAX_SERIES = 8

ColumnKind = Literal["temporal", "period", "number", "category", "other"]

# Columnas enteras que representan un periodo (año, mes…) y no una magnitud.
_PERIOD_NAME = re.compile(
    r"^(a[nñ]o|anio|year|mes|month|trimestre|quarter|semana|week|d[ií]a|day|hora|hour)s?$",
    re.IGNORECASE,
)


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float | Decimal) and not isinstance(value, bool)


def classify(result: QueryResult, index: int) -> ColumnKind:
    values = [row[index] for row in result.rows if row[index] is not None]
    if not values:
        return "other"
    if all(isinstance(v, dt.date | dt.datetime) for v in values):
        return "temporal"
    if all(_is_number(v) for v in values):
        integers = all(float(v).is_integer() for v in values)
        if integers and _PERIOD_NAME.match(result.columns[index]):
            return "period"
        return "number"
    if all(isinstance(v, str) for v in values):
        return "category"
    return "other"


def _json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dt.datetime | dt.date):
        return value.isoformat()
    return value


def _records(result: QueryResult, columns: list[int]) -> list[dict[str, Any]]:
    return [{result.columns[i]: _json_value(row[i]) for i in columns} for row in result.rows]


def _title(question: str) -> str:
    text = question.split("\n")[0].strip()
    return text if len(text) <= 90 else text[:87] + "…"


def _spec(
    title: str, values: list[dict[str, Any]], mark: dict[str, Any], encoding: dict[str, Any]
) -> dict[str, Any]:
    return {
        "$schema": VEGA_LITE_SCHEMA,
        "title": title,
        "width": "container",
        "data": {"values": values},
        "mark": mark,
        "encoding": encoding,
    }


def _tooltip(field: str, kind: str) -> dict[str, Any]:
    tooltip: dict[str, Any] = {"field": field, "type": kind}
    if kind == "quantitative":
        tooltip["format"] = ",.2~f"
    return tooltip


def build_chart(result: QueryResult, question: str) -> dict[str, Any] | None:
    if result.row_count == 0 or not result.columns:
        return None
    kinds = [classify(result, i) for i in range(len(result.columns))]
    numbers = [i for i, k in enumerate(kinds) if k == "number"]
    times = [i for i, k in enumerate(kinds) if k in ("temporal", "period")]
    categories = [i for i, k in enumerate(kinds) if k == "category"]
    title = _title(question)

    # KPI: un único valor numérico (con, como mucho, una etiqueta).
    if result.row_count == 1 and len(numbers) == 1 and len(result.columns) <= 2:
        value = result.rows[0][numbers[0]]
        label_index = next((i for i in range(len(result.columns)) if i != numbers[0]), None)
        return {
            "kind": "kpi",
            "title": title,
            "value": _json_value(value),
            "label": (
                str(result.rows[0][label_index])
                if label_index is not None
                else result.columns[numbers[0]]
            ),
        }

    if not numbers:
        return None
    metric = result.columns[numbers[0]]

    # Serie temporal: líneas. Si hay varios periodos (año y mes) no se fuerza un gráfico.
    if len(times) == 1 and 2 <= result.row_count <= MAX_LINE_POINTS:
        x = result.columns[times[0]]
        x_type = "temporal" if kinds[times[0]] == "temporal" else "ordinal"
        series = categories[0] if categories else None
        if series is not None and len({row[series] for row in result.rows}) > MAX_SERIES:
            return None
        columns = [times[0], numbers[0], *([series] if series is not None else [])]
        encoding: dict[str, Any] = {
            "x": {"field": x, "type": x_type, "title": x},
            "y": {"field": metric, "type": "quantitative", "title": metric},
            "tooltip": [_tooltip(x, x_type), _tooltip(metric, "quantitative")],
        }
        if series is not None:
            name = result.columns[series]
            encoding["color"] = {"field": name, "type": "nominal", "title": name}
            encoding["tooltip"].append(_tooltip(name, "nominal"))
        return {
            "kind": "vega-lite",
            "spec": _spec(
                title,
                _records(result, columns),
                {"type": "line", "point": True},
                encoding,
            ),
        }

    # Ranking o comparación: barras horizontales ordenadas por el valor.
    if len(categories) >= 1 and not times and result.row_count <= MAX_BAR_CATEGORIES:
        category = result.columns[categories[0]]
        return {
            "kind": "vega-lite",
            "spec": _spec(
                title,
                _records(result, [categories[0], numbers[0]]),
                {"type": "bar"},
                {
                    "y": {"field": category, "type": "nominal", "sort": "-x", "title": category},
                    "x": {"field": metric, "type": "quantitative", "title": metric},
                    "tooltip": [_tooltip(category, "nominal"), _tooltip(metric, "quantitative")],
                },
            ),
        }
    return None
