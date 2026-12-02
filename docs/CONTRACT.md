# CONTRACT.md

Contrato entre la implementación (agente) y la evaluación. Define la interfaz, la entrada y el trace. La realización en código está en `eval/contract.py`; lo que este documento llama invariante lo verifica `eval/metrics/conformance.py`.

**Estado: revisión 2, aceptada.** Reemplaza a la revisión 1. El agente (`src/agent/`) la implementa y las corridas finales la verifican (`eval/results/final-offline/`, `eval/results/final-groq/`). Los cambios están listados al final.

Los nombres de campos y los valores de los vocabularios están en inglés, como todo el código (`AGENTS.md`, regla 9). La sección Vocabularios cerrados dice qué significa cada uno.

## Interfaz

El agente implementa `Assistant` (`eval/contract.py`):

```text
assistant.new_state(user_id: str | None) -> state
assistant.run_turn(state, message: str) -> (state, Turn)
```

- `new_state` devuelve el estado de una conversación nueva. `user_id` es `None` para un usuario sin historial. El estado es opaco: lo maneja el agente.
- `run_turn` procesa un mensaje del usuario y devuelve el estado actualizado y el `Turn` de ese turno.

La UI y la evaluación usan estos mismos dos métodos, así que lo que se evalúa es lo que ve la cátedra. Reproducir un caso completo es tarea del harness (`eval/harness.py`), no del agente.

**Anti-fuga estructural.** El agente recibe solo el `user_id` y los mensajes, uno por turno. Nunca recibe el caso, así que no puede leer el ground truth.

## Caso (`eval/fixtures/cases.json`)

| Campo | Quién lo lee | Qué contiene |
| --- | --- | --- |
| `input.user_id` | el agente (vía harness) | id del perfil en `data/profiles.json`, o `null` si es usuario nuevo |
| `input.messages` | el agente (vía harness) | los mensajes del usuario, en orden |
| `id`, `title`, `type` | solo el evaluador | metadatos; `type` nombra la conducta esperada, por eso el agente no lo ve |
| `context` | solo el evaluador | contexto de referencia al final de la conversación (mismos campos que `RequestContext`) |
| `expected` | solo el evaluador | resultado correcto, escrito a mano (ADR-0003) |

Todo lo que afirma `context` tiene que estar dicho en `messages`: un caso que dependa de un dato que el usuario nunca dio es irresoluble.

### `expected`

| Campo | Aplica si la decisión final es | Qué contiene |
| --- | --- | --- |
| `decisions` | siempre | la decisión esperada de cada turno, una por mensaje |
| `reference_answer` | siempre | la respuesta correcta en texto (referencia para RAGAS y DeepEval) |
| `expected_tools` | opcional | llamadas que deben ocurrir en el turno final; `[]` significa ninguna |
| `products`, `total` | `recommend` | la combinación preferida |
| `acceptable` | `recommend` | todas las combinaciones viables (listas de ids) |
| `citations` | `recommend` | fuentes que la respuesta debe citar |
| `acceptable_constraints`, `preferred_constraint` | `ask_change` | restricciones que es correcto nombrar, y la preferida |
| `missing` | `clarify` | slots que debe pedir |
| `relevant_contexts` | `recommend`, `ask_change` | ids mínimos que el retriever debe traer |
| `relevance` | `recommend`, `ask_change` | grado de estilo 0–3 de cada saco del catálogo |
| `note` | opcional | por qué el esperado es ese |

## Trace por turno (`Turn`)

| Campo | Tipo | Qué contiene |
| --- | --- | --- |
| `turn_id` | int | número de turno, desde 1 |
| `user_input` | str | el mensaje del usuario, tal cual llegó |
| `response` | str | respuesta del asistente |
| `decision` | str | qué hizo el asistente (ver Decisión) |
| `context` | RequestContext | lo que el asistente entendió hasta este turno, acumulado |
| `missing` | list[str] | slots que pide, si la decisión es `clarify` |
| `retrieved_contexts` | list[Context] | lo que recuperó el RAG (fichas y guías), de mayor a menor `score` |
| `citations` | list[str] | ids de las fuentes que cita la respuesta |
| `tool_calls` | list[ToolCall] | herramientas llamadas, con argumentos y resultado |
| `recommendation` | Recommendation \| null | la recomendación verificable (ver Decisión) |
| `rankings` | Rankings \| null | los ordenamientos semántico, de contexto e híbrido |
| `stages` | list[Stage] | etapas cronometradas del turno |
| `total_duration_ms` | float | duración del turno según el agente |
| `retrieval_query` | str | *(opcional)* la consulta que se envió al retriever |
| `candidates` | list[Candidate] | *(opcional)* puntajes y viabilidad por candidato |
| `usage` | dict | *(opcional)* `input_tokens`, `output_tokens`, `cost_usd`; `llm_errors` cuenta las llamadas al LLM que fallaron en el turno. El benchmark suma cada clave numérica y cuenta los turnos con `llm_errors` mayor que cero: en esos respondieron las reglas |
| `measured_duration_ms` | float | **lo escribe el harness**: duración real del turno |

`CaseTrace` agrupa los turnos de un caso (`case_id`, `turns`) y lleva `meta`, un dict opcional con los metadatos de la corrida (modelo, temperatura, versión y hash de prompts). El harness lo copia de `describe()`, si el asistente lo tiene. El benchmark depende de una sola clave: `admin_overrides`, la lista de secciones del panel de administración cuyo valor difiere del código. Si `describe()` la informa no vacía, `run_benchmark.py` no corre (exit code 2, sin escribir nada) salvo con `--allow-admin-overrides`, y en ese caso el reporte marca la corrida.

### `RequestContext`

| Campo | Tipo | Valores |
| --- | --- | --- |
| `event` | str \| null | `night_wedding`, u `other` para un evento que el catálogo no modela |
| `season` | str \| null | `summer`, `winter`. Un mes se traduce a su estación del hemisferio sur |
| `sizes` | dict | prenda → talle, p. ej. `{"jacket": 50, "shirt": "M"}` |
| `budget` | int \| null | máximo para el total de la compra |
| `color` | str \| null | color pedido para la prenda buscada, tal como figura en `color_name` del catálogo (en español: `verde`) |
| `own_garments` | list[str] | tipos de prenda que el usuario ya tiene |

### `Context`

| Campo | Tipo | Qué contiene |
| --- | --- | --- |
| `id` | str | id de la fuente (p. ej. `GUIA-07`, `SAC-0388`) |
| `kind` | str | `sheet` (ficha de producto) \| `guide` (guía de estilo) |
| `text` | str | texto recuperado |
| `score` | float \| null | similitud con `retrieval_query`, si la expone el retriever |

### `ToolCall`

| Campo | Tipo | Qué contiene |
| --- | --- | --- |
| `name` | str | nombre de la herramienta |
| `arguments` | dict | argumentos de la llamada |
| `result` | dict | lo que devolvió |

La herramienta de stock tiene una única firma:

```text
check_stock(sku: str, size: str | int) -> {"stock": int, "price": int}
```

### `Recommendation` y `Product`

| Campo | Tipo | Qué contiene |
| --- | --- | --- |
| `products` | list[Product] | productos del catálogo recomendados |
| `own_garments` | list[str] | tipos de prenda propia incluidos en el conjunto |
| `total` | int | suma de los precios de `products` |
| `viable` | bool | si el conjunto se puede comprar |
| `blocked_by` | str \| null | la restricción que bloquea, si no es viable |

`Product`: `id` (str), `size` (str \| int), `stock` (int, unidades en ese talle) y `price` (int).

### `Rankings` y `Candidate`

`Rankings` tiene tres listas de ids (`semantic`, `context`, `hybrid`) que ordenan **el mismo conjunto**: los candidatos de la prenda buscada. Los complementos, como la camisa, se informan en `candidates`.

`Candidate` (opcional) explica cada posición: `id`, `viable`, `violations` (restricciones que incumple) y `semantic_score`, `context_score`, `profile_score`, `hybrid_score`.

### `Stage`

| Campo | Tipo | Qué contiene |
| --- | --- | --- |
| `name` | str | una de las etapas canónicas |
| `duration_ms` | float | cuánto tardó |
| `start_ms` | float | offset respecto del inicio del turno |

## Vocabularios cerrados

| Constante | Valores (significado) | Dónde se usa |
| --- | --- | --- |
| `DECISIONS` | `recommend` (recomendar), `ask_change` (preguntar qué cambio acepta), `clarify` (aclarar un dato que falta), `no_evidence` (sin evidencia) | `Turn.decision` |
| `CONSTRAINTS` | `size` (talle), `budget` (presupuesto), `color`, `occasion` (ocasión), `season` (temporada) | `Recommendation.blocked_by`, `Candidate.violations` |
| `SLOTS` | `event`, `season`, `sizes`, `budget`, `color`, `own_garments`: los campos de `RequestContext` | `Turn.missing` |
| `GARMENTS` | `jacket` (saco), `shirt` (camisa), `trousers` (pantalón), `shoes` (zapatos) | `own_garments`, claves de `sizes`, `type` del catálogo |
| `EVENTS` | `night_wedding` (casamiento de noche), `other` | `RequestContext.event` |
| `SEASONS` | `summer` (verano), `winter` (invierno) | `RequestContext.season`, `season` del catálogo |
| `SOURCE_KINDS` | `sheet` (ficha), `guide` (guía) | `Context.kind` |
| `CANONICAL_STAGES` | `understand_request`, `retrieval`, `profile`, `stock`, `ranking`, `generate_response`, en ese orden | `Stage.name` |

`size` como restricción significa "sin stock en el talle pedido".

## Decisión

La decisión fija la forma del turno.

| `decision` | Cuándo | `recommendation` | Además |
| --- | --- | --- | --- |
| `recommend` | hay una combinación viable | con `products`, `viable=true`, `blocked_by=null` | corre las seis etapas |
| `ask_change` | ninguna combinación cumple todas las restricciones | sin `products`, `viable=false`, `blocked_by` = la restricción que bloquea | corre `stock`; la respuesta pregunta qué cambio acepta |
| `clarify` | falta un dato necesario para buscar | `null` | `missing` nombra los slots que pide |
| `no_evidence` | lo recuperado no cubre el pedido | `null` | la respuesta lo dice y no inventa |

Si aplica más de una, gana la primera de esta lista: `no_evidence`, `clarify`, `ask_change`, `recommend` (ADR-0005).

## Invariantes

Valen para cualquier trace, sin ground truth:

1. Un `Turn` por mensaje, con `turn_id` correlativo y `user_input` igual al mensaje.
2. `decision` pertenece a `DECISIONS` y `response` no está vacía.
3. Las etapas usan nombres canónicos, sin repetir y en orden. Todo turno tiene `understand_request` y `generate_response`.
4. `recommendation` y `missing` tienen la forma que fija la decisión.
5. Todo turno expone `context`.
6. Cada producto recomendado existe en `data/catalog.json` con ese precio, y ese stock mayor que cero en ese talle. `total` es la suma de los precios.
7. Cada producto recomendado tiene una llamada `check_stock(sku, size)` en el mismo turno, cuyo resultado coincide con el producto y con la base.
8. Cada fuente recuperada existe en el corpus con el `kind` correcto, las que traen `score` van de mayor a menor, y toda cita está entre las recuperadas.
9. Los tres rankings ordenan el mismo conjunto, sin repetidos.
10. Las etapas no suman más que `total_duration_ms`, que no supera `measured_duration_ms`.

## Mapeo a los frameworks

Lo arma `eval/metrics/backends.py` sobre el turno final.

| Destino | Campo | Sale de |
| --- | --- | --- |
| RAGAS | `user_input` | todos los mensajes del usuario del caso |
| RAGAS | `retrieved_contexts` | fichas y guías recuperadas **más** los resultados de `check_stock` |
| RAGAS | `response` | `Turn.response` |
| RAGAS | `reference` | `expected.reference_answer` |
| DeepEval | `input`, `actual_output`, `retrieval_context`, `expected_output` | lo mismo, con sus nombres |
| DeepEval | `tools_called`, `expected_tools` | `Turn.tool_calls`, `expected.expected_tools` |
| Juez propio | conversación, evidencia, decisión, respuesta | `eval/judge/judge.py` |

El stock y el precio salen de la herramienta, no de las fichas. Por eso sus resultados cuentan como evidencia: sin ellos, una respuesta correcta se puntuaría como alucinación.

## Cambios respecto de la revisión 1

- Todos los identificadores pasan a inglés: campos del trace, claves de `cases.json` y de `data/`, y valores de los vocabularios.
- `run_case(caso)` deja de ser parte del agente. Lo reemplazan `new_state(user_id)` y el harness.
- La entrada pasa de lista de mensajes a `{user_id, messages}`.
- `Turn` suma `context`, `missing` y `citations` (obligatorios), y `retrieval_query`, `candidates`, `usage` y `measured_duration_ms`.
- `decision` y `blocked_by` (antes `motivo`) tienen definición y vocabulario cerrado; antes eran texto libre.
- `check_stock` (antes `consultar_stock`) tiene una firma única.
- `own_garments` usa tipos de prenda (`trousers`), no claves internas (`pant`).
- Un turno por mensaje es obligatorio; antes el trace podía traer solo el último.
- `CaseTrace.from_dict` reconstruye `Product`: el trace sobrevive a guardarse y recargarse.
- `Context.score` es la similitud con `retrieval_query` y `retrieved_contexts` va de mayor a menor `score` (invariante 8). Antes cada fuente traía el score de la consulta que la encontró, y el orden mezclaba números que no se podían comparar.
