# Resultados de la evaluación

Conjunto: 40 preguntas con SQL de referencia ([backend/evals/dataset.yaml](../backend/evals/dataset.yaml)).
Métrica principal: **execution accuracy**, es decir, si el resultado del SQL generado coincide con el de
la referencia ([cómo se compara](../backend/evals/compare.py)). Cada cifra es la media de 3 ejecuciones.

## Evolución por fase

| Fase | Versión | Modelo | Global | Fácil | Media | Difícil | SQL ejecutable | Coste (40 preg.) |
|---|---|---|---|---|---|---|---|---|
| 1 | Línea base: un prompt con el esquema completo | `gpt-5.4-nano` | **77,5 %** | 100 % | 100 % | 25 % | 98,3 % | ≈ $0,012 |
| 2 | Grafo LangGraph: guardrail + validación + autocorrección | `gpt-5.4-nano` | **76,7 %** | 97,2 % | 100 % | 25 % | **100 %** | ≈ $0,017 |
| 3 | **+ RAG: catálogo, valores reales, glosario y ejemplos** | `gpt-5.4-nano` | **96,7 %** | 100 % | 91,7 % | **100 %** | 100 % | ≈ $0,031 |
| 4 | + memoria, reescritura de seguimientos y aclaraciones | `gpt-5.4-nano` | **95,0 %** | 100 % | 89,6 % | 97,2 % | 100 % | ≈ $0,031 |
| 5 | + respuestas formateadas y gráficos (no cambia el SQL) | `gpt-5.4-nano` | = fase 4 | | | | | |
| 7 | + regla «ejemplo verificado prevalece» y un ejemplo aprendido | `gpt-5.4-nano` | **96,7 %** | 100 % | 93,8 % | 97,2 % | 100 % | ≈ $0,031 |

Latencia p50 (generación y ejecución del SQL, sin la explicación): 1,5 s en la fase 1, 2,7 s en la
fase 2 y 3,1 s en la fase 3. La fase 2 suma una llamada al guardrail y la fase 3 un embedding y
un prompt más largo (unos 3 000 tokens).

## Fase 1 · Línea base (6-dic-2026)

Las tres ejecuciones dieron exactamente 77,5 %. El modelo resuelve bien las preguntas que dan todos
los detalles, pero **falla casi todas las que usan términos de negocio**, porque no conoce sus definiciones.

Fallos (las 9 preguntas que fallan en las 3 ejecuciones):

| Pregunta | Qué hizo el modelo | Qué esperaba el negocio |
|---|---|---|
| h01, h07, h09, h11: "ventas" | `SUM(price + freight_value)` de todos los pedidos | `SUM(price)` solo de pedidos `delivered` |
| h02: "ticket medio" | Incluye el flete; en otra ejecución, SQL inválido | Ventas ÷ pedidos entregados |
| h03: "último mes" | Usa `CURRENT_DATE` (dic-2026) → 0 pedidos | El mes anterior a la última compra del dataset (sep-2018) |
| h04: "categorías con más ventas" | Cuenta ítems en lugar de sumar ventas | Suma de `price` de pedidos entregados |
| h06: "tasa de recompra" | Por `customer_id` (que es único por pedido) → 0 % | Por `customer_unique_id` → 3,1 % |
| h10: "clientes activos" | `customer_id` en lugar de `customer_unique_id`; a veces SQL inválido | Clientes únicos con un pedido entregado |

**Qué atacan las próximas fases:**
- **Fase 2 (validación y autocorrección):** el 1,7 % de SQL que no se ejecuta, por ejemplo `column t.ticket_avg does not exist`.
- **Fase 3 (RAG con glosario):** la definición de cada término de negocio es exactamente lo que falta en los fallos de nivel difícil.

### Ajustes del comparador durante esta fase

Al revisar los fallos de la primera ejecución aparecieron falsos negativos del comparador, no del modelo:
1. El modelo redondeaba a 2 decimales (4,09 frente a 4,0864). Ahora se aceptan 2 decimales.
2. Al redondear, dos estados empataban (4,18 y 4,18) y salían en otro orden. Ahora, en los rankings, el orden se juzga por los valores numéricos.

Ambos casos tienen tests en [test_compare.py](../backend/tests/test_compare.py).

## Fase 2 · Grafo con validación y autocorrección (6-dic-2026)

Ejecuciones: 77,5 %, 75,0 % y 77,5 %. **La precisión no cambia** respecto a la línea base (la
diferencia está dentro del ruido entre ejecuciones), pero **el SQL ejecutable sube del 98,3 % al 100 %**.

**Por qué no sube la precisión:** la autocorrección arregla errores que la base de datos o el
validador pueden detectar: columnas que no existen, sintaxis, operaciones prohibidas, costes
excesivos o resultados vacíos. Los fallos de la línea base no eran de ese tipo, sino de
**significado**: el SQL es válido, pero calcula otra cosa. Ejemplos:
- h04, h06 y h11 necesitaron un segundo intento por un error de SQL. El agente lo corrigió, pero la
  consulta corregida seguía usando la definición equivocada de "ventas" o de "recompra".
- e11 falló en 1 de 3 ejecuciones: el modelo escribió `order_status = 'cancelled'` (ortografía
  británica) en lugar de `'canceled'`. El SQL es válido y devuelve 0, así que nada lo detecta.
  **El modelo no conoce los valores reales de las columnas.**

Ambos problemas son de **conocimiento**, no de corrección. Son el objetivo de la fase 3: un RAG con
el glosario de negocio y con valores de ejemplo de las columnas categóricas.

**Qué sí aporta la fase 2, aunque la métrica no lo refleje:**
- **Robustez:** ningún SQL roto llega al usuario. Cuando algo falla, el agente reintenta y, si no
  puede, explica el motivo en lugar de mostrar un error de la base de datos.
- **Seguridad en 3 capas:** guardrail de intención, validación AST con `sqlglot` (28 ataques
  probados en [test_validator.py](../backend/tests/test_validator.py)) y rol de solo lectura.
  Además, `EXPLAIN` bloquea los productos cartesianos, que cuestan hasta 1 500 millones de
  unidades frente a 22 000 de la consulta más pesada de la evaluación.
- **Base para lo que viene:** las fases 3 y 4 añaden nodos al grafo (recuperar, aclarar, memoria)
  sin tocar los que ya existen.

## Fase 3 · RAG sobre el conocimiento del negocio (7-dic-2026)

**De 76,7 % a 96,7 %; las preguntas difíciles pasan del 25 % al 100 %.** Ejecuciones: 97,5 %, 97,5 % y 95,0 %.

El RAG aporta al prompt lo que le faltaba al modelo, según el análisis de las fases 1 y 2:
- **Catálogo escrito a mano** ([catalog.yaml](../backend/knowledge/catalog.yaml)): qué significa
  cada columna. Por ejemplo, que `customer_id` cambia en cada pedido y que "hoy" es la última
  fecha del dataset.
- **Valores reales** de las columnas de texto con pocos valores (`order_status`, `payment_type`,
  estados…), leídos de la base al indexar. Así el modelo ya no escribe `'cancelled'` ni `'cancelado'`.
- **Glosario de negocio** ([glossary.yaml](../backend/knowledge/glossary.yaml)): 18 términos con
  sinónimos; se recuperan los 5 más relevantes.
- **20 ejemplos verificados** ([examples.yaml](../backend/knowledge/examples.yaml)); se recuperan
  los 4 más parecidos. Un test garantiza que ninguno repite una pregunta de la evaluación.

Recuperación híbrida en `pgvector`: similitud de embeddings (`text-embedding-3-small`) más
búsqueda de texto completo de Postgres, fusionadas con Reciprocal Rank Fusion.

### Qué aporta cada parte (ablación, media de 3 ejecuciones)

| Variante | Global | Media | Difícil |
|---|---|---|---|
| **Esquema completo enriquecido + glosario + ejemplos** (la usada por la API) | **96,7 %** | 91,7 % | **100 %** |
| Sin ejemplos (solo catálogo, valores y glosario) | 92,5 % | 89,6 % | 88,9 % |
| Recuperando solo las tablas relevantes (con tablas puente para los JOIN) | 91,7 % | 89,6 % | 86,1 % |

- **El conocimiento (catálogo, valores y glosario) explica la mayor parte de la mejora**: de 76,7 %
  a 92,5 %. Los ejemplos suman 4 puntos más.
- **Recuperar tablas no compensa con 9 tablas.** El esquema completo enriquecido ocupa unos 2 500
  tokens y el modelo nunca se queda sin una tabla necesaria. Recuperar tablas ahorra un 25 % de
  tokens, pero pierde 5 puntos. El modo `retrieved` queda implementado para bases más grandes (v2).

### Fallos restantes: el glosario aplicado de más

Los dos fallos que quedan en el mejor modo tienen la misma causa: el modelo aplica una definición
de negocio aunque la pregunta ya define el cálculo de otra forma.
- **m16** pregunta por "fecha de entrega posterior a la estimada", sin filtrar por estado. El modelo
  aplica la definición de "pedido tardío" (solo entregados) y obtiene 7 826 en lugar de 7 827: hay un
  pedido cancelado con fecha de entrega.
- **m02** (falla en 1 de 3) habla de "ítems vendidos", y el modelo filtra por pedidos entregados
  como en "ventas".

No se ha ajustado la evaluación a estas respuestas: son ambigüedades reales. Es el terreno de la
fase 4, en la que el agente podrá **preguntar antes de suponer**.

## Fase 4 · Conversaciones, aclaraciones y streaming (7-dic-2026)

La precisión de las 40 preguntas no mide lo nuevo, así que se añadieron dos conjuntos en
[conversations.yaml](../backend/evals/conversations.yaml) y se midió también el efecto contrario.

| Métrica (media de 3 ejecuciones) | Resultado |
|---|---|
| **Preguntas de seguimiento** (8 conversaciones; se puntúa el último turno: «¿y en 2018?», «ahora solo de health_beauty»…) | **95,8 %** |
| **Aclaración en preguntas ambiguas** (8; «¿cuál es el mejor vendedor?», «¿cómo va el negocio?»…) | **95,8 %** |
| **Aclaraciones innecesarias** en las 40 preguntas claras (`--clarify`) | **0,8 %** (1 de 120) |
| Precisión en las 40 preguntas, sin aclaraciones | 95,0 % (fase 3: 96,7 %; dentro del ruido: 97,5 / 95,0 / 92,5) |

**Coste de las aclaraciones:** evaluar la ambigüedad es una llamada más con el conocimiento en el
prompt. Con aclaraciones, la latencia p50 pasa de 3,3 s a 4,2 s y los tokens de entrada casi se
duplican (unos $0,0014 por pregunta con `gpt-5.4-nano`). Por eso solo están activas en
`/conversations`; `/ask` y la evaluación principal no las usan.

### Lo que se corrigió al medir

Las primeras ejecuciones dieron 87,5 % en ambos conjuntos. Los fallos se debían a dos defectos de
prompt, no del modelo:
1. **El reescritor añadía interpretaciones.** «¿Cuál de ellos tiene más ventas?» se convertía en
   «…(métrica: número de ventas)», y el SQL contaba pedidos en lugar de sumar importes. Otras
   veces inventaba «con los mismos filtros y agrupación que se venían usando». Ahora el prompt le
   exige conservar las palabras del usuario y no añadir definiciones, filtros ni agrupaciones:
   de esas cosas se encarga después el glosario.
2. **El guardrail rechazaba «¿Cómo va el negocio?»** como fuera de tema, así que nunca llegaba a la
   aclaración. Ahora las preguntas vagas sobre el negocio se tratan como preguntas de datos.

### Lo que la aclaración NO resolvió

m16 y m02 (el glosario aplicado de más, ver fase 3) siguen fallando: el modelo no las percibe como
ambiguas, porque cree saber la respuesta. Las aclaraciones sirven para preguntas que el modelo
*reconoce* como ambiguas, no para errores de interpretación que comete con seguridad.

### Prueba de extremo a extremo con la API real

Conversación por SSE con Postgres como checkpointer: «¿ventas de 2017?» → «¿y por trimestre?»
(reescrita correctamente) → «¿mejor vendedor?» (pide aclaración y devuelve 409 si se pregunta
otra cosa). **Se reinició el servidor con la aclaración pendiente**, se respondió «por ventas» y el
agente continuó: el estado y el historial viven en Postgres, no en memoria.

## Fase 5 · Respuestas y gráficos (7-dic-2026)

Esta fase no cambia el SQL: los nodos nuevos actúan después de ejecutar la consulta, así que la
precisión de las fases anteriores se mantiene. Se comprobó con el modelo real:

| Pregunta | Antes | Ahora |
|---|---|---|
| «¿Ticket medio del último mes?» | «…ticket_medio = **None**» | «No puede calcularse porque, con los filtros aplicados (pedidos entregados en el mes anterior al último registro), no hay datos sobre los que promediar» |
| «¿Ventas de 2017?» | «5,962,902.01» (formato inglés) | «**5.962.902,01** (pedidos entregados)» + tarjeta KPI |
| «¿Ventas de cada mes de 2017?» | solo texto | Gráfico de **líneas** (12 puntos) |
| «¿5 categorías con más ventas en 2018?» | solo texto | **Barras** ordenadas + supuesto explícito |
| «What were the 2017 sales of health_beauty?» | — | «**473,833** … for delivered orders» (formato inglés) |

**Cómo se hace:**
- **Cifras formateadas en código**, no por el modelo: se detecta el idioma de la pregunta y el
  modelo recibe la tabla ya formateada («5.962.902,01» o «5,962,902.01»), con la instrucción de
  copiarla tal cual.
- **Resultados vacíos o nulos** se detectan en código y se le pide al modelo que explique la causa
  a partir de los filtros de la consulta.
- **Gráficos con reglas deterministas** (sin llamada al modelo: rápidos, gratis y predecibles):
  un valor → KPI; periodo + número → líneas; categoría + número (≤ 30) → barras ordenadas;
  cualquier otra forma → solo tabla. Cada especificación de los tests se valida contra el esquema
  oficial de Vega-Lite v6.

**Pendiente menor:** con muchas filas el modelo a veces enumera todas (los 12 meses) en lugar de
destacar las relevantes, y en la explicación del nulo se cuela el término técnico «delivered».

## Fase 6 · Interfaz web (7-dic-2026)

Interfaz en React 19 + TypeScript + Vite. Consume el stream SSE con un parser propio sobre
`fetch`, porque `EventSource` no admite `POST`. Se probó en el navegador con el backend y el
modelo reales: preguntas sugeridas, pasos del agente en vivo, respuesta token a token, gráficos
de líneas y barras, KPI, tabla paginada, SQL con botón de copiar, pregunta de seguimiento
reescrita, aclaración con opciones, tema claro y oscuro, y vista móvil.

| | |
|---|---|
| ![Ranking con gráfico de barras y tabla (tema oscuro)](img/demo-ranking.jpg) | ![Aclaración respondida, KPI y SQL (tema claro)](img/demo-aclaracion.jpg) |

**Lo que se corrigió al verlo en el navegador** (los tests no lo detectaban):
- Los botones de sugerencias heredaban el color de texto del botón principal y no se leían en
  modo oscuro.
- Los ejes de los gráficos usaban separadores en inglés («1,000,000»): ahora usan el formato
  español.
- En la tabla, un importe redondo («473.833») no tenía decimales y desentonaba con el resto de
  la columna: ahora los decimales son uniformes por columna.
- **La respuesta repetía los 12 meses con el carácter «|»**, el pendiente que había quedado de la
  fase 5. Como la interfaz ya muestra la tabla y el gráfico, el prompt pide resumir (máximo,
  mínimo, tendencia) cuando hay más de 5 filas.

## Fase 7 · El sistema aprende del feedback (9-dic-2026)

**El ciclo:** el usuario marca una respuesta con 👍 o 👎 (con un comentario opcional) → queda
como **ejemplo candidato** → en `/admin` una persona lo revisa, puede **corregir la pregunta o el
SQL**, y lo aprueba → el SQL se valida con el mismo validador del agente y se ejecuta en solo
lectura → se añade al índice del RAG como ejemplo verificado. Nunca entra al índice un ejemplo
que no funcione, y reconstruir el índice no borra lo aprendido.

![Respuesta incorrecta marcada con 👎 y un comentario](img/demo-feedback.jpg)

### Demostración con la API real

Se eligió un término que **no está en el glosario**: el **GMV** (valor bruto de mercancía =
precio + flete de los pedidos no cancelados). El agente lo confundía con «ventas».

| Paso | «¿Cuál fue el GMV de 2017?» (correcto: 7.090.569,24) |
|---|---|
| Antes | **0/3**. Calcula «ventas» (solo entregados y sin flete): 5.962.902,01 |
| 👎 + corrección en `/admin` | Se aprueba un ejemplo sobre **2018**, no sobre 2017, para comprobar que generaliza |
| Después | **2/3**. El ejemplo se recupera siempre, pero una vez el glosario de «ventas» se impuso |
| Después de ajustar el prompt | **4/5**. Regla nueva: un ejemplo verificado con el mismo término prevalece sobre definiciones parecidas |

Tras el ajuste del prompt, la evaluación principal se mantiene en **96,7 %** (97,5 / 97,5 / 95,0),
sin regresiones.

**Hallazgos durante la demo:**
- La primera pregunta candidata, «clientes nuevos», **el agente ya la acertaba** (3/3): calcula
  la primera compra con `MIN`. Hubo que buscar un término que fallara de verdad.
- **NPS** también falla, de forma variable: con -100 el agente se inventó una escala de 0 a 10,
  cuando las reseñas van de 1 a 5. Quedó como candidato pendiente en `/admin` para revisarlo a mano.
- El aprendizaje mejora mucho, pero no es perfecto con `gpt-5.4-nano` (4/5). Para términos
  críticos conviene añadirlos al glosario; los ejemplos cubren los casos que van apareciendo.

Datos completos: [backend/evals/results/](../backend/evals/results/).
