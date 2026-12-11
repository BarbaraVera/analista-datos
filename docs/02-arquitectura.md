# 02 · Arquitectura

## 1. Vista general

```
┌──────────────┐   SSE / REST   ┌──────────────────────────────────────────┐
│  Frontend    │ ─────────────> │  FastAPI                                  │
│ React + Vite │ <───────────── │  /conversations  /feedback  /admin        │
│ react-vega   │                │        │                                  │
└──────────────┘                │        v                                  │
                                │  LangGraph (grafo del agente)             │
                                │   ├─ LangChain: prompts, salida estruct.  │
                                │   ├─ Retrievers (RAG)                     │
                                │   └─ Herramientas SQL (validar/ejecutar)  │
                                └───────┬───────────────┬──────────────────┘
                                        │               │
                     ┌──────────────────v──┐   ┌────────v─────────┐
                     │ PostgreSQL 16       │   │ API del modelo   │
                     │  ├─ olist   (datos, │   │ (OpenAI)         │
                     │  │   rol solo lect.)│   └──────────────────┘
                     │  ├─ app     (conv., │
                     │  │   feedback)      │
                     │  ├─ rag     (pgvec.)│
                     │  └─ checkpoints     │
                     └─────────────────────┘
```

Un solo servicio de Postgres con **esquemas separados** y **dos roles**:
- `analyst_ro`: solo `SELECT` sobre el esquema `olist`. Es el **único** rol con el que se ejecuta el SQL generado.
- `app_rw`: lectura y escritura sobre `app`, `rag` y `checkpoints`. Nunca ejecuta SQL generado por el modelo.

## 2. El grafo del agente (LangGraph)

```
                     START
                       │
                       v
                ┌─────────────┐  fuera de tema / peligroso
                │  guardrail  │ ───────────────────────────> respuesta_rechazo ─> END
                └──────┬──────┘
                       v
                ┌─────────────┐
                │ contextual. │  reescribe "¿y por mes?" como pregunta completa
                └──────┬──────┘
                       v
                ┌─────────────┐
                │  recuperar  │  RAG: tablas/columnas + glosario + ejemplos
                └──────┬──────┘
                       v
                ┌─────────────┐  ambigua
                │ ambigüedad  │ ──────────> interrupt(): pregunta al usuario ─┐
                └──────┬──────┘                                             │
                       │ clara  <──────────── el usuario responde ──────────┘
                       v
                ┌─────────────┐
           ┌──> │ generar_sql │  salida estructurada: sql, tablas, supuestos
           │    └──────┬──────┘
           │           v
           │    ┌─────────────┐  error y reintentos < 3
           ├─── │  validar    │  sqlglot: solo SELECT, lista blanca, LIMIT
           │    └──────┬──────┘
           │           v
           │    ┌─────────────┐  error y reintentos < 3
           └─── │  ejecutar   │  EXPLAIN → ejecución con timeout (rol analyst_ro)
                └──────┬──────┘
                       │ ok                       reintentos agotados
                       v                          ─────────────> explicar_fallo ─> END
                ┌─────────────┐
                │  analizar   │  respuesta en lenguaje natural + supuestos
                └──────┬──────┘
                       v
                ┌─────────────┐
                │  graficar   │  elige tipo y genera la especificación Vega-Lite
                └──────┬──────┘
                       v
                      END
```

### Estado del grafo

```python
class AgentState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]  # historial de la conversación
    question: str                 # pregunta original del turno
    standalone_question: str      # pregunta reescrita con contexto
    intent: Literal["data", "off_topic", "unsafe"]
    retrieved: RetrievedContext   # tablas, columnas, glosario, ejemplos
    clarification: str | None     # respuesta del usuario a la aclaración
    sql: str | None
    sql_assumptions: list[str]
    error: str | None             # último error de validación o ejecución
    attempts: int
    result: QueryResult | None    # columnas, filas (truncadas), total
    answer: str | None
    chart: dict | None            # especificación Vega-Lite
```

### Reglas de las aristas condicionales

| Desde | Condición | Hacia |
|---|---|---|
| `guardrail` | `intent != "data"` | `respuesta_rechazo` |
| `ambigüedad` | ambigua y aún sin aclaración | `interrupt()` y luego vuelve a `ambigüedad` |
| `validar` / `ejecutar` | error y `attempts < 3` | `generar_sql` (con el error en el prompt) |
| `validar` / `ejecutar` | error y `attempts >= 3` | `explicar_fallo` |
| `ejecutar` | resultado vacío y primer intento | `generar_sql` con la pista "resultado vacío, revisa los filtros" |

### Persistencia (implementado en la fase 4)
- **Checkpointer:** `PostgresSaver` (síncrono) sobre un pool de conexiones del rol `app_rw`, con
  `search_path=checkpoints`. El `thread_id` es el `conversation_id`. Se eligió el saver síncrono
  porque el grafo se ejecuta de forma síncrona en el threadpool de FastAPI, y así se evita la
  incompatibilidad de psycopg asíncrono con el event loop por defecto de Windows.
- **Estado por turno:** solo `messages` se acumula entre turnos (reducer `add_messages`). El resto
  (intentos, errores, resultado, tokens) se reinicia al empezar cada pregunta (`turn_input`).
- **Serialización:** `QueryResult` se registra explícitamente en `allowed_msgpack_modules`.
  LangGraph bloqueará en el futuro la deserialización de tipos no registrados.
- **Aclaraciones:** `check_ambiguity` (LLM) decide y `ask_user` llama a `interrupt()`. Están
  separados para que al reanudar no se repita la llamada al modelo: LangGraph vuelve a ejecutar
  desde el principio el nodo interrumpido. Solo se activan con
  `configurable.allow_clarification=True` (en `/conversations`; no en `/ask` ni en la evaluación
  principal).

## 3. Diseño del RAG

El RAG trabaja sobre **conocimiento de la base de datos**, no sobre documentos largos. Hay tres colecciones en `pgvector`:

| Colección | Unidad indexada | Origen | Ejemplo |
|---|---|---|---|
| `schema` | Una tabla, con sus columnas, tipos, descripción, claves foráneas y 3 valores de muestra | Introspección automática + descripciones escritas a mano en `catalog.yaml` | `olist.orders: un pedido. order_status ∈ {delivered, shipped, canceled…}` |
| `glossary` | Un término de negocio con su definición y la expresión SQL que le corresponde | `glossary.yaml` | `ventas → SUM(order_items.price) con order_status = 'delivered'` |
| `examples` | Un par pregunta → SQL verificado | `examples.yaml` + feedback aprobado | `"Top 5 estados por ingresos" → SELECT …` |

**Recuperación (nodo `recuperar`):**
1. Búsqueda **híbrida**: vectores (embeddings) + texto completo de Postgres (`tsvector`), combinadas con *Reciprocal Rank Fusion*.
2. **Expansión por claves foráneas:** si se recupera `order_items`, se añaden `orders` y `products`, porque el JOIN las necesitará.
3. Límites: hasta 6 tablas, 5 términos de glosario y 4 ejemplos, con un tope de tokens.

**Esquema completo o tablas recuperadas (medido en la fase 3):** con 9 tablas, el esquema completo
enriquecido (unos 2 500 tokens) da mejor precisión que recuperar tablas: 96,7 % frente a 91,7 %. La API usa
el modo `full`. El modo `retrieved` (búsqueda híbrida + tablas puente por el camino más corto de
claves foráneas) queda implementado para bases con cientos de tablas (v2).

**Embeddings:** OpenAI `text-embedding-3-small` (configurable con `EMBEDDING_MODEL`). Los documentos se
guardan en `rag.documents` con una columna `vector` y otra `tsvector` generada; el índice se reconstruye
con `scripts/build_index.py` o `POST /api/v1/admin/reindex` (cabecera `X-Admin-Token`).

## 4. Seguridad del SQL (defensa en profundidad)

1. **Guardrail del modelo:** clasifica la intención (`data` / `off_topic` / `unsafe`).
2. **Validación AST con `sqlglot`:**
   - Exactamente **una** sentencia, y debe ser `SELECT` (se permiten CTE con `WITH`).
   - Ningún nodo `Insert`, `Update`, `Delete`, `Drop`, `Alter`, `Create`, `Copy`, `Grant` ni llamadas a funciones peligrosas (`pg_sleep`, `pg_read_file`, `dblink`…).
   - Todas las tablas deben estar en la lista blanca (`olist.*`).
   - Si no hay `LIMIT`, se añade `LIMIT 1000`.
3. **Base de datos:**
   - Se ejecuta con el rol `analyst_ro`, que solo tiene `SELECT`.
   - La transacción es `READ ONLY` y lleva `SET LOCAL statement_timeout = '10s'`.
   - Antes se ejecuta `EXPLAIN`; si el costo estimado supera un umbral, se rechaza y se pide reformular.
4. **Tests de seguridad:** un conjunto de preguntas maliciosas (inyección de prompt, `DROP`, varias sentencias con `;`, funciones del sistema) que deben fallar siempre. Se ejecutan en CI.

## 5. API (FastAPI)

Prefijo `/api/v1`.

| Método | Ruta | Descripción |
|---|---|---|
| `POST` | `/conversations` | Crea una conversación y devuelve `conversation_id` |
| `GET` | `/conversations/{id}` | Historial de mensajes y resultados |
| `POST` | `/conversations/{id}/messages` | Envía una pregunta. Responde con un **stream SSE** de eventos |
| `POST` | `/conversations/{id}/resume` | Responde a una aclaración pendiente y reanuda el grafo (también por SSE) |
| `POST` | `/messages/{message_id}/feedback` | 👍 o 👎 con comentario opcional |
| `GET` | `/admin/examples/pending` | Ejemplos candidatos pendientes de revisión |
| `POST` | `/admin/examples/{id}/approve` | Aprueba un ejemplo y lo añade al índice `examples` |
| `POST` | `/admin/reindex` | Regenera los índices `schema` y `glossary` |
| `GET` | `/schema` | Catálogo de tablas (para mostrarlo en el frontend) |
| `GET` | `/health` | Estado de la API, la base de datos y el modelo |

### Eventos SSE (implementados en la fase 4)

```
event: step          data: {"node": "generate_sql"}                 cada nodo que termina
event: rewritten     data: {"question": "¿Cuáles fueron las ventas de 2017 por trimestre?"}
event: retrieved     data: {"tables": [...], "glossary": [...], "examples": [...]}
event: sql           data: {"sql": "SELECT …", "attempt": 1}
event: retry         data: {"error": "column \"precio\" does not exist"}
event: result        data: {"columns": [...], "rows": [...], "row_count": 27, "truncated": false}
event: clarification data: {"question": "¿«Mejor» según qué métrica?", "options": [...]}
event: token         data: {"text": "Las ventas"}                    respuesta en fragmentos
event: answer        data: {"text": "…", "status": "answered"}
event: chart         data: {"kind": "kpi", "value": 5962902.01, …} | {"kind": "vega-lite", "spec": {…}}
event: done          data: {"status": "answered", "attempts": 1, "input_tokens": 6049, "latency_ms": 7175}
event: error         data: {"message": "…"}
```

Se implementa con `graph.stream(..., stream_mode=["updates", "messages"])`. Las actualizaciones
de nodos se traducen a eventos, y del modo `messages` solo se reenvían los tokens del nodo
`analyze` (no los de las salidas estructuradas internas). El nodo `chart` elige el gráfico con reglas deterministas (ver `app/agent/charts.py`).

**Transversal:** autenticación por API key en la demo (JWT como mejora), límite de peticiones por IP o clave (`slowapi`), CORS para el frontend, logs estructurados con un `request_id` y manejo de errores homogéneo.

## 6. Modelo de datos de la aplicación (esquema `app`, implementado en la fase 7)

```
conversations(id uuid PK, title, created_at, updated_at)
messages(id uuid PK, conversation_id FK, role, content, sql, result_preview jsonb,
         chart jsonb, latency_ms, cost_usd, created_at)
feedback(id uuid PK, message_id FK, rating smallint, comment, created_at)
example_candidates(id uuid PK, message_id FK, question, sql,
                   status {pending, approved, rejected}, reviewed_at)
```

Migraciones con **Alembic**. Acceso con SQLAlchemy 2 (async) y `asyncpg`.

## 7. Estructura de carpetas prevista

```
analista-datos-ia/
├── docs/                      # este análisis, la arquitectura y el plan
├── backend/
│   ├── pyproject.toml
│   ├── app/
│   │   ├── main.py            # creación de FastAPI, middlewares
│   │   ├── config.py          # Settings (pydantic-settings)
│   │   ├── api/               # routers: conversations, feedback, admin, health
│   │   ├── agent/
│   │   │   ├── graph.py       # construcción del StateGraph
│   │   │   ├── state.py
│   │   │   ├── nodes/         # guardrail, contextualize, retrieve, ambiguity,
│   │   │   │                  # generate_sql, validate, execute, analyze, chart
│   │   │   └── prompts/
│   │   ├── rag/               # indexación, retriever híbrido, expansión por FK
│   │   ├── sql/               # validador sqlglot, ejecutor de solo lectura
│   │   ├── db/                # modelos SQLAlchemy, sesiones, repositorios
│   │   └── streaming.py       # traducción de eventos de LangGraph a SSE
│   ├── knowledge/             # catalog.yaml, glossary.yaml, examples.yaml (escritos a mano)
│   ├── migrations/            # Alembic
│   ├── scripts/
│   │   └── load_olist.py      # descarga los CSV de Olist y los carga en Postgres
│   ├── evals/
│   │   ├── dataset.yaml       # preguntas + SQL de referencia + dificultad + glosario
│   │   ├── compare.py         # comparación de resultados (execution accuracy)
│   │   └── run_eval.py        # ejecuta la evaluación: precisión, latencia y coste
│   └── tests/                 # unit, integration, security
├── db/
│   ├── init/01-init.sh        # extensiones, esquemas y roles (primer arranque de Docker)
│   └── olist/                 # DDL de las tablas, claves foráneas e índices
├── frontend/                  # React 19 + TypeScript + Vite
│   └── src/
│       ├── api/               # cliente HTTP, parser SSE sobre fetch, tipos de eventos
│       ├── lib/               # estado de los turnos (reductor puro), formato, markdown seguro
│       ├── components/        # TurnView, ChartView (Vega, carga diferida), ResultTable…
│       └── __tests__/         # Vitest + Testing Library
├── docker-compose.yml
├── .env.example
└── .github/workflows/ci.yml
```
