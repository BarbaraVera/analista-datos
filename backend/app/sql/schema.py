"""Lectura del esquema `olist` desde el catálogo de PostgreSQL.

Se usa el rol de solo lectura: solo ve lo que el modelo podrá consultar.
"""

from dataclasses import dataclass, field

import psycopg

SCHEMA = "olist"

_COLUMNS_SQL = """
SELECT table_name, column_name, data_type, is_nullable = 'YES'
FROM information_schema.columns
WHERE table_schema = %s
ORDER BY table_name, ordinal_position
"""

_CONSTRAINTS_SQL = """
SELECT cls.relname, pg_get_constraintdef(con.oid)
FROM pg_constraint con
JOIN pg_class cls ON cls.oid = con.conrelid
JOIN pg_namespace nsp ON nsp.oid = cls.relnamespace
WHERE nsp.nspname = %s AND con.contype IN ('p', 'f')
ORDER BY cls.relname, con.contype DESC, con.conname
"""

_ROWS_SQL = """
SELECT cls.relname, greatest(cls.reltuples, 0)::bigint
FROM pg_class cls
JOIN pg_namespace nsp ON nsp.oid = cls.relnamespace
WHERE nsp.nspname = %s AND cls.relkind = 'r'
"""


@dataclass(frozen=True)
class Column:
    name: str
    data_type: str
    nullable: bool


@dataclass
class Table:
    name: str
    columns: list[Column] = field(default_factory=list)
    constraints: list[str] = field(default_factory=list)
    approx_rows: int = 0

    @property
    def qualified_name(self) -> str:
        return f"{SCHEMA}.{self.name}"


def load_schema(dsn: str) -> list[Table]:
    tables: dict[str, Table] = {}
    with psycopg.connect(dsn, connect_timeout=5) as conn:
        for table, column, data_type, nullable in conn.execute(_COLUMNS_SQL, (SCHEMA,)):
            tables.setdefault(table, Table(table)).columns.append(
                Column(column, data_type, nullable)
            )
        for table, definition in conn.execute(_CONSTRAINTS_SQL, (SCHEMA,)):
            if table in tables:
                tables[table].constraints.append(definition)
        for table, rows in conn.execute(_ROWS_SQL, (SCHEMA,)):
            if table in tables:
                tables[table].approx_rows = rows
    return sorted(tables.values(), key=lambda t: t.name)


def render_schema(tables: list[Table]) -> str:
    """Representación compacta del esquema para el prompt."""
    blocks = []
    for table in tables:
        lines = [f"TABLE {table.qualified_name}  (~{table.approx_rows:,} filas)"]
        for col in table.columns:
            null = "" if col.nullable else " NOT NULL"
            lines.append(f"  {col.name} {col.data_type}{null}")
        lines.extend(f"  {constraint}" for constraint in table.constraints)
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)
