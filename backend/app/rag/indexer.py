"""Construye el índice del RAG: lee la base y los YAML, embebe y guarda en pgvector."""

from dataclasses import dataclass
from pathlib import Path

from langchain_core.embeddings import Embeddings

from app.rag.documents import (
    Document,
    approved_example_document,
    check_catalog,
    collect_column_values,
    example_documents,
    glossary_documents,
    table_documents,
)
from app.rag.knowledge import KNOWLEDGE_DIR, load_catalog, load_examples, load_glossary
from app.rag.store import VectorStore
from app.sql.schema import load_schema


@dataclass(frozen=True)
class IndexStats:
    tables: int
    glossary: int
    examples: int
    columns_with_values: int


def build_index(
    analyst_dsn: str,
    store: VectorStore,
    embeddings: Embeddings,
    model_name: str,
    knowledge_dir: Path = KNOWLEDGE_DIR,
    approved: list[tuple[str, str, str]] | None = None,
) -> IndexStats:
    """Reconstruye el índice. `approved` = (id, pregunta, sql) de los ejemplos aprobados en la
    aplicación, para que reindexar no borre lo aprendido del feedback."""
    tables = load_schema(analyst_dsn)
    catalog = load_catalog(knowledge_dir)
    check_catalog(catalog, tables)
    values = collect_column_values(analyst_dsn, tables)

    documents: list[Document] = [
        *table_documents(tables, catalog, values),
        *glossary_documents(load_glossary(knowledge_dir)),
        *example_documents(load_examples(knowledge_dir)),
        *(approved_example_document(*item) for item in approved or []),
    ]
    vectors = embeddings.embed_documents([d.content for d in documents])
    store.replace_all(documents, vectors, model_name)

    def count(kind: str) -> int:
        return sum(d.kind == kind for d in documents)

    return IndexStats(
        tables=count("table"),
        glossary=count("glossary"),
        examples=count("example"),
        columns_with_values=sum(len(cols) for cols in values.values()),
    )
