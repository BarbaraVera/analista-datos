"""Validación estática del SQL generado, antes de que llegue a la base de datos.

Es la segunda capa de seguridad (la tercera es el rol de solo lectura). Además da errores
claros que el agente usa para corregirse. El SQL se analiza con sqlglot pero NUNCA se
regenera desde el árbol: así lo que se ejecuta es exactamente lo que se validó.
"""

import logging
from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

logging.getLogger("sqlglot").setLevel(logging.ERROR)

ALLOWED_SCHEMA = "olist"
DEFAULT_MAX_ROWS = 1000

# Funciones que leen archivos, duermen, cambian configuración o salen de la base.
FORBIDDEN_FUNCTIONS = frozenset(
    {
        "pg_sleep",
        "pg_sleep_for",
        "pg_sleep_until",
        "pg_read_file",
        "pg_read_binary_file",
        "pg_ls_dir",
        "pg_stat_file",
        "pg_file_write",
        "lo_import",
        "lo_export",
        "lo_get",
        "dblink",
        "dblink_exec",
        "dblink_connect",
        "pg_terminate_backend",
        "pg_cancel_backend",
        "pg_reload_conf",
        "pg_rotate_logfile",
        "set_config",
        "current_setting",
        "query_to_xml",
        "pg_advisory_lock",
    }
)

FORBIDDEN_NODES: tuple[type[exp.Expression], ...] = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Drop,
    exp.Create,
    exp.Alter,
    exp.TruncateTable,
    exp.Copy,
    exp.Command,
    exp.Grant,
    exp.Set,
    exp.Lock,
)


class SQLValidationError(ValueError):
    """El SQL no es una consulta de lectura permitida. El mensaje sirve al modelo para corregir."""


@dataclass(frozen=True)
class ValidatedSQL:
    sql: str
    tables: tuple[str, ...]
    limit_added: bool


def validate_sql(
    sql: str, allowed_tables: frozenset[str], *, max_rows: int = DEFAULT_MAX_ROWS
) -> ValidatedSQL:
    text = sql.strip().rstrip(";").strip()
    if not text:
        raise SQLValidationError("La consulta está vacía.")

    try:
        statements = [s for s in sqlglot.parse(text, read="postgres") if s is not None]
    except ParseError as exc:
        raise SQLValidationError(f"SQL con errores de sintaxis: {_first_line(exc)}") from exc

    if len(statements) != 1:
        raise SQLValidationError(
            f"Se esperaba UNA sola sentencia y hay {len(statements)}. No uses ';' para encadenar."
        )
    statement = statements[0]

    if not isinstance(statement, exp.Query):
        raise SQLValidationError(
            f"Solo se permiten consultas SELECT; se recibió {statement.key.upper()}."
        )

    for node in statement.walk():
        if isinstance(node, FORBIDDEN_NODES):
            raise SQLValidationError(
                f"Operación no permitida dentro de la consulta: {node.key.upper()}."
            )
        if isinstance(node, exp.Select) and node.args.get("into"):
            raise SQLValidationError("SELECT ... INTO crea tablas y no está permitido.")
        if isinstance(node, exp.Select) and node.args.get("locks"):
            raise SQLValidationError("FOR UPDATE / FOR SHARE no están permitidos.")
        if isinstance(node, exp.Func):
            name = _function_name(node)
            if name in FORBIDDEN_FUNCTIONS:
                raise SQLValidationError(f"La función {name}() no está permitida.")

    tables = _check_tables(statement, allowed_tables)

    limit_added = statement.args.get("limit") is None
    if limit_added:
        # En una línea nueva: un comentario "--" al final no puede anular el LIMIT.
        text = f"{text}\nLIMIT {max_rows}"

    return ValidatedSQL(sql=text, tables=tables, limit_added=limit_added)


def _check_tables(statement: exp.Query, allowed_tables: frozenset[str]) -> tuple[str, ...]:
    cte_names = {cte.alias_or_name.lower() for cte in statement.find_all(exp.CTE)}
    used: list[str] = []
    for table in statement.find_all(exp.Table):
        if isinstance(table.this, exp.Func):  # funciones de tabla: se revisan como funciones
            continue
        name, schema = table.name.lower(), table.db.lower()
        if not schema and name in cte_names:
            continue
        if schema and schema != ALLOWED_SCHEMA:
            raise SQLValidationError(
                f"El esquema '{schema}' no está permitido. Usa solo tablas de {ALLOWED_SCHEMA}."
            )
        if name not in allowed_tables:
            available = ", ".join(f"{ALLOWED_SCHEMA}.{t}" for t in sorted(allowed_tables))
            raise SQLValidationError(
                f"La tabla '{name}' no existe o no está permitida. Tablas disponibles: {available}."
            )
        used.append(f"{ALLOWED_SCHEMA}.{name}")
    return tuple(dict.fromkeys(used))


def _function_name(node: exp.Func) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.name).lower()
    return node.sql_name().lower()


def _first_line(exc: Exception) -> str:
    return str(exc).strip().splitlines()[0][:300]
