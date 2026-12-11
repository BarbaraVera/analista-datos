"""Formato de resultados para la respuesta en lenguaje natural.

Los números se formatean en código, según el idioma de la pregunta, y el modelo recibe las
cifras ya escritas: así no las reescribe ni se equivoca con separadores y decimales.
"""

import datetime as dt
import re
from decimal import Decimal
from typing import Any, Literal

from app.sql.executor import QueryResult

Language = Literal["es", "en"]

_SPANISH_HINTS = re.compile(
    r"[¿¡ñáéíóú]|\b(cu[aá]nt[oa]s?|cu[aá]l(es)?|qu[eé]|ventas|pedidos|clientes|por|del|los|las|"
    r"hubo|fueron|mes|año|categor[ií]as?)\b",
    re.IGNORECASE,
)


def detect_language(text: str) -> Language:
    """Español si hay señales claras; inglés en otro caso (las preguntas son es/en)."""
    return "es" if _SPANISH_HINTS.search(text) else "en"


def format_number(value: int | float | Decimal, language: Language) -> str:
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int) or (isinstance(value, Decimal) and value == value.to_integral()):
        text = f"{int(value):,}"
    else:
        number = float(value)
        decimals = 2 if abs(number) >= 1 else 4
        text = f"{number:,.{decimals}f}"
    if language == "es":  # 1,234,567.89 → 1.234.567,89
        text = text.replace(",", "_").replace(".", ",").replace("_", ".")
    return text


def format_value(value: Any, language: Language) -> str:
    if value is None:
        return "(nulo)"
    if isinstance(value, int | float | Decimal) and not isinstance(value, bool):
        return format_number(value, language)
    if isinstance(value, dt.datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, dt.date):
        return value.isoformat()
    return str(value)


def result_status(result: QueryResult) -> Literal["empty", "null", "ok"]:
    if result.row_count == 0:
        return "empty"
    if all(v is None for row in result.rows for v in row):
        return "null"
    return "ok"


def format_result_table(result: QueryResult, language: Language, max_rows: int = 30) -> str:
    lines = [" | ".join(result.columns)]
    lines.extend(
        " | ".join(format_value(v, language) for v in row) for row in result.rows[:max_rows]
    )
    hidden = result.row_count - max_rows
    if hidden > 0:
        lines.append(f"... y {hidden} filas más ({result.row_count} en total)")
    if result.truncated:
        lines.append("(resultado truncado por el límite de filas)")
    return "\n".join(lines)
