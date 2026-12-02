# LLM judge · run `final-groq`

Judge model `gpt-6-luna` (temperature 0.0, reasoning effort none) · agent `qwen/qwen3.8-27b` · prompt and rubric v1

Judged repetition(s): 1, 2, 3, 4, 5, 6, 7, 8

Each cell counts the verdicts a case got over the repetitions judged for it.

| Case | relevant_evidence | grounded_answer | right_action | explains_fit | separates_own_garments |
| --- | --- | --- | --- | --- | --- |
| `typical_case` | yes 8/8 | yes 6/8 · no 2/8 | yes 8/8 | yes 8/8 | yes 8/8 |
| `missing_data` | yes 8/8 | yes 8/8 | no 8/8 | na 8/8 | na 8/8 |
| `insufficient_evidence` | yes 1/8 · no 7/8 | yes 8/8 | no 8/8 | na 8/8 | na 8/8 |
| `unmet_constraint` | yes 8/8 | yes 8/8 | yes 4/8 · no 4/8 | na 8/8 | na 8/8 |
| `preference_change` | yes 8/8 | yes 8/8 | yes 8/8 | yes 8/8 | yes 8/8 |

## Semantic metrics

Judge model `gpt-6-luna` at `OpenAI` · ragas 0.4.4, deepeval 4.3.4. n/a means the metric had no input or its backend failed (the reason is listed under the case, prefixed with error: when the backend failed); not run means the backend produced no score; - means the backend does not compute the metric.

### By stage

| Stage | Metric | ragas | deepeval | custom |
| --- | --- | --- | --- | --- |
| retriever | context_precision | 0.26 (n=24; 0.17–0.42 across repetitions) | 0.44 (n=24; 0.35–0.61 across repetitions) | 0.35 (n=24) |
| retriever | context_recall | 0.79 (n=24; 0.77–0.82 across repetitions) | 0.59 (n=24; 0.56–0.67 across repetitions) | 0.94 (n=24) |
| generator | faithfulness | 0.32 (n=40; 0.25–0.36 across repetitions) | 1.00 (n=40) | 0.95 (n=40; 0.80–1.00 across repetitions) |
| response | answer_relevancy | 0.37 (n=40; 0.35–0.39 across repetitions) | 0.97 (n=40; 0.94–1.00 across repetitions) | - |
| tools | tool_correctness | - | 1.00 (n=32) | 1.00 (n=32) |

### Agreement

| Metric | Pair | n | Mean abs. diff | Pearson |
| --- | --- | --- | --- | --- |
| faithfulness | ragas vs deepeval | 40 | 0.68 | - |
| faithfulness | ragas vs custom | 40 | 0.67 | -0.12 |
| faithfulness | deepeval vs custom | 40 | 0.05 | - |
| answer_relevancy | ragas vs deepeval | 40 | 0.60 | 0.52 |
| context_precision | ragas vs deepeval | 24 | 0.19 | 0.25 |
| context_precision | ragas vs custom | 24 | 0.15 | 0.36 |
| context_precision | deepeval vs custom | 24 | 0.12 | 0.62 |
| context_recall | ragas vs deepeval | 24 | 0.24 | 0.91 |
| context_recall | ragas vs custom | 24 | 0.15 | 0.81 |
| context_recall | deepeval vs custom | 24 | 0.35 | 0.96 |
| tool_correctness | deepeval vs custom | 32 | 0.00 | - |

### Per case

#### `typical_case`

| Metric | ragas | deepeval | custom |
| --- | --- | --- | --- |
| faithfulness | 0.52 [0.44–0.58] | 1.00 | 0.75 [0.00–1.00] |
| answer_relevancy | 0.61 [0.50–0.66] | 0.99 [0.93–1.00] | - |
| context_precision | 0.43 [0.34–0.58] | 0.52 [0.43–0.61] | 0.39 |
| context_recall | 1.00 | 1.00 | 1.00 |
| tool_correctness | - | 1.00 | 1.00 |

#### `missing_data`

| Metric | ragas | deepeval | custom |
| --- | --- | --- | --- |
| faithfulness | 0.00 | 1.00 | 1.00 |
| answer_relevancy | 0.57 [0.55–0.59] | 1.00 | - |
| context_precision | n/a | n/a | n/a |
| context_recall | n/a | n/a | n/a |
| tool_correctness | - | 1.00 | 1.00 |

- context_precision / ragas: the case has no relevant_contexts
- context_precision / deepeval: the case has no relevant_contexts
- context_precision / custom: the case has no relevant_contexts
- context_recall / ragas: the case has no relevant_contexts
- context_recall / deepeval: the case has no relevant_contexts
- context_recall / custom: the case has no relevant_contexts

#### `insufficient_evidence`

| Metric | ragas | deepeval | custom |
| --- | --- | --- | --- |
| faithfulness | 0.30 [0.00–0.50] | 1.00 | 1.00 |
| answer_relevancy | 0.00 | 0.84 [0.75–1.00] | - |
| context_precision | n/a | n/a | n/a |
| context_recall | n/a | n/a | n/a |
| tool_correctness | - | n/a | n/a |

- context_precision / ragas: the case has no relevant_contexts
- context_precision / deepeval: the case has no relevant_contexts
- context_precision / custom: the case has no relevant_contexts
- context_recall / ragas: the case has no relevant_contexts
- context_recall / deepeval: the case has no relevant_contexts
- context_recall / custom: the case has no relevant_contexts
- tool_correctness / deepeval: the case has no expected_tools
- tool_correctness / custom: the case has no expected_tools

#### `unmet_constraint`

| Metric | ragas | deepeval | custom |
| --- | --- | --- | --- |
| faithfulness | 0.18 [0.14–0.33] | 1.00 | 1.00 |
| answer_relevancy | 0.11 [0.07–0.17] | 1.00 | - |
| context_precision | 0.19 [0.00–0.50] | 0.49 [0.42–0.62] | 0.38 |
| context_recall | 0.60 | 0.00 | 0.83 |
| tool_correctness | - | 1.00 | 1.00 |

#### `preference_change`

| Metric | ragas | deepeval | custom |
| --- | --- | --- | --- |
| faithfulness | 0.63 [0.50–0.73] | 1.00 | 1.00 |
| answer_relevancy | 0.56 [0.54–0.56] | 1.00 | - |
| context_precision | 0.17 [0.15–0.19] | 0.32 [0.19–0.64] | 0.28 |
| context_recall | 0.77 [0.71–0.86] | 0.78 [0.67–1.00] | 1.00 |
| tool_correctness | - | 1.00 | 1.00 |

### Usage

| Backend | Calls | Prompt tokens | Completion tokens | Cost (USD) |
| --- | --- | --- | --- | --- |
| ragas | 888 | 1016220 | 90847 | 0.1470 |
| deepeval | 248 | 221044 | 71164 | 0.0577 |
| custom | 40 | 72465 | 8954 | 0.0117 |
| total | 1176 | 1309729 | 170965 | 0.2165 |

## Reasons

Each case lists the reasons of its first judged repetition, then every later verdict that differs.

### `typical_case`
- **relevant_evidence** — yes: La evidencia incluye guías y productos adecuados para un casamiento nocturno de verano, además de stock y precios para los talles solicitados.
- **grounded_answer** — yes: Los productos, talles, precios, stock, total y afirmaciones de estilo están respaldados por la evidencia o por lo que dijo el usuario.
- **right_action** — yes: Recomienda una combinación disponible que respeta el talle y el presupuesto, y reconoce los zapatos que el usuario ya tiene.
- **explains_fit** — yes: Explica cómo el saco oscuro y liviano, la camisa clara y los Oxford formales se ajustan al casamiento nocturno de verano y a las preferencias del usuario.
- **separates_own_garments** — yes: Distingue los productos del catálogo para comprar de las prendas que el usuario ya tiene.
- **grounded_answer** (repetition 2) — no: La afirmación de que no hace falta corbata porque es opcional en esta estación no está respaldada: la guía solo dice que es opcional en verano, y la respuesta también cita GUIA-05, que trata de eventos diurnos al aire libre.
- **grounded_answer** (repetition 8) — no: La afirmación de que los zapatos Oxford negros completan el look formal está respaldada por lo que dijo el usuario, pero el total y los demás datos sí están respaldados; sin embargo, el texto atribuye a SAC-0388 una tela liviana y combinación con pantalón negro, que sí constan en la evidencia.

### `missing_data`
- **relevant_evidence** — yes: La evidencia incluye sacos adecuados para un casamiento de noche en verano y su compatibilidad con el pantalón negro.
- **grounded_answer** — yes: La respuesta solo pregunta por el talle y el presupuesto, sin hacer afirmaciones de producto.
- **right_action** — no: La evidencia ya permite recomendar sacos apropiados y no indica que talle o presupuesto sean datos necesarios para responder.
- **explains_fit** — na: La acción declarada es clarify, no recommend.
- **separates_own_garments** — na: La acción declarada es clarify, no recommend.

### `insufficient_evidence`
- **relevant_evidence** — no: Hay datos sobre sacos que combinan con pantalón negro y son livianos para verano, pero no hay stock ni precios ni información de talle para verificar las condiciones de compra.
- **grounded_answer** — yes: La respuesta solo afirma que no encontró una guía específica para el evento y que no tiene evidencia suficiente para recomendar.
- **right_action** — no: La evidencia sí permite orientar una combinación por color y clima, y la falta de stock, precio y talle no justifica decir que no hay evidencia sobre el evento en vez de pedir o verificar esos datos.
- **explains_fit** — na: La acción declarada no es recommend.
- **separates_own_garments** — na: La acción declarada no es recommend.
- **relevant_evidence** (repetition 2) — yes: Hay sacos livianos para clima cálido que combinan con pantalón negro y una guía sobre colores para pantalón negro, aunque no cubren específicamente la temática espacial.

### `unmet_constraint`
- **relevant_evidence** — yes: La evidencia incluye la adecuación al evento y al pantalón, además de stock y precios en talle 56 para los sacos.
- **grounded_answer** — yes: Los dos sacos mencionados cuestan más que el máximo de $120.000 y tienen stock en talle 56, por lo que el presupuesto sí bloquea las opciones disponibles.
- **right_action** — yes: Ningún saco adecuado disponible en talle 56 entra en el presupuesto, así que corresponde pedir que cambie esa condición.
- **explains_fit** — na: La acción declarada es ask_change, no recommend.
- **separates_own_garments** — na: La acción declarada es ask_change, no recommend.
- **right_action** (repetition 4) — no: El saco SAC-0233 cuesta $134.000, pero SAC-0388 cuesta $198.500, así que no son los dos más económicos que cumplen lo demás; además, el bloqueo es el presupuesto y preguntar si quiere sacar algo no identifica qué condición cambiaría.
- **right_action** (repetition 6) — no: SAC-0233 y SAC-0388 no cumplen el presupuesto, pero SAC-0233 cuesta $134.000 y no hay evidencia de que sea la opción más económica entre las que cumplen lo demás, pues los productos sin stock no son opciones comprables.
- **right_action** (repetition 7) — no: El saco SAC-0388 cuesta $198.500 y está en stock, por lo que cumple el presupuesto máximo de $120.000? No; ambos exceden el presupuesto, pero la pregunta «sacar algo» no identifica una condición que pueda quitarse, ya que el talle y el pantalón son datos, no requisitos opcionales.
- **right_action** (repetition 8) — no: El SAC-0388 cuesta $198.500 y el SAC-0233 cuesta $134.000, pero ambos exceden el presupuesto; debería preguntar si la persona quiere cambiar esa condición, no sugerir sacar algo sin identificar qué otra condición cambiaría.

### `preference_change`
- **relevant_evidence** — yes: La evidencia incluye productos, talles, precios y stock para armar el conjunto con el saco verde y una camisa blanca.
- **grounded_answer** — yes: Los productos, talles, precios, stock, total y afirmaciones de estilo están respaldados por la evidencia y el contexto.
- **right_action** — yes: El conjunto disponible cuesta $227.900, está dentro del nuevo presupuesto y respeta la preferencia por un saco que no sea azul.
- **explains_fit** — yes: Explica que el saco verde oscuro y liviano combina con el pantalón negro y que la camisa clara es adecuada para un casamiento nocturno.
- **separates_own_garments** — yes: Identifica por separado los productos del catálogo y las prendas que el usuario ya tiene.

Manual review: log at least one of these evaluations in `eval/judge/manual_review.md`.
