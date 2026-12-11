import logging
from typing import Annotated, Literal

import psycopg
from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel

from app import __version__
from app.config import Settings, get_settings

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])

CheckResult = Literal["ok", "error", "configured", "missing_api_key"]


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded", "error"]
    version: str
    llm_model: str
    checks: dict[str, CheckResult]


def check_database(dsn: str) -> CheckResult:
    try:
        with psycopg.connect(dsn, connect_timeout=3) as conn:
            conn.execute("SELECT 1")
    except psycopg.Error as exc:
        logger.warning("Fallo de conexión a la base de datos: %s", exc.__class__.__name__)
        return "error"
    return "ok"


# Endpoint síncrono a propósito: FastAPI lo ejecuta en un hilo y así no bloquea el event loop.
@router.get("/health")
def health(
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
) -> HealthResponse:
    checks: dict[str, CheckResult] = {
        "database_app": check_database(settings.app_dsn),
        "database_analyst": check_database(settings.analyst_dsn),
        "llm": "configured" if settings.llm_api_key else "missing_api_key",
    }

    if checks["database_app"] != "ok" or checks["database_analyst"] != "ok":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        overall: Literal["ok", "degraded", "error"] = "error"
    elif checks["llm"] != "configured":
        overall = "degraded"
    else:
        overall = "ok"

    return HealthResponse(
        status=overall, version=__version__, llm_model=settings.llm_model, checks=checks
    )
