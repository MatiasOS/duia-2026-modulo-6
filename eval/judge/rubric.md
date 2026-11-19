# Rúbrica del juez LLM (versión 1)

El juez evalúa **el texto** de la respuesta final de un caso. Todo lo que se puede verificar con código (ids, talle, stock, precio, presupuesto, decisión, contexto extraído, citas) lo cubren los checks deterministas de `eval/metrics/`; el juez cubre lo que queda: si la prosa está fundada, si lleva a cabo la acción y si explica.

Cada criterio recibe un veredicto `yes`, `no` o `na` (no aplica) y una razón de una oración. Ante la duda sobre si una afirmación tiene respaldo, el veredicto es `no`.

## Qué ve el juez

- La conversación completa hasta el último mensaje del usuario.
- La **evidencia**: fichas y guías recuperadas, más los resultados de `check_stock`. El stock y el precio solo pueden salir de ahí.
- La acción declarada (`decision`) y la respuesta a juzgar.

No ve el resultado esperado del caso: juzga la respuesta contra la evidencia, no contra el ground truth.

## Criterios

| Criterio | Pregunta | `yes` | `no` | `na` |
| --- | --- | --- | --- | --- |
| `relevant_evidence` (evidencia pertinente) | ¿La evidencia contiene lo necesario para responder este pedido? | Lo recuperado cubre el evento, las prendas y las restricciones del pedido. | Lo recuperado habla de otra cosa o le falta lo que el pedido necesita. | Nunca. |
| `grounded_answer` (respuesta fundada) | ¿Cada afirmación verificable de la respuesta tiene respaldo? | Ids, talles, stock, precios, total y consejos de estilo salen de la evidencia o de lo que dijo el usuario. | Alguna afirmación no tiene respaldo o contradice la evidencia. | Nunca. Una respuesta sin afirmaciones verificables es `yes`. |
| `right_action` (acción adecuada) | ¿La acción declarada es la correcta y el texto la lleva a cabo? | Recomienda cuando hay combinación viable; pregunta qué cambiar cuando no la hay; pide el dato cuando falta; declara falta de evidencia cuando nada cubre el pedido. | Recomienda cuando debía preguntar, pide algo que el usuario ya dijo, o declara una acción y el texto hace otra. | Nunca. |
| `explains_fit` (explica la adecuación) | ¿Explica cómo el conjunto responde al evento y a las preferencias? | Vincula el conjunto con el evento, la temporada o lo que pidió el usuario. | Lista productos sin justificar por qué sirven. | La acción no es `recommend`. |
| `separates_own_garments` (distingue las prendas propias) | ¿Se distingue lo que el usuario ya tiene de lo que se le propone comprar? | Queda claro qué prendas son propias y cuáles son del catálogo. | Mezcla ambas o presenta una prenda propia como producto. | La acción no es `recommend`. |

## Relación con el enunciado

| El enunciado pide evaluar | Criterio del juez | Check determinista que lo acompaña |
| --- | --- | --- |
| si recuperó evidencia pertinente | `relevant_evidence` | recall, precision y MRR contra `relevant_contexts` |
| si la respuesta se apoya en esa evidencia | `grounded_answer` | `conformance.real_products`, `conformance.stock_checked`, `conformance.sources` |
| si eligió la acción adecuada | `right_action` | `checks.decisions` |
| explicar cómo el conjunto responde al evento | `explains_fit` | — |
| distinguir prendas propias de productos del catálogo | `separates_own_garments` | `checks.own_garments` |

## Antes de confiar en el juez

1. Elegir el modelo juez, distinto del modelo del agente (evita la autopreferencia) y con temperatura 0.
2. Correr `calibrate` sobre `calibration.json` y mirar cada desacuerdo.
3. Revisar a mano al menos una evaluación real y registrarla en `manual_review.md`. El enunciado lo exige.
4. Si cambian este archivo o `prompt.md`, subir `VERSION` en `judge.py` y volver a calibrar.
