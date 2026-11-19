# CONTRACT.md

Contrato entre la implementación (agente) y la evaluación. Definición canónica de los campos del trace. La realización en código está en `eval/contract.py`.

## Interfaz

El agente expone dos funciones (ver `eval/contract.py`, clase `Assistant`):

```
assistant.run_case(caso: dict) -> CaseTrace                     # evaluación (batch)
assistant.run_turn(estado: dict, mensaje: str) -> (estado, Turn)  # UI (turno a turno)
```

- `run_case` repite un caso completo; es lo que consume la evaluación.
- `run_turn` es un turno conversacional para la UI; `estado` es opaco y lo maneja el agente.
- `CaseTrace` es JSON-serializable y contiene una lista de turnos.

La evaluación NO interactúa con la UI. Streamlit/API/script son solo el acceso para la cátedra y se construyen encima de esta interfaz.

## Entrada (`caso`)

Un caso (`eval/fixtures/casos.json`) tiene:

| Campo | Quién lo lee | Qué contiene |
|---|---|---|
| `id`, `titulo`, `tipo` | ambos | metadatos del caso |
| `entrada` | el agente | mensajes del usuario (lo único que el agente consume) |
| `contexto` | solo el evaluador | escenario de referencia (evento, talle, presupuesto…) |
| `esperado` | solo el evaluador | resultado correcto para validar |

**Regla anti-fuga:** el agente debe leer SOLO `entrada` y extraer el contexto
(evento, talle, presupuesto, color) de los mensajes. Si lee `contexto` o
`esperado`, se filtra ground truth y la evaluación queda invalidada.

## Trace por turno (`Turn`)

| Campo | Tipo | Qué contiene |
|---|---|---|
| `turn_id` | int | número de turno |
| `user_input` | str | mensaje del usuario en ese turno |
| `retrieved_contexts` | list[Context] | lo que recuperó el RAG (fichas y guías) |
| `tool_calls` | list[ToolCall] | herramientas llamadas, con argumentos y resultado |
| `response` | str | respuesta final del asistente |
| `recommendation` | Recommendation \| null | la recomendación verificable (si la hay) |
| `rankings` | Rankings \| null | los ordenamientos semántico / contexto / híbrido |
| `decision` | str | `recomendar` \| `preguntar` \| `aclarar` \| `sin_evidencia` |
| `etapas` | list[Etapa] | etapas cronometradas del turno (spans) |
| `duracion_total_ms` | float | duración total del turno en milisegundos |

### `Context`

| Campo | Tipo | Qué contiene |
|---|---|---|
| `id` | str | id de la fuente (p. ej. `GUIA-07`, `SAC-0388`) |
| `tipo` | str | `ficha` \| `guia` |
| `texto` | str | texto recuperado |
| `score` | float \| null | similitud (si la expone el retriever) |

### `ToolCall`

| Campo | Tipo | Qué contiene |
|---|---|---|
| `nombre` | str | p. ej. `consultar_stock` |
| `argumentos` | dict | p. ej. `{"sku": "SAC-0388", "talle": 50}` |
| `resultado` | dict | lo que devolvió (p. ej. `{"stock": 3, "precio": 198500}`) |

### `Recommendation`

| Campo | Tipo | Qué contiene |
|---|---|---|
| `productos` | list[Producto] | productos del catálogo recomendados |
| `propias` | list[str] | prendas propias del usuario incluidas |
| `total` | int | precio total (solo productos de catálogo) |
| `viable` | bool | si el conjunto es comprable |
| `motivo` | str \| null | la restricción que bloquea, si no es viable |

### `Producto`

| Campo | Tipo | Qué contiene |
|---|---|---|
| `id` | str | identificador del producto |
| `talle` | str \| int | talle ofrecido |
| `stock` | int | unidades disponibles en ese talle |
| `precio` | int | precio del producto |

### `Rankings`

| Campo | Tipo | Qué contiene |
|---|---|---|
| `semantica` | list[str] | ids ordenados por búsqueda semántica |
| `contexto` | list[str] | ids ordenados por contexto (restricciones + guías) |
| `hibrido` | list[str] | ids ordenados por el ranking final |

### `Etapa`

| Campo | Tipo | Qué contiene |
|---|---|---|
| `nombre` | str | etapa del pipeline (p. ej. `retrieval`, `generar_respuesta`) |
| `duracion_ms` | float | cuánto tardó la etapa |
| `inicio_ms` | float | offset respecto del inicio del turno |

La duración de cada etapa alimenta las métricas de latencia (`eval/metrics/latency.py`).
Herramientas de observabilidad (Phoenix / LangSmith) capturan estos mismos spans de
forma nativa cuando se adopten; el campo existe para poder medirlo antes, sin ellas.

Los nombres de etapa son canónicos (ver `ETAPAS_CANONICAS` en `eval/contract.py`):
`entender_pedido`, `retrieval`, `perfil`, `stock`, `ranking`, `generar_respuesta`.
El agente debe usar esos nombres exactos para que la agregación de latencia agrupe
las etapas de forma comparable entre casos.

## Mapeo a los frameworks

- RAGAS: `user_input`, `retrieved_contexts` (→ `retrieved_contexts`), `response`, `reference` (→ `caso.esperado`).
- DeepEval: `input` (→ `user_input`), `actual_output` (→ `response`), `retrieval_context`, `tools_called` (→ `tool_calls`), `expected_output`.
- Deterministas propias: `recommendation` (checks de id/talle/stock/precio) y `rankings` (NDCG, τ, % viable, fairness).
