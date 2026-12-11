"""Almacén de documentos en PostgreSQL con pgvector (vectores) y tsvector (texto completo)."""

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from app.rag.documents import Document, Kind

RAG_SCHEMA = "rag"
DEFAULT_TABLE = "documents"

# Palabras vacías frecuentes (es/en) que no aportan a la búsqueda por texto.
_STOPWORDS_TEXT = """
    cual cuales cuanto cuantos cuanta cuantas como donde cuando que quien quienes para por con
    los las del una uno unos unas este esta estos estas ese esa hay fue fueron son ser mas
    the what which how many much who where when for with from that this are was were does did
"""
STOPWORDS = frozenset(_STOPWORDS_TEXT.split())


@dataclass(frozen=True)
class StoredDocument:
    id: str
    kind: Kind
    name: str
    content: str
    payload: dict[str, Any]


def vector_literal(embedding: list[float]) -> str:
    return "[" + ",".join(f"{x:.7f}" for x in embedding) + "]"


def text_query(question: str) -> str | None:
    """Consulta OR con prefijos: 'ventas totales' → 'venta:* | total:*' (tolera plurales)."""
    tokens = []
    for word in re.findall(r"\w+", question.lower()):
        if len(word) < 3 or _strip_accents(word) in STOPWORDS or word.isdigit():
            continue
        stem = word[: max(4, len(word) - 2)] if len(word) > 5 else word
        tokens.append(f"{stem}:*")
    return " | ".join(dict.fromkeys(tokens)) or None


def _strip_accents(word: str) -> str:
    decomposed = unicodedata.normalize("NFD", word)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


class VectorStore:
    def __init__(self, dsn: str, table: str = DEFAULT_TABLE) -> None:
        self._dsn = dsn
        self._table = sql.Identifier(RAG_SCHEMA, table)

    def ensure_schema(self) -> None:
        with psycopg.connect(self._dsn) as conn:
            conn.execute(
                sql.SQL(
                    """
                    CREATE TABLE IF NOT EXISTS {t} (
                        id        text PRIMARY KEY,
                        kind      text NOT NULL,
                        name      text NOT NULL,
                        content   text NOT NULL,
                        payload   jsonb NOT NULL DEFAULT '{{}}',
                        model     text NOT NULL,
                        embedding vector NOT NULL,
                        tsv       tsvector
                                  GENERATED ALWAYS AS (to_tsvector('simple', content)) STORED
                    )
                    """
                ).format(t=self._table)
            )

    def replace_all(
        self, documents: list[Document], embeddings: list[list[float]], model: str
    ) -> None:
        """Sustituye todo el índice en una transacción: nunca queda a medias."""
        self.ensure_schema()
        with psycopg.connect(self._dsn) as conn, conn.cursor() as cur:
            cur.execute(sql.SQL("DELETE FROM {t}").format(t=self._table))
            cur.executemany(
                sql.SQL(
                    "INSERT INTO {t} (id, kind, name, content, payload, model, embedding) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s::vector)"
                ).format(t=self._table),
                [
                    (d.id, d.kind, d.name, d.content, Jsonb(d.payload), model, vector_literal(e))
                    for d, e in zip(documents, embeddings, strict=True)
                ],
            )

    def upsert(self, document: Document, embedding: list[float], model: str) -> None:
        """Añade o sustituye un documento sin reconstruir el índice (ejemplos aprobados)."""
        self.ensure_schema()
        with psycopg.connect(self._dsn) as conn:
            conn.execute(
                sql.SQL(
                    "INSERT INTO {t} (id, kind, name, content, payload, model, embedding) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s::vector) "
                    "ON CONFLICT (id) DO UPDATE SET kind = EXCLUDED.kind, name = EXCLUDED.name, "
                    "content = EXCLUDED.content, payload = EXCLUDED.payload, "
                    "model = EXCLUDED.model, embedding = EXCLUDED.embedding"
                ).format(t=self._table),
                (
                    document.id,
                    document.kind,
                    document.name,
                    document.content,
                    Jsonb(document.payload),
                    model,
                    vector_literal(embedding),
                ),
            )

    def drop(self) -> None:
        with psycopg.connect(self._dsn) as conn:
            conn.execute(sql.SQL("DROP TABLE IF EXISTS {t}").format(t=self._table))

    def counts(self) -> dict[str, int]:
        try:
            with psycopg.connect(self._dsn) as conn:
                rows = conn.execute(
                    sql.SQL("SELECT kind, count(*) FROM {t} GROUP BY kind").format(t=self._table)
                ).fetchall()
        except psycopg.errors.UndefinedTable:
            return {}
        return {kind: n for kind, n in rows}

    def all(self, kind: Kind) -> list[StoredDocument]:
        with psycopg.connect(self._dsn) as conn:
            rows = conn.execute(
                sql.SQL(
                    "SELECT id, kind, name, content, payload FROM {t} WHERE kind = %s ORDER BY id"
                ).format(t=self._table),
                (kind,),
            ).fetchall()
        return [StoredDocument(*row) for row in rows]

    def vector_search(self, kind: Kind, embedding: list[float], k: int) -> list[str]:
        with psycopg.connect(self._dsn) as conn:
            rows = conn.execute(
                sql.SQL(
                    "SELECT id FROM {t} WHERE kind = %s ORDER BY embedding <=> %s::vector LIMIT %s"
                ).format(t=self._table),
                (kind, vector_literal(embedding), k),
            ).fetchall()
        return [r[0] for r in rows]

    def text_search(self, kind: Kind, question: str, k: int) -> list[str]:
        query = text_query(question)
        if query is None:
            return []
        with psycopg.connect(self._dsn) as conn:
            rows = conn.execute(
                sql.SQL(
                    "SELECT id FROM {t}, to_tsquery('simple', %s) q "
                    "WHERE kind = %s AND tsv @@ q ORDER BY ts_rank(tsv, q) DESC LIMIT %s"
                ).format(t=self._table),
                (query, kind, k),
            ).fetchall()
        return [r[0] for r in rows]
