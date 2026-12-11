# 03 · Plan del proyecto

## Estrategia

**Primero una línea base que funcione y se pueda medir; después mejoras que suben la métrica.**
Cada fase termina con algo que funciona y con un número en la evaluación. Así el README podrá contar una historia real:

> "La versión de un solo prompt acertaba el 52 %. Con validación y autocorrección, el 68 %. Con RAG y glosario, el 84 %."

(Las cifras son ilustrativas: se medirán de verdad.)

Estimación total: **unas 6 semanas a tiempo parcial** (unas 10–12 h por semana).

---

## Fase 0 · Cimientos (≈ 3 días)

**Objetivo:** el repositorio y la base de datos listos para trabajar.

- [x] Inicializar git, `uv`, `ruff`, `mypy` y `pytest`
- [ ] `pre-commit` (pendiente: opcional, CI ya cubre lint y tipos)
- [x] `docker-compose.yml` con Postgres 16 + `pgvector`
- [x] `db/init/01-init.sh`: esquemas `olist`, `app`, `rag`, `checkpoints` y roles `analyst_ro` / `app_rw`
- [x] `backend/scripts/load_olist.py`: descarga y carga de los 9 CSV, claves primarias y foráneas, índices
- [x] Esqueleto de FastAPI con `/health` y configuración con `pydantic-settings` (`.env.example`)
- [x] CI en GitHub Actions: lint, tipos y tests

**Hecho cuando:** `docker compose up` levanta la base con los datos y `/health` responde OK, y con el rol `analyst_ro` un `DELETE` falla.

## Fase 1 · Línea base y evaluación (≈ 4 días)

**Objetivo:** algo que responde preguntas y una forma de medirlo.

- [x] Cadena LangChain mínima: esquema completo en el prompt → SQL → ejecución → respuesta
- [x] Endpoint provisional `POST /ask` (sin streaming)
- [x] `evals/dataset.yaml` con **40 preguntas** con SQL de referencia, en tres niveles:
  - Fácil (una tabla): "¿Cuántos pedidos hay?"
  - Media (JOIN y agregación): "Ingresos por estado en 2017"
  - Difícil (varias tablas, ventanas, términos de negocio): "Categorías con mayor tasa de reseñas negativas entre clientes recurrentes"
- [x] `evals/run_eval.py`: compara los **resultados** (no el texto del SQL) del SQL generado y del de referencia → *execution accuracy*, latencia y coste
- [x] Anotar la puntuación de la línea base en `docs/resultados.md` (77,5 %)

**Hecho cuando:** `uv run python -m evals.run_eval` imprime una tabla de métricas por dificultad.

## Fase 2 · Grafo con LangGraph y seguridad SQL (≈ 5 días)

**Objetivo:** reemplazar la cadena por el grafo con validación y autocorrección.

- [x] `AgentState` y `StateGraph` con los nodos `generar_sql → validar → ejecutar → analizar`
- [x] Validador con `sqlglot` (solo `SELECT`, lista blanca, funciones prohibidas, `LIMIT`)
- [x] Ejecutor de solo lectura: transacción `READ ONLY`, `statement_timeout` y `EXPLAIN` previo
- [x] Aristas de reintento con el error en el prompt (máximo 3) y nodo `explicar_fallo`
- [x] Nodo `guardrail` (intención: `data` / `off_topic` / `unsafe`)
- [x] **Tests de seguridad**: 15+ intentos maliciosos que deben fallar siempre
- [x] Tests unitarios de nodos con un modelo simulado (`FakeListChatModel`)
- [x] Volver a ejecutar la evaluación y anotar el resultado (76,7 %: sin cambio en precisión, 100 % de SQL ejecutable; ver `resultados.md`)

**Hecho cuando:** la evaluación mejora respecto a la línea base y los tests de seguridad pasan en CI.

## Fase 3 · RAG sobre esquema, glosario y ejemplos (≈ 5 días)

**Objetivo:** dar al modelo solo el contexto relevante y las definiciones de negocio.

- [x] `knowledge/catalog.yaml`: descripción de cada tabla y columna (a mano: ahí está el valor)
- [x] Valores reales de las columnas categóricas en el contexto (`order_status`, `payment_type`…): en la fase 2, e11 falló por escribir `'cancelled'` en vez de `'canceled'`
- [x] `knowledge/glossary.yaml`: 15–20 términos ("ventas", "ticket medio", "cliente recurrente", "último mes", "pedido tardío"…)
- [x] `knowledge/examples.yaml`: 20 pares pregunta→SQL verificados (**distintos** de los de la evaluación, para no hacer trampa)
- [x] Indexador: introspección de Postgres + YAML → documentos → embeddings → `pgvector`
- [x] Retriever híbrido (vectores + `tsvector`, fusión RRF) con expansión por claves foráneas
- [x] Nodo `recuperar` y prompt de generación que usa el contexto recuperado
- [x] Endpoint `POST /admin/reindex`
- [x] Evaluación: comparar **esquema completo** frente a **RAG** y anotar ambos (96,7 % con esquema completo + glosario + ejemplos; ver `resultados.md`)

**Hecho cuando:** el RAG iguala o supera al esquema completo en la evaluación, sobre todo en las preguntas con términos de negocio.

## Fase 4 · Conversación, aclaraciones y streaming (≈ 5 días)

**Objetivo:** la experiencia de chat real.

- [x] Checkpointer `PostgresSaver` síncrono con pool de conexiones (`thread_id = conversation_id`). El síncrono evita el problema de psycopg asíncrono con el event loop de Windows
- [x] Nodo `contextualizar` para preguntas de seguimiento
- [x] Nodo `ambigüedad` con `interrupt()` y endpoint `/resume`
- [x] Endpoints de conversaciones. El historial se lee del checkpointer; las tablas `app` con Alembic pasan a la fase 7, cuando el feedback las necesite
- [x] Streaming SSE con los eventos definidos en `02-arquitectura.md`
- [x] Tests de integración: conversación de 3 turnos, aclaración y reanudación
- [x] Añadir 8 preguntas de seguimiento y ambiguas a la evaluación (95,8 % y 95,8 %; 0,8 % de aclaraciones innecesarias)

**Hecho cuando:** desde `curl` se puede mantener una conversación, recibir una aclaración, responderla y ver los eventos llegar en vivo.

## Fase 5 · Análisis y gráficos (≈ 3 días)

- [x] Nodo `analizar`: respuesta breve, cifras clave y supuestos explícitos
- [x] Formato de números según el idioma de la pregunta (hoy sale «5,962,902.01» en respuestas en español)
- [x] Explicar resultados nulos o vacíos en lenguaje de negocio. Ejemplo real: "ticket medio del último mes" devuelve NULL porque en sep-2018 no hay pedidos entregados (15 cancelados, 1 enviado), y hoy la respuesta dice solo "None"
- [x] Nodo `graficar`: reglas deterministas (tipo de columnas → tipo de gráfico), sin llamar al modelo; el título es la pregunta
- [x] Validación de la especificación Vega-Lite contra su esquema JSON (en los tests, con el esquema v6 que incluye `altair`)
- [x] Tests con resultados de distintos tipos (serie temporal, ranking, valor único, tabla ancha)

## Fase 6 · Frontend (≈ 6 días)

- [x] React + Vite + TypeScript
- [x] Chat con pasos del agente en vivo ("Buscando tablas… Generando SQL… Ejecutando…")
- [x] Tarjeta de resultado: respuesta, gráfico (`react-vega`), tabla con paginación y SQL plegable con botón de copiar
- [x] Aclaraciones como botones de opción
- [x] Botones 👍/👎 (hechos en la fase 7, junto con su endpoint de feedback)
- [x] Panel lateral con el catálogo de tablas y **preguntas de ejemplo** para que el visitante empiece rápido
- [x] Pantalla de administración: ejemplos pendientes con aprobar/rechazar (hecha en la fase 7)

## Fase 7 · Feedback que mejora el sistema (≈ 2 días)

- [x] Tablas `app` (mensajes, feedback, candidatos) con migraciones de Alembic (movido desde la fase 4)
- [x] 👍 crea un `example_candidate`; 👎 guarda el comentario y el candidato se corrige en `/admin` antes de aprobarlo
- [x] Al aprobar un candidato se valida, se ejecuta y se indexa en `examples` (y sobrevive a los reindexados)
- [x] Demostración: «GMV de 2017» pasa de 0/3 a 4/5 tras aprobar un ejemplo de 2018 (ver `resultados.md`)

## Fase 8 · Producción y portafolio (≈ 5 días)

- [ ] Autenticación por API key, límite de peticiones y caché de respuestas idénticas
- [ ] Trazas con LangSmith (opcional) y métricas de latencia y coste por pregunta
- [ ] Dockerfiles de producción (multi-stage) y despliegue en Railway o Render
- [ ] Evaluación completa en CI (subconjunto rápido en cada PR, completa en `main`)
- [ ] README final: GIF de la demo, diagrama del grafo, tabla de resultados por fase, decisiones técnicas, cómo ejecutarlo en local
- [ ] Post o hilo explicando el proyecto (opcional, pero suma mucho)

---

## Hitos

| Hito | Al terminar la fase | Qué se puede enseñar |
|---|---|---|
| **M1 · Funciona** | 2 | Un agente seguro que responde y se autocorrige, con métricas |
| **M2 · Es inteligente** | 4 | RAG, glosario, conversación y aclaraciones, con mejora medida |
| **M3 · Se ve bien** | 6 | Demo web completa en local |
| **M4 · Publicado** | 8 | URL pública, README de portafolio y CI en verde |

Si el tiempo se acaba, **M2 ya es un proyecto de portafolio sólido** (se puede mostrar con la documentación de OpenAPI y un frontend en Streamlit).

## Plan de evaluación

| Métrica | Cómo se mide | Objetivo |
|---|---|---|
| Execution accuracy | Mismo conjunto de filas que el SQL de referencia (sin importar el orden, salvo que la pregunta lo pida) | ≥ 80 % |
| SQL válido al primer intento | % que pasa la validación y la ejecución sin reintentos | Subir fase a fase |
| Tasa de rescate | % de fallos iniciales que el ciclo de corrección arregla | Informativa |
| Aclaraciones correctas | En preguntas ambiguas marcadas, ¿pidió aclaración? | ≥ 75 % |
| Rechazos de seguridad | Intentos maliciosos bloqueados | **100 %** (obligatorio) |
| Latencia p50 / p95 | Tiempo total por pregunta | p50 < 10 s |
| Coste por pregunta | Tokens × precio | Medido y publicado |

## Decisiones pendientes

| Tema | Recomendación | Alternativa |
|---|---|---|
| Frontend | React + Vite | Streamlit (más rápido, menos vistoso) |
| Embeddings | ✅ Decidido: OpenAI `text-embedding-3-small` (configurable con `EMBEDDING_MODEL`); evita instalar PyTorch y el coste de indexar es despreciable | Modelo local multilingüe |
| Despliegue | Railway | Render / Fly.io |
| Modelo | `openai:gpt-5.4-nano` para todos los nodos (configurable con `LLM_MODEL`) | Un modelo mayor solo en `generar_sql` si la evaluación muestra que el nano se queda corto |
