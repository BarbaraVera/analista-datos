"""Construye el índice del RAG (tablas, glosario y ejemplos) en rag.documents.

Uso (desde backend/):
    uv run python scripts/build_index.py                   # indexa
    uv run python scripts/build_index.py --check-examples  # solo ejecuta el SQL de los ejemplos
"""

import argparse
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings
from app.db.repository import Repository
from app.llm import get_embeddings
from app.rag.indexer import build_index
from app.rag.knowledge import load_examples
from app.rag.store import VectorStore
from app.sql.executor import QueryError, run_readonly_query


def check_examples(dsn: str) -> bool:
    ok = True
    for example in load_examples():
        try:
            result = run_readonly_query(dsn, example.sql)
            print(f"ok  {result.row_count:>4} filas  {example.question}")
        except QueryError as exc:
            ok = False
            print(f"ERR {example.question}\n    {exc}")
    return ok


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Índice del RAG")
    parser.add_argument("--check-examples", action="store_true")
    args = parser.parse_args()

    settings = get_settings()
    if args.check_examples:
        sys.exit(0 if check_examples(settings.analyst_dsn) else 1)

    repository = Repository(settings.app_dsn)
    approved = [(c.id, c.question, c.sql) for c in repository.approved_examples() if c.sql]
    stats = build_index(
        settings.analyst_dsn,
        VectorStore(settings.app_dsn),
        get_embeddings(settings),
        settings.embedding_model,
        approved=approved,
    )
    print(
        f"Índice creado: {stats.tables} tablas ({stats.columns_with_values} columnas con valores), "
        f"{stats.glossary} términos del glosario y {stats.examples} ejemplos "
        f"({len(approved)} aprendidos del feedback)."
    )


if __name__ == "__main__":
    main()
