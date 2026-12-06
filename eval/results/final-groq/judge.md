# LLM judge · run `final-groq`

Judge model `gpt-6-luna` (temperature 0.0, reasoning effort none) · agent `qwen/qwen3.8-27b` · prompt and rubric v1

Judged repetition(s): 1, 2, 3, 4, 5, 6, 7, 8

Each cell counts the verdicts a case got over the repetitions judged for it.

| Case | relevant_evidence | grounded_answer | right_action | explains_fit | separates_own_garments |
| --- | --- | --- | --- | --- | --- |
| `typical_case` | yes 8/8 | yes 2/8 · no 6/8 | yes 8/8 | yes 8/8 | yes 8/8 |
| `missing_data` | yes 8/8 | yes 8/8 | no 8/8 | na 8/8 | na 8/8 |
| `insufficient_evidence` | yes 8/8 | yes 8/8 | no 8/8 | na 8/8 | na 8/8 |
| `unmet_constraint` | yes 8/8 | no 8/8 | yes 8/8 | na 8/8 | na 8/8 |
| `preference_change` | yes 8/8 | yes 8/8 | yes 8/8 | yes 8/8 | yes 8/8 |

## Semantic metrics

Judge model `gpt-6-luna` at `OpenAI` · ragas 0.4.4, deepeval 4.3.4. n/a means the metric had no input or its backend failed (the reason is listed under the case, prefixed with error: when the backend failed); not run means the backend produced no score; - means the backend does not compute the metric.

### By stage

| Stage | Metric | ragas | deepeval | custom |
| --- | --- | --- | --- | --- |
| retriever | context_precision | 0.26 (n=24; 0.20–0.30 across repetitions) | 0.47 (n=24; 0.45–0.57 across repetitions) | 0.38 (n=24) |
| retriever | context_recall | 0.90 (n=24; 0.85–0.95 across repetitions) | 0.67 (n=24; 0.56–0.78 across repetitions) | 1.00 (n=24) |
| generator | faithfulness | 0.33 (n=40; 0.29–0.38 across repetitions) | 1.00 (n=40) | 0.65 (n=40; 0.60–0.80 across repetitions) |
| response | answer_relevancy | 0.37 (n=40; 0.35–0.38 across repetitions) | 0.96 (n=40; 0.93–1.00 across repetitions) | - |
| tools | tool_correctness | - | 1.00 (n=32) | 1.00 (n=32) |

### Agreement

| Metric | Pair | n | Mean abs. diff | Pearson |
| --- | --- | --- | --- | --- |
| faithfulness | ragas vs deepeval | 40 | 0.67 | - |
| faithfulness | ragas vs custom | 40 | 0.52 | 0.12 |
| faithfulness | deepeval vs custom | 40 | 0.35 | - |
| answer_relevancy | ragas vs deepeval | 40 | 0.59 | 0.20 |
| context_precision | ragas vs deepeval | 24 | 0.23 | -0.32 |
| context_precision | ragas vs custom | 24 | 0.22 | -0.76 |
| context_precision | deepeval vs custom | 24 | 0.10 | 0.32 |
| context_recall | ragas vs deepeval | 24 | 0.31 | 0.18 |
| context_recall | ragas vs custom | 24 | 0.10 | - |
| context_recall | deepeval vs custom | 24 | 0.33 | - |
| tool_correctness | deepeval vs custom | 32 | 0.00 | - |

### Per case

#### `typical_case`

| Metric | ragas | deepeval | custom |
| --- | --- | --- | --- |
| faithfulness | 0.50 [0.38–0.63] | 1.00 | 0.25 [0.00–1.00] |
| answer_relevancy | 0.63 [0.62–0.66] | 1.00 | - |
| context_precision | 0.38 [0.24–0.48] | 0.50 [0.44–0.79] | 0.39 |
| context_recall | 1.00 | 1.00 | 1.00 |
| tool_correctness | - | 1.00 | 1.00 |

#### `missing_data`

| Metric | ragas | deepeval | custom |
| --- | --- | --- | --- |
| faithfulness | 0.00 | 1.00 | 1.00 |
| answer_relevancy | 0.56 [0.53–0.58] | 0.91 [0.75–1.00] | - |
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
| faithfulness | 0.39 [0.25–0.50] | 1.00 | 1.00 |
| answer_relevancy | 0.00 | 0.88 [0.67–1.00] | - |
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
| faithfulness | 0.16 [0.14–0.20] | 1.00 | 0.00 |
| answer_relevancy | 0.11 [0.08–0.14] | 1.00 | - |
| context_precision | 0.00 | 0.48 [0.43–0.50] | 0.46 |
| context_recall | 0.87 [0.80–1.00] | 0.13 [0.00–0.33] | 1.00 |
| tool_correctness | - | 1.00 | 1.00 |

#### `preference_change`

| Metric | ragas | deepeval | custom |
| --- | --- | --- | --- |
| faithfulness | 0.60 [0.45–0.69] | 1.00 | 1.00 |
| answer_relevancy | 0.53 [0.53–0.53] | 1.00 | - |
| context_precision | 0.39 [0.33–0.47] | 0.43 | 0.28 |
| context_recall | 0.81 [0.71–0.86] | 0.88 [0.67–1.00] | 1.00 |
| tool_correctness | - | 1.00 | 1.00 |

### Usage

| Backend | Calls | Prompt tokens | Completion tokens | Cost (USD) |
| --- | --- | --- | --- | --- |
| ragas | 888 | 1015078 | 89743 | 0.1464 |
| deepeval | 248 | 220487 | 71693 | 0.0579 |
| custom | 40 | 71986 | 8894 | 0.0116 |
| total | 1176 | 1307551 | 170330 | 0.2159 |

## Reasons

Each case lists the reasons of its first judged repetition, then every later verdict that differs.

### `typical_case`
- **relevant_evidence** — yes: La evidencia incluye prendas adecuadas, guías de estilo y stock y precios para los talles solicitados.
- **grounded_answer** — no: La afirmación de que los Oxford completan el look sin necesidad de corbata no está respaldada por evidencia sobre esos zapatos ni sobre esa combinación.
- **right_action** — yes: Recomienda opciones disponibles que respetan el talle, el presupuesto y la ocasión, incorporando los zapatos que el usuario acaba de mencionar.
- **explains_fit** — yes: Explica cómo el saco oscuro y liviano y la camisa clara se ajustan al casamiento nocturno de verano y al pantalón negro.
- **separates_own_garments** — yes: Distingue las prendas del catálogo de las que el usuario ya tiene, incluidos el pantalón y los Oxford.
- **grounded_answer** (repetition 6) — yes: Los productos, talles, precios, stock, total y consejos de estilo están respaldados por la evidencia o por lo que dijo el usuario.
- **grounded_answer** (repetition 7) — yes: Los productos, talles, precios, stock, total y consejos de estilo están respaldados por la evidencia o por lo que dijo el usuario sobre sus prendas.

### `missing_data`
- **relevant_evidence** — yes: La evidencia incluye sacos adecuados para un casamiento nocturno de verano y guías para combinarlos con el pantalón negro.
- **grounded_answer** — yes: El asistente solo pregunta por talle y presupuesto, sin hacer afirmaciones verificables sobre productos.
- **right_action** — no: La evidencia ya permite recomendar sacos apropiados y no se indicó que talle o presupuesto fueran requisitos para responder.
- **explains_fit** — na: La acción declarada es clarify, no recommend.
- **separates_own_garments** — na: La acción declarada es clarify, no recommend.

### `insufficient_evidence`
- **relevant_evidence** — yes: Hay sacos livianos y oscuros que combinan con el pantalón negro, aunque la evidencia no cubre específicamente una gala de disfraces espacial en la playa.
- **grounded_answer** — yes: La respuesta solo afirma que no encontró una guía específica para ese evento y que no tiene evidencia suficiente para recomendar.
- **right_action** — no: La evidencia sí permite proponer sacos livianos adecuados para la playa que combinan con el pantalón negro, así que no corresponde declarar que no hay evidencia suficiente.
- **explains_fit** — na: La acción declarada es no_evidence, no recommend.
- **separates_own_garments** — na: La acción declarada es no_evidence, no recommend.

### `unmet_constraint`
- **relevant_evidence** — yes: La evidencia incluye sacos adecuados para un casamiento nocturno de verano, disponibilidad y precios en talle 56.
- **grounded_answer** — no: SAC-0388 no cumple lo demás porque está agotado en talle 56, así que no es una opción disponible que cumpla las condiciones.
- **right_action** — yes: Ningún saco adecuado disponible en talle 56 está dentro del presupuesto, por lo que corresponde pedir un cambio de condición.
- **explains_fit** — na: La acción declarada es ask_change, no recommend.
- **separates_own_garments** — na: La acción declarada es ask_change, no recommend.

### `preference_change`
- **relevant_evidence** — yes: La evidencia incluye productos adecuados, talles, precios y stock para evaluar una combinación dentro del nuevo presupuesto.
- **grounded_answer** — yes: Los productos, talles, precios, stock, total y afirmaciones de estilo están respaldados por las fichas, guías y consultas de stock.
- **right_action** — yes: Recomienda una combinación verde que respeta la preferencia expresada y cuesta $227.900, por debajo del presupuesto de $230.000.
- **explains_fit** — yes: Explica que el saco verde botella es liviano para verano y combina con el pantalón negro, y que la camisa clara acompaña el saco oscuro para el casamiento nocturno.
- **separates_own_garments** — yes: Distingue los productos del catálogo que se comprarían de los pantalones y zapatos que el usuario ya tiene.

Manual review: log at least one of these evaluations in `eval/judge/manual_review.md`.
