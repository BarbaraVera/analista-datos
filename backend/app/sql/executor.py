"""Ejecución de SQL en modo solo lectura con el rol `analyst_ro`.

Esta es la última capa de seguridad: aunque el SQL intentara modificar datos,
el rol no tiene permisos y la transacción es READ ONLY.
"""

from dataclasses import dataclass
from typing import Any

import psycopg

DEFAULT_MAX_ROWS = 1000
DEFAULT_TIMEOUT_MS = 10_000
# Coste estimado por el planificador. Las consultas de la evaluación llegan a ~22 000;
# un producto cartesiano accidental entre tablas grandes supera los 100 millones.
DEFAULT_MAX_COST = 5_000_000.0


class QueryError(Exception):
    """La base de datos rechazó o no pudo ejecutar la consulta."""


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[tuple[Any, ...]]
    truncated: bool = False

    @property
    def row_count(self) -> int:
        return len(self.rows)


def run_readonly_query(
    dsn: str,
    query: str,
    *,
    max_rows: int = DEFAULT_MAX_ROWS,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
    max_cost: float | None = None,
) -> QueryResult:
    """Ejecuta una consulta de lectura. Con `max_cost`, antes la estima con EXPLAIN."""
    try:
        with psycopg.connect(dsn, connect_timeout=5) as conn:
            conn.read_only = True
            with conn.cursor() as cur:
                cur.execute("SELECT set_config('statement_timeout', %s, true)", (str(timeout_ms),))
                if max_cost is not None:
                    cur.execute(b"EXPLAIN (FORMAT JSON) " + query.encode())
                    plan = cur.fetchone()
                    cost = float(plan[0][0]["Plan"]["Total Cost"]) if plan else 0.0
                    if cost > max_cost:
                        raise QueryError(
                            f"La consulta es demasiado costosa (coste estimado {cost:,.0f}, "
                            f"límite {max_cost:,.0f}). Revisa que cada JOIN tenga su condición "
                            "ON y filtra o agrega antes de unir tablas grandes."
                        )
                # El SQL viene del modelo: se ejecuta como texto, sin parámetros.
                cur.execute(query.encode())
                if cur.description is None:
                    raise QueryError("La sentencia no devolvió filas: solo se permiten consultas.")
                columns = [col.name for col in cur.description]
                rows = cur.fetchmany(max_rows + 1)
            conn.rollback()
    except psycopg.Error as exc:
        raise QueryError(_describe(exc)) from exc

    truncated = len(rows) > max_rows
    return QueryResult(columns=columns, rows=rows[:max_rows], truncated=truncated)


def _describe(exc: psycopg.Error) -> str:
    diag = exc.diag
    parts = [diag.message_primary or str(exc).strip()]
    if diag.message_hint:
        parts.append(f"Pista: {diag.message_hint}")
    return " ".join(parts)
