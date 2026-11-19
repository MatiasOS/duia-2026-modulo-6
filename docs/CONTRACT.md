# CONTRACT.md

Contrato entre la implementación (agente) y la evaluación. Define la interfaz, la entrada y el trace. La realización en código está en `eval/contract.py`; lo que este documento llama invariante lo verifica `eval/metrics/conformance.py`.

**Estado: revisión 2, propuesta.** Reemplaza a la revisión 1 y necesita el acuerdo de implementación antes de darse por cerrada. Los cambios están listados al final.

## Interfaz

El agente implementa `Assistant` (`eval/contract.py`):

```text
assistant.nuevo_estado(usuario_id: str | None) -> estado
assistant.run_turn(estado, mensaje: str) -> (estado, Turn)
```

- `nuevo_estado` devuelve el estado de una conversación nueva. `usuario_id` es `None` para un usuario sin historial. El estado es opaco: lo maneja el agente.
- `run_turn` procesa un mensaje del usuario y devuelve el estado actualizado y el `Turn` de ese turno.

La UI y la evaluación usan estos mismos dos métodos, así que lo que se evalúa es lo que ve la cátedra. Reproducir un caso completo es tarea del harness (`eval/harness.py`), no del agente.

**Anti-fuga estructural.** El agente recibe solo el `usuario_id` y los mensajes, uno por turno. Nunca recibe el caso, así que no puede leer el ground truth.

## Caso (`eval/fixtures/casos.json`)

| Campo | Quién lo lee | Qué contiene |
| --- | --- | --- |
| `entrada.usuario_id` | el agente (vía harness) | id del perfil en `data/perfil.json`, o `null` si es usuario nuevo |
| `entrada.mensajes` | el agente (vía harness) | los mensajes del usuario, en orden |
| `id`, `titulo`, `tipo` | solo el evaluador | metadatos; `tipo` nombra la conducta esperada, por eso el agente no lo ve |
| `contexto` | solo el evaluador | contexto de referencia al final de la conversación (mismos campos que `ContextoPedido`) |
| `esperado` | solo el evaluador | resultado correcto, escrito a mano (ADR-0003) |

Todo lo que afirma `contexto` tiene que estar dicho en `mensajes`: un caso que dependa de un dato que el usuario nunca dio es irresoluble.

### `esperado`

| Campo | Aplica si la decisión final es | Qué contiene |
| --- | --- | --- |
| `decisiones` | siempre | la decisión esperada de cada turno, una por mensaje |
| `respuesta_referencia` | siempre | la respuesta correcta en texto (referencia para RAGAS y DeepEval) |
| `tools_esperadas` | opcional | llamadas que deben ocurrir en el turno final; `[]` significa ninguna |
| `productos`, `total` | `recomendar` | la combinación preferida |
| `aceptables` | `recomendar` | todas las combinaciones viables (listas de ids) |
| `citas` | `recomendar` | fuentes que la respuesta debe citar |
| `restricciones_aceptables`, `restriccion_preferida` | `preguntar` | restricciones que es correcto nombrar, y la preferida |
| `faltantes` | `aclarar` | slots que debe pedir |
| `contextos_relevantes` | `recomendar`, `preguntar` | ids mínimos que el retriever debe traer |
| `relevancia` | `recomendar`, `preguntar` | grado de estilo 0–3 de cada saco del catálogo |
| `nota` | opcional | por qué el esperado es ese |

## Trace por turno (`Turn`)

| Campo | Tipo | Qué contiene |
| --- | --- | --- |
| `turn_id` | int | número de turno, desde 1 |
| `user_input` | str | el mensaje del usuario, tal cual llegó |
| `response` | str | respuesta del asistente |
| `decision` | str | qué hizo el asistente (ver Decisión) |
| `contexto` | ContextoPedido | lo que el asistente entendió hasta este turno, acumulado |
| `faltantes` | list[str] | slots que pide, si la decisión es `aclarar` |
| `retrieved_contexts` | list[Context] | lo que recuperó el RAG (fichas y guías) |
| `citas` | list[str] | ids de las fuentes que cita la respuesta |
| `tool_calls` | list[ToolCall] | herramientas llamadas, con argumentos y resultado |
| `recommendation` | Recommendation \| null | la recomendación verificable (ver Decisión) |
| `rankings` | Rankings \| null | los ordenamientos semántico, de contexto e híbrido |
| `etapas` | list[Etapa] | etapas cronometradas del turno |
| `duracion_total_ms` | float | duración del turno según el agente |
| `consulta_retrieval` | str | *(opcional)* la consulta que se envió al retriever |
| `candidatos` | list[Candidato] | *(opcional)* puntajes y viabilidad por candidato |
| `uso` | dict | *(opcional)* `tokens_entrada`, `tokens_salida`, `costo_usd` |
| `duracion_medida_ms` | float | **lo escribe el harness**: duración real del turno |

`CaseTrace` agrupa los turnos de un caso (`caso_id`, `turnos`) y lleva `meta`, un dict opcional con los metadatos de la corrida (modelo, temperatura, versión de prompts).

### `ContextoPedido`

| Campo | Tipo | Valores |
| --- | --- | --- |
| `evento` | str \| null | `casamiento_noche`, u `otro` para un evento que el catálogo no modela |
| `estacion` | str \| null | `verano`, `invierno`. Un mes se traduce a su estación del hemisferio sur |
| `talle` | dict | prenda → talle, p. ej. `{"saco": 50, "camisa": "M"}` |
| `presupuesto` | int \| null | máximo para el total de la compra |
| `color` | str \| null | color pedido para la prenda buscada (`color_nombre` del catálogo) |
| `prendas_propias` | list[str] | tipos de prenda que el usuario ya tiene |

### `Context`

| Campo | Tipo | Qué contiene |
| --- | --- | --- |
| `id` | str | id de la fuente (p. ej. `GUIA-07`, `SAC-0388`) |
| `tipo` | str | `ficha` \| `guia` |
| `texto` | str | texto recuperado |
| `score` | float \| null | similitud, si la expone el retriever |

### `ToolCall`

| Campo | Tipo | Qué contiene |
| --- | --- | --- |
| `nombre` | str | nombre de la herramienta |
| `argumentos` | dict | argumentos de la llamada |
| `resultado` | dict | lo que devolvió |

La herramienta de stock tiene una única firma:

```text
consultar_stock(sku: str, talle: str | int) -> {"stock": int, "precio": int}
```

### `Recommendation` y `Producto`

| Campo | Tipo | Qué contiene |
| --- | --- | --- |
| `productos` | list[Producto] | productos del catálogo recomendados |
| `propias` | list[str] | tipos de prenda propia incluidos en el conjunto |
| `total` | int | suma de los precios de `productos` |
| `viable` | bool | si el conjunto se puede comprar |
| `motivo` | str \| null | la restricción que bloquea, si no es viable |

`Producto`: `id` (str), `talle` (str \| int), `stock` (int, unidades en ese talle) y `precio` (int).

### `Rankings` y `Candidato`

`Rankings` tiene tres listas de ids (`semantica`, `contexto`, `hibrido`) que ordenan **el mismo conjunto**: los candidatos de la prenda buscada. Los complementos, como la camisa, se informan en `candidatos`.

`Candidato` (opcional) explica cada posición: `id`, `viable`, `motivos` (restricciones que incumple) y `score_semantico`, `score_contexto`, `score_perfil`, `score_hibrido`.

### `Etapa`

| Campo | Tipo | Qué contiene |
| --- | --- | --- |
| `nombre` | str | una de las etapas canónicas |
| `duracion_ms` | float | cuánto tardó |
| `inicio_ms` | float | offset respecto del inicio del turno |

Etapas canónicas, en orden (`ETAPAS_CANONICAS`): `entender_pedido`, `retrieval`, `perfil`, `stock`, `ranking`, `generar_respuesta`.

## Vocabularios cerrados

| Constante | Valores | Dónde se usa |
| --- | --- | --- |
| `DECISIONES` | `recomendar`, `preguntar`, `aclarar`, `sin_evidencia` | `Turn.decision` |
| `RESTRICCIONES` | `talle`, `presupuesto`, `color`, `ocasion`, `temporada` | `Recommendation.motivo`, `Candidato.motivos` |
| `SLOTS` | `evento`, `estacion`, `talle`, `presupuesto`, `color`, `prendas_propias` | `Turn.faltantes` |
| `PRENDAS` | `saco`, `camisa`, `pantalon`, `zapatos` | `propias`, `prendas_propias`, claves de `talle` |

`talle` como restricción significa "sin stock en el talle pedido".

## Decisión

La decisión fija la forma del turno.

| `decision` | Cuándo | `recommendation` | Además |
| --- | --- | --- | --- |
| `recomendar` | hay una combinación viable | con `productos`, `viable=true`, `motivo=null` | corre las seis etapas |
| `preguntar` | ninguna combinación cumple todas las restricciones | sin `productos`, `viable=false`, `motivo` = la restricción que bloquea | corre `stock`; la respuesta pregunta qué cambio acepta |
| `aclarar` | falta un dato necesario para buscar | `null` | `faltantes` nombra los slots que pide |
| `sin_evidencia` | lo recuperado no cubre el pedido | `null` | la respuesta lo dice y no inventa |

Si aplica más de una, gana la primera de esta lista: `sin_evidencia`, `aclarar`, `preguntar`, `recomendar` (ADR-0005).

## Invariantes

Valen para cualquier trace, sin ground truth:

1. Un `Turn` por mensaje, con `turn_id` correlativo y `user_input` igual al mensaje.
2. `decision` pertenece a `DECISIONES` y `response` no está vacía.
3. Las etapas usan nombres canónicos, sin repetir y en orden. Todo turno tiene `entender_pedido` y `generar_respuesta`.
4. `recommendation` y `faltantes` tienen la forma que fija la decisión.
5. Todo turno expone `contexto`.
6. Cada producto recomendado existe en `data/catalogo.json` con ese precio, y ese stock mayor que cero en ese talle. `total` es la suma de los precios.
7. Cada producto recomendado tiene una llamada `consultar_stock(sku, talle)` en el mismo turno, cuyo resultado coincide con el producto y con la base.
8. Cada fuente recuperada existe en el corpus con el `tipo` correcto, y toda cita está entre las recuperadas.
9. Los tres rankings ordenan el mismo conjunto, sin repetidos.
10. Las etapas no suman más que `duracion_total_ms`, que no supera `duracion_medida_ms`.

## Mapeo a los frameworks

Lo arma `eval/metrics/backends.py` sobre el turno final.

| Destino | Campo | Sale de |
| --- | --- | --- |
| RAGAS | `user_input` | todos los mensajes del usuario del caso |
| RAGAS | `retrieved_contexts` | fichas y guías recuperadas **más** los resultados de `consultar_stock` |
| RAGAS | `response` | `Turn.response` |
| RAGAS | `reference` | `esperado.respuesta_referencia` |
| DeepEval | `input`, `actual_output`, `retrieval_context`, `expected_output` | lo mismo, con sus nombres |
| DeepEval | `tools_called`, `expected_tools` | `Turn.tool_calls`, `esperado.tools_esperadas` |
| Juez propio | conversación, evidencia, decisión, respuesta | `eval/judge/juez.py` |

El stock y el precio salen de la herramienta, no de las fichas. Por eso sus resultados cuentan como evidencia: sin ellos, una respuesta correcta se puntuaría como alucinación.

## Cambios respecto de la revisión 1

- `run_case(caso)` deja de ser parte del agente. Lo reemplazan `nuevo_estado(usuario_id)` y el harness.
- `entrada` pasa de lista de mensajes a `{usuario_id, mensajes}`.
- `Turn` suma `contexto`, `faltantes` y `citas` (obligatorios), y `consulta_retrieval`, `candidatos`, `uso` y `duracion_medida_ms`.
- `decision` y `motivo` tienen definición y vocabulario cerrado; antes eran texto libre.
- `consultar_stock` tiene una firma única.
- `propias` y `prendas_propias` usan tipos de prenda (`pantalon`), no claves internas (`pant`).
- Un turno por mensaje es obligatorio; antes el trace podía traer solo el último.
- `CaseTrace.from_dict` reconstruye `Producto`: el trace sobrevive a guardarse y recargarse.
