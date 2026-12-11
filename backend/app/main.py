from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import __version__
from app.api.admin import router as admin_router
from app.api.ask import router as ask_router
from app.api.conversations import router as conversations_router
from app.api.deps import close_resources
from app.api.feedback import router as feedback_router
from app.api.health import router as health_router
from app.api.schema import router as schema_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    yield
    close_resources()  # cierra el pool de conexiones del checkpointer


def create_app() -> FastAPI:
    app = FastAPI(
        title="Analista de Datos IA",
        description="Preguntas de negocio en lenguaje natural → SQL → respuesta con datos.",
        version=__version__,
        lifespan=lifespan,
    )
    for router in (
        health_router,
        schema_router,
        ask_router,
        conversations_router,
        feedback_router,
        admin_router,
    ):
        app.include_router(router, prefix="/api/v1")
    return app


app = create_app()
