"""Construcción de los documentos que se indexan: tablas, términos del glosario y ejemplos."""

import re
from dataclasses import dataclass, field
from typing import Any, Literal

import psycopg
from psycopg import sql

from app.rag.knowledge import Catalog, Example, GlossaryTerm
from app.sql.schema import SCHEMA, Table

Kind = Literal["table", "glossary", "example"]

# Columnas de texto con pocos valores distintos: se listan sus valores reales en el contexto.
MAX_DISTINCT_VALUES = 30
VALUE_TYPES = ("text", "character", "character varying")

_REFERENCES = re.compile(r"REFERENCES\s+(?:\w+\.)?(\w+)\s*\(")


@dataclass(frozen=True)
class Document:
    id: str
    kind: Kind
    name: str
    content: str  # texto que se embebe, se busca por texto completo y se muestra al modelo
    payload: dict[str, Any] = field(default_factory=dict)


class CatalogError(ValueError):
    """El catálogo menciona tablas o columnas que no existen en la base."""


def check_catalog(catalog: Catalog, tables: list[Table]) -> None:
    real = {t.name: {c.name for c in t.columns} for t in tables}
    problems = []
    for name, info in catalog.tables.items():
        if name not in real:
            problems.append(f"tabla desconocida '{name}'")
            continue
        problems.extend(
            f"columna desconocida '{name}.{col}'" for col in info.columns if col not in real[name]
        )
    for a, b in catalog.relations:
        problems.extend(f"relación con tabla desconocida '{t}'" for t in (a, b) if t not in real)
    if problems:
        raise CatalogError("Catálogo inconsistente con la base: " + "; ".join(problems))


def collect_column_values(dsn: str, tables: list[Table]) -> dict[str, dict[str, list[str]]]:
    """Valores reales de las columnas de texto con pocos valores distintos (por frecuencia)."""
    values: dict[str, dict[str, list[str]]] = {}
    with psycopg.connect(dsn) as conn:
        for table in tables:
            for column in table.columns:
                if column.data_type not in VALUE_TYPES:
                    continue
                query = sql.SQL(
                    "SELECT {col}::text FROM {tbl} WHERE {col} IS NOT NULL "
                    "GROUP BY 1 ORDER BY count(*) DESC LIMIT %s"
                ).format(col=sql.Identifier(column.name), tbl=sql.Identifier(SCHEMA, table.name))
                rows = conn.execute(query, (MAX_DISTINCT_VALUES + 1,)).fetchall()
                if 0 < len(rows) <= MAX_DISTINCT_VALUES:
                    values.setdefault(table.name, {})[column.name] = [r[0] for r in rows]
    return values


def referenced_tables(table: Table) -> list[str]:
    return [m.group(1) for c in table.constraints if (m := _REFERENCES.search(c))]


def render_table(table: Table, catalog: Catalog, values: dict[str, list[str]]) -> str:
    info = catalog.tables.get(table.name)
    header = f"TABLE {table.qualified_name} (~{table.approx_rows:,} filas)"
    if info and info.description:
        header += f" -- {info.description}"
    lines = [header]
    for col in table.columns:
        line = f"  {col.name} {col.data_type}{'' if col.nullable else ' NOT NULL'}"
        description = info.columns.get(col.name) if info else None
        if description:
            line += f" -- {description}"
        if col.name in values:
            shown = ", ".join(f"'{v}'" for v in values[col.name])
            line += f" Valores: {shown}."
        lines.append(line)
    lines.extend(f"  {c}" for c in table.constraints)
    return "\n".join(lines)


def table_documents(
    tables: list[Table], catalog: Catalog, values: dict[str, dict[str, list[str]]]
) -> list[Document]:
    return [
        Document(
            id=f"table:{t.name}",
            kind="table",
            name=t.name,
            content=render_table(t, catalog, values.get(t.name, {})),
            payload={"references": referenced_tables(t)},
        )
        for t in tables
    ]


def glossary_documents(terms: list[GlossaryTerm]) -> list[Document]:
    documents = []
    for term in terms:
        text = f"{term.term}"
        if term.synonyms:
            text += f" (sinónimos: {', '.join(term.synonyms)})"
        text += f": {term.definition}"
        if term.sql:
            text += f"\n  SQL: {term.sql}"
        documents.append(
            Document(id=f"glossary:{term.term}", kind="glossary", name=term.term, content=text)
        )
    return documents


def approved_example_document(candidate_id: str, question: str, sql_text: str) -> Document:
    """Ejemplo aprendido del feedback, aprobado por una persona."""
    return Document(
        id=f"example:approved:{candidate_id}",
        kind="example",
        name=question,
        content=question,
        payload={"sql": sql_text, "source": "feedback"},
    )


def example_documents(examples: list[Example]) -> list[Document]:
    # Se embebe solo la pregunta: lo que se compara es la pregunta del usuario con la del ejemplo.
    return [
        Document(
            id=f"example:{i}",
            kind="example",
            name=ex.question,
            content=ex.question,
            payload={"sql": ex.sql},
        )
        for i, ex in enumerate(examples, start=1)
    ]
