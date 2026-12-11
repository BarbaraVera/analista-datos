"""Carga de los archivos de conocimiento escritos a mano (backend/knowledge/*.yaml)."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

KNOWLEDGE_DIR = Path(__file__).resolve().parents[2] / "knowledge"


@dataclass(frozen=True)
class TableInfo:
    description: str
    columns: dict[str, str]


@dataclass(frozen=True)
class Catalog:
    context: str
    tables: dict[str, TableInfo]
    relations: list[tuple[str, str]] = field(default_factory=list)


@dataclass(frozen=True)
class GlossaryTerm:
    term: str
    definition: str
    synonyms: tuple[str, ...] = ()
    sql: str | None = None


@dataclass(frozen=True)
class Example:
    question: str
    sql: str


def _read(name: str, directory: Path) -> Any:
    return yaml.safe_load((directory / name).read_text(encoding="utf-8"))


def load_catalog(directory: Path = KNOWLEDGE_DIR) -> Catalog:
    data = _read("catalog.yaml", directory)
    tables = {
        name: TableInfo(info.get("description", ""), dict(info.get("columns") or {}))
        for name, info in data["tables"].items()
    }
    relations = [(a, b) for a, b in data.get("relations", [])]
    return Catalog(context=data.get("context", "").strip(), tables=tables, relations=relations)


def load_glossary(directory: Path = KNOWLEDGE_DIR) -> list[GlossaryTerm]:
    return [
        GlossaryTerm(
            term=item["term"],
            definition=item["definition"].strip(),
            synonyms=tuple(item.get("synonyms", [])),
            sql=(item.get("sql") or "").strip() or None,
        )
        for item in _read("glossary.yaml", directory)["terms"]
    ]


def load_examples(directory: Path = KNOWLEDGE_DIR) -> list[Example]:
    return [
        Example(question=item["question"].strip(), sql=item["sql"].strip())
        for item in _read("examples.yaml", directory)["examples"]
    ]
