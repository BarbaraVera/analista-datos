"""Comparación de resultados para la métrica *execution accuracy*.

Un resultado generado es correcto si:
1. tiene el mismo número de filas que la referencia;
2. cada columna de la referencia corresponde a una columna distinta del resultado generado
   con los mismos valores (se permiten columnas extra, como un conteo junto al nombre);
3. las filas coinciden como multiconjunto, o en el mismo orden si `order_matters`.

Los valores se normalizan: enteros exactos, decimales redondeados a 2 decimales
(o a 3 cifras significativas si son menores que 1), fechas en ISO. Así 5 == 5.00 y
4.0864 == 4.09: redondear la respuesta a 2 decimales no se penaliza.
"""

import datetime as dt
from collections import Counter
from collections.abc import Sequence
from decimal import Decimal
from itertools import permutations
from typing import Any

Normalized = tuple[int, Any]

MAX_COLUMNS_TO_PERMUTE = 8


def normalize(value: Any) -> Normalized:
    if value is None:
        return (0, 0)
    if isinstance(value, bool):
        return (1, int(value))
    if isinstance(value, int | float | Decimal):
        if isinstance(value, int) or (isinstance(value, Decimal) and value == value.to_integral()):
            return (1, int(value))
        number = float(value)
        if number.is_integer():
            return (1, int(number))
        if abs(number) < 1:
            return (1, float(f"{number:.3g}"))
        return (1, round(number, 2))
    if isinstance(value, dt.datetime | dt.date | dt.time):
        return (2, value.isoformat())
    return (3, str(value).strip())


def _column(rows: Sequence[Sequence[Any]], index: int) -> list[Normalized]:
    return [normalize(row[index]) for row in rows]


def results_match(
    reference: Sequence[Sequence[Any]],
    predicted: Sequence[Sequence[Any]],
    *,
    order_matters: bool = False,
) -> bool:
    if len(reference) != len(predicted):
        return False
    if not reference:
        return True

    ref_width, pred_width = len(reference[0]), len(predicted[0])
    if pred_width < ref_width:
        return False

    ref_cols = [_column(reference, i) for i in range(ref_width)]
    pred_cols = [_column(predicted, j) for j in range(pred_width)]

    # Para cada columna de referencia, columnas generadas con los mismos valores.
    candidates = [
        [j for j, pred in enumerate(pred_cols) if sorted(pred) == sorted(ref)] for ref in ref_cols
    ]
    if any(not options for options in candidates):
        return False

    ref_rows = [tuple(col[k] for col in ref_cols) for k in range(len(reference))]
    # Con orden, se juzga por las columnas numéricas (la métrica del ranking): si el modelo
    # redondea y dos filas empatan, cualquier orden entre ellas es válido.
    numeric = [i for i, col in enumerate(ref_cols) if all(v[0] == 1 for v in col)]

    for mapping in _assignments(candidates, pred_width):
        pred_rows = [tuple(pred_cols[j][k] for j in mapping) for k in range(len(predicted))]
        if Counter(pred_rows) != Counter(ref_rows):
            continue
        if not order_matters:
            return True
        if numeric:
            if [tuple(r[i] for i in numeric) for r in pred_rows] == [
                tuple(r[i] for i in numeric) for r in ref_rows
            ]:
                return True
        elif pred_rows == ref_rows:
            return True
    return False


def _assignments(candidates: list[list[int]], width: int) -> list[tuple[int, ...]]:
    """Asignaciones inyectivas columna de referencia -> columna generada."""
    if width > MAX_COLUMNS_TO_PERMUTE:
        width = MAX_COLUMNS_TO_PERMUTE
    result = []
    for perm in permutations(range(width), len(candidates)):
        if all(j in options for j, options in zip(perm, candidates, strict=True)):
            result.append(perm)
    return result
