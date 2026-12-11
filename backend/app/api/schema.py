"""Catálogo de datos para el frontend: tablas, columnas y preguntas sugeridas."""

from functools import lru_cache

from fastapi import APIRouter
from pydantic import BaseModel

from app.config import get_settings
from app.rag.knowledge import load_catalog
from app.sql.schema import load_schema

router = APIRouter(tags=["schema"])

# Preguntas para empezar: muestran rankings, series, glosario, aclaraciones e inglés.
SUGGESTIONS = [
    "¿Cuáles fueron las ventas de cada mes de 2017?",
    "¿Qué 5 categorías vendieron más en 2018?",
    "¿Qué porcentaje de pedidos llegó tarde en cada estado?",
    "¿Cuál es la tasa de recompra?",
    "¿Cuál es el mejor vendedor?",
    "What is the average delivery time by customer state?",
]


class ColumnOut(BaseModel):
    name: str
    type: str
    description: str | None


class TableOut(BaseModel):
    name: str
    description: str | None
    approx_rows: int
    columns: list[ColumnOut]


class SchemaOut(BaseModel):
    context: str
    tables: list[TableOut]
    suggestions: list[str]


@lru_cache
def _schema() -> SchemaOut:
    catalog = load_catalog()
    tables = []
    for table in load_schema(get_settings().analyst_dsn):
        info = catalog.tables.get(table.name)
        tables.append(
            TableOut(
                name=table.name,
                description=info.description if info else None,
                approx_rows=table.approx_rows,
                columns=[
                    ColumnOut(
                        name=c.name,
                        type=c.data_type,
                        description=info.columns.get(c.name) if info else None,
                    )
                    for c in table.columns
                ],
            )
        )
    return SchemaOut(context=catalog.context, tables=tables, suggestions=SUGGESTIONS)


@router.get("/schema")
def get_schema() -> SchemaOut:
    return _schema()
