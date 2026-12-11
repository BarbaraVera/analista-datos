import time
from dataclasses import dataclass, field
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from app.sql.executor import QueryError, QueryResult, run_readonly_query

SQL_SYSTEM_PROMPT = """\
Eres un analista de datos experto en PostgreSQL 16. Traduces preguntas de negocio a una \
única consulta SQL sobre esta base de datos de e-commerce:

{schema}

Reglas:
- Devuelve exactamente UNA sentencia SELECT (puede usar WITH). Nunca modifiques datos.
- Usa siempre nombres calificados (olist.tabla).
- Devuelve solo las columnas necesarias para responder, con alias claros.
- Si la pregunta pide un ranking o un "top N", ordena y usa LIMIT.
"""

ANSWER_SYSTEM_PROMPT = """\
Eres un analista de datos. Responde la pregunta del usuario en su mismo idioma, en 1 a 3 \
frases, usando solo los resultados de la consulta. Da las cifras clave con formato legible. \
Si los resultados están vacíos, dilo claramente."""

MAX_ROWS_IN_ANSWER_PROMPT = 30


class SQLGeneration(BaseModel):
    """Consulta SQL generada para responder la pregunta."""

    sql: str = Field(description="Una única consulta SELECT de PostgreSQL")
    explanation: str = Field(description="Qué calcula la consulta, en una frase")


@dataclass
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0

    def add(self, message: BaseMessage | None) -> None:
        usage = getattr(message, "usage_metadata", None)
        if usage:
            self.input_tokens += usage.get("input_tokens", 0)
            self.output_tokens += usage.get("output_tokens", 0)


@dataclass
class BaselineAnswer:
    question: str
    sql: str | None = None
    explanation: str | None = None
    result: QueryResult | None = None
    answer: str | None = None
    error: str | None = None
    latency_ms: int = 0
    usage: TokenUsage = field(default_factory=TokenUsage)


class BaselineAgent:
    def __init__(self, llm: BaseChatModel, schema_text: str, analyst_dsn: str) -> None:
        self._analyst_dsn = analyst_dsn
        self._sql_chain = ChatPromptTemplate.from_messages(
            [("system", SQL_SYSTEM_PROMPT), ("human", "{question}")]
        ).partial(schema=schema_text) | llm.with_structured_output(SQLGeneration, include_raw=True)
        self._answer_chain = (
            ChatPromptTemplate.from_messages(
                [
                    ("system", ANSWER_SYSTEM_PROMPT),
                    ("human", "Pregunta: {question}\n\nSQL:\n{sql}\n\nResultados:\n{results}"),
                ]
            )
            | llm
        )

    def generate_sql(self, question: str, usage: TokenUsage | None = None) -> SQLGeneration:
        output: dict[str, Any] = self._sql_chain.invoke({"question": question})  # type: ignore[assignment]
        if usage is not None:
            usage.add(output.get("raw"))
        parsed = output.get("parsed")
        if not isinstance(parsed, SQLGeneration):
            raise ValueError(f"El modelo no devolvió SQL válido: {output.get('parsing_error')}")
        return parsed

    def run(self, question: str, *, explain: bool = True) -> BaselineAnswer:
        started = time.perf_counter()
        out = BaselineAnswer(question=question)
        try:
            generation = self.generate_sql(question, out.usage)
            out.sql, out.explanation = generation.sql, generation.explanation
            out.result = run_readonly_query(self._analyst_dsn, generation.sql)
            if explain:
                message = self._answer_chain.invoke(
                    {
                        "question": question,
                        "sql": generation.sql,
                        "results": format_result(out.result),
                    }
                )
                out.usage.add(message)
                out.answer = message.text if isinstance(message, AIMessage) else str(message)
        except (QueryError, ValueError) as exc:
            out.error = str(exc)
        out.latency_ms = int((time.perf_counter() - started) * 1000)
        return out


def format_result(result: QueryResult, max_rows: int = MAX_ROWS_IN_ANSWER_PROMPT) -> str:
    lines = [" | ".join(result.columns)]
    lines.extend(" | ".join(str(v) for v in row) for row in result.rows[:max_rows])
    hidden = result.row_count - max_rows
    if hidden > 0 or result.truncated:
        lines.append(f"... ({result.row_count} filas en total{', truncado' * result.truncated})")
    return "\n".join(lines)
