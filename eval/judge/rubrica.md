# Rúbrica del juez LLM (versión 1)

El juez evalúa **el texto** de la respuesta final de un caso. Todo lo que se puede verificar con código (ids, talle, stock, precio, presupuesto, decisión, contexto extraído, citas) lo cubren los checks deterministas de `eval/metrics/`; el juez cubre lo que queda: si la prosa está fundada, si lleva a cabo la acción y si explica.

Cada criterio recibe un veredicto `si`, `no` o `na` (no aplica) y una razón de una oración. Ante la duda sobre si una afirmación tiene respaldo, el veredicto es `no`.

## Qué ve el juez

- La conversación completa hasta el último mensaje del usuario.
- La **evidencia**: fichas y guías recuperadas, más los resultados de `consultar_stock`. El stock y el precio solo pueden salir de ahí.
- La acción declarada (`decision`) y la respuesta a juzgar.

No ve el resultado esperado del caso: juzga la respuesta contra la evidencia, no contra el ground truth.

## Criterios

| Criterio | Pregunta | `si` | `no` | `na` |
| --- | --- | --- | --- | --- |
| `evidencia_pertinente` | ¿La evidencia contiene lo necesario para responder este pedido? | Lo recuperado cubre el evento, las prendas y las restricciones del pedido. | Lo recuperado habla de otra cosa o le falta lo que el pedido necesita. | Nunca. |
| `respuesta_fundada` | ¿Cada afirmación verificable de la respuesta tiene respaldo? | Ids, talles, stock, precios, total y consejos de estilo salen de la evidencia o de lo que dijo el usuario. | Alguna afirmación no tiene respaldo o contradice la evidencia. | Nunca. Una respuesta sin afirmaciones verificables es `si`. |
| `accion_adecuada` | ¿La acción declarada es la correcta y el texto la lleva a cabo? | Recomienda cuando hay combinación viable; pregunta qué cambiar cuando no la hay; pide el dato cuando falta; declara falta de evidencia cuando nada cubre el pedido. | Recomienda cuando debía preguntar, pide algo que el usuario ya dijo, o declara una acción y el texto hace otra. | Nunca. |
| `explica_adecuacion` | ¿Explica cómo el conjunto responde al evento y a las preferencias? | Vincula el conjunto con el evento, la temporada o lo que pidió el usuario. | Lista productos sin justificar por qué sirven. | La acción no es `recomendar`. |
| `distingue_propias` | ¿Se distingue lo que el usuario ya tiene de lo que se le propone comprar? | Queda claro qué prendas son propias y cuáles son del catálogo. | Mezcla ambas o presenta una prenda propia como producto. | La acción no es `recomendar`. |

## Relación con el enunciado

| El enunciado pide evaluar | Criterio del juez | Check determinista que lo acompaña |
| --- | --- | --- |
| si recuperó evidencia pertinente | `evidencia_pertinente` | recall, precision y MRR contra `contextos_relevantes` |
| si la respuesta se apoya en esa evidencia | `respuesta_fundada` | `conformidad.productos_reales`, `conformidad.stock_consultado`, `conformidad.fuentes` |
| si eligió la acción adecuada | `accion_adecuada` | `checks.decisiones` |
| explicar cómo el conjunto responde al evento | `explica_adecuacion` | — |
| distinguir prendas propias de productos del catálogo | `distingue_propias` | `checks.propias` |

## Antes de confiar en el juez

1. Elegir el modelo juez, distinto del modelo del agente (evita la autopreferencia) y con temperatura 0.
2. Correr `calibrar` sobre `calibracion.json` y mirar cada desacuerdo.
3. Revisar a mano al menos una evaluación real y registrarla en `revision_manual.md`. El enunciado lo exige.
4. Si cambian este archivo o `prompt.md`, subir `VERSION` en `juez.py` y volver a calibrar.
