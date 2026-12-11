# Analista de Datos IA

Asistente que responde preguntas de negocio en lenguaje natural consultando una base de datos PostgreSQL real. Combina **LangGraph** (agente con autocorrección y aclaraciones), **RAG** sobre el esquema y un glosario de negocio (**LangChain** + `pgvector`) y una API **FastAPI** con streaming.

> *"¿Qué 5 categorías vendieron más en 2017 y cómo evolucionaron mes a mes?"*
> → respuesta explicada + gráfico + tabla + el SQL usado.

![Ranking de categorías con gráfico y tabla](docs/img/demo-ranking.jpg)

> 🚧 **Estado:** fase 7. Interfaz web con streaming, gráficos, seguimientos y aclaraciones, y **aprendizaje con feedback**: las respuestas valoradas con 👍/👎 se revisan en `/admin` y pasan a ser ejemplos del RAG. El agente (LangGraph + RAG en `pgvector`) acierta el **95–97 %** de 40 preguntas (77 % sin RAG), el **96 %** de las preguntas de seguimiento y pide aclaración en el **96 %** de las ambiguas ([resultados](docs/resultados.md)).

## API

| Endpoint | Qué hace |
|---|---|
| `POST /api/v1/conversations` | Crea una conversación |
| `POST /api/v1/conversations/{id}/messages` | Pregunta. Responde en **streaming SSE**: pasos del agente, SQL, resultados, aclaraciones, la respuesta token a token y un gráfico (KPI o Vega-Lite) |
| `POST /api/v1/conversations/{id}/resume` | Responde a una aclaración y continúa |
| `GET /api/v1/conversations/{id}` | Historial (persistido en Postgres) |
| `POST /api/v1/ask` | Una pregunta suelta, sin memoria ni aclaraciones (JSON) |
| `POST /api/v1/messages/{id}/feedback` | 👍/👎 sobre una respuesta; crea un ejemplo candidato |
| `GET /api/v1/admin/examples` · `POST …/{id}/approve` · `POST …/{id}/reject` | Revisión de candidatos: aprobar (con corrección opcional) los valida, ejecuta e indexa |
| `POST /api/v1/admin/reindex` | Reconstruye el índice del RAG, conservando los ejemplos aprobados |

Los endpoints `/admin` piden la cabecera `X-Admin-Token` con el valor de `ADMIN_TOKEN` del `.env` (sin valor, quedan deshabilitados). La interfaz de revisión está en `http://localhost:5173/admin`.

Documentación interactiva en `http://localhost:8000/docs`.

## Puesta en marcha

Requisitos: [Docker Desktop](https://www.docker.com/products/docker-desktop/), Python 3.12, [uv](https://docs.astral.sh/uv/) y Node 22.

```bash
cp .env.example .env              # y cambia las contraseñas
docker compose up -d --wait       # PostgreSQL 16 + pgvector en el puerto 5434

cd backend
uv sync                           # dependencias
uv run alembic upgrade head          # tablas de la aplicación (mensajes, feedback, ejemplos)
uv run python scripts/load_olist.py   # descarga Olist de Kaggle y lo carga (~1 min)
uv run python scripts/build_index.py  # índice del RAG (catálogo, glosario, ejemplos)
uv run uvicorn app.main:app --reload  # API en http://localhost:8000/docs
```

Interfaz web (en otra terminal):

```bash
cd frontend
npm install
npm run dev                       # http://localhost:5173 (redirige /api al backend en el puerto 8000)
```

Si el puerto 8000 está ocupado, arranca el backend en otro y usa `API_PROXY_TARGET=http://localhost:8010 npm run dev`.

Comprobaciones:

```bash
uv run pytest         # tests unitarios + integración (los de integración necesitan Docker)
uv run ruff check .   # lint
uv run mypy           # tipos
cd ../frontend && npm test && npm run typecheck   # frontend
```

Evaluación (40 preguntas con SQL de referencia, ver [backend/evals/dataset.yaml](backend/evals/dataset.yaml)):

```bash
uv run python -m evals.run_eval --check-references   # valida el SQL de referencia (sin API)
uv run python -m evals.run_eval --runs 3             # precisión del agente con RAG (media de 3)
uv run python -m evals.run_eval --agent graph        # fase 2, sin RAG
uv run python -m evals.run_eval --agent baseline     # fase 1, la línea base
uv run python -m evals.run_conversations --runs 3   # seguimientos y aclaraciones (fase 4)
```

## Documentación

| Documento | Contenido |
|---|---|
| [01 · Análisis](docs/01-analisis.md) | Problema, usuarios, alcance, requisitos, dataset, decisiones técnicas y riesgos |
| [02 · Arquitectura](docs/02-arquitectura.md) | Componentes, grafo del agente, diseño del RAG, seguridad SQL, API y estructura de carpetas |
| [03 · Plan](docs/03-plan.md) | Fases, tareas, hitos, plan de evaluación y decisiones pendientes |
| [Resultados](docs/resultados.md) | Precisión medida en cada fase y análisis de los fallos |

## Stack

Python 3.12 · FastAPI · LangGraph · LangChain · PostgreSQL 16 + pgvector · sqlglot · React 19 + TypeScript + Vite · Vega-Lite · Docker · GitHub Actions

## Datos

[Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) (CC BY-NC-SA 4.0): unos 100 000 pedidos reales anonimizados repartidos en 9 tablas.
