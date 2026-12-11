"""Recuperación híbrida (vectores + texto completo, fusionados con RRF) y armado del contexto."""

from collections import deque
from dataclasses import dataclass, field
from typing import Literal

from langchain_core.embeddings import Embeddings

from app.rag.documents import Kind
from app.rag.store import StoredDocument, VectorStore

SchemaMode = Literal["full", "retrieved"]
RRF_K = 60


def reciprocal_rank_fusion(rankings: list[list[str]], k: int = RRF_K) -> list[str]:
    scores: dict[str, float] = {}
    for ranking in rankings:
        for position, doc_id in enumerate(ranking):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + position + 1)
    return sorted(scores, key=lambda d: scores[d], reverse=True)


def join_path_tables(selected: list[str], edges: dict[str, set[str]]) -> list[str]:
    """Añade las tablas intermedias del camino más corto entre cada par de tablas elegidas.

    Ej.: customers + order_items necesitan orders para poder unirse.
    """
    result = list(dict.fromkeys(selected))
    for i, start in enumerate(selected):
        for goal in selected[i + 1 :]:
            for table in _shortest_path(start, goal, edges):
                if table not in result:
                    result.append(table)
    return result


def _shortest_path(start: str, goal: str, edges: dict[str, set[str]]) -> list[str]:
    previous: dict[str, str | None] = {start: None}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        if node == goal:
            path = []
            current: str | None = node
            while current is not None:
                path.append(current)
                current = previous[current]
            return path[::-1]
        for neighbor in edges.get(node, ()):
            if neighbor not in previous:
                previous[neighbor] = node
                queue.append(neighbor)
    return []


@dataclass
class RetrievedContext:
    tables: list[StoredDocument]
    glossary: list[StoredDocument] = field(default_factory=list)
    examples: list[StoredDocument] = field(default_factory=list)

    def render(self, context: str = "") -> str:
        parts = []
        if context:
            parts.append(f"CONTEXTO DE LOS DATOS:\n{context}")
        parts.append("ESQUEMA:\n" + "\n\n".join(t.content for t in self.tables))
        if self.glossary:
            terms = "\n".join(f"- {g.content}" for g in self.glossary)
            parts.append(
                "DEFINICIONES DE NEGOCIO (obligatorias cuando la pregunta usa estos términos):\n"
                + terms
            )
        if self.examples:
            shots = "\n\n".join(
                f"Pregunta: {e.name}\nSQL:\n{e.payload.get('sql', '')}" for e in self.examples
            )
            parts.append(
                "EJEMPLOS VERIFICADOS (consultas correctas para preguntas parecidas; "
                "adapta el patrón, no los copies si la pregunta es distinta):\n" + shots
            )
        return "\n\n".join(parts)

    def summary(self) -> dict[str, list[str]]:
        return {
            "tables": [t.name for t in self.tables],
            "glossary": [g.name for g in self.glossary],
            "examples": [e.name for e in self.examples],
        }


class KnowledgeRetriever:
    def __init__(
        self,
        store: VectorStore,
        embeddings: Embeddings,
        *,
        context: str = "",
        relations: list[tuple[str, str]] | None = None,
        schema_mode: SchemaMode = "full",
        k_tables: int = 4,
        k_glossary: int = 5,
        k_examples: int = 4,
        use_examples: bool = True,
    ) -> None:
        self._store = store
        self._embeddings = embeddings
        self.context = context
        self.schema_mode = schema_mode
        self._k = {"table": k_tables, "glossary": k_glossary, "example": k_examples}
        self.use_examples = use_examples

        self._docs = {d.id: d for kind in ("table", "glossary", "example") for d in store.all(kind)}
        if not any(d.kind == "table" for d in self._docs.values()):
            raise ValueError("El índice del RAG está vacío. Ejecuta scripts/build_index.py.")
        self._edges: dict[str, set[str]] = {}
        for doc in self._docs.values():
            if doc.kind == "table":
                for target in doc.payload.get("references", []):
                    self._link(doc.name, target)
        for a, b in relations or []:
            self._link(a, b)

    def _link(self, a: str, b: str) -> None:
        self._edges.setdefault(a, set()).add(b)
        self._edges.setdefault(b, set()).add(a)

    def _hybrid(self, kind: Kind, question: str, embedding: list[float]) -> list[StoredDocument]:
        k = self._k[kind]
        fused = reciprocal_rank_fusion(
            [
                self._store.vector_search(kind, embedding, k * 2),
                self._store.text_search(kind, question, k * 2),
            ]
        )
        return [self._docs[doc_id] for doc_id in fused[:k] if doc_id in self._docs]

    def all_tables(self) -> list[StoredDocument]:
        return sorted((d for d in self._docs.values() if d.kind == "table"), key=lambda d: d.name)

    def retrieve(self, question: str) -> RetrievedContext:
        embedding = self._embeddings.embed_query(question)
        if self.schema_mode == "full":
            tables = self.all_tables()
        else:
            chosen = [d.name for d in self._hybrid("table", question, embedding)]
            names = join_path_tables(chosen, self._edges)
            tables = [self._docs[f"table:{n}"] for n in names if f"table:{n}" in self._docs]
        return RetrievedContext(
            tables=tables,
            glossary=self._hybrid("glossary", question, embedding),
            examples=self._hybrid("example", question, embedding) if self.use_examples else [],
        )
