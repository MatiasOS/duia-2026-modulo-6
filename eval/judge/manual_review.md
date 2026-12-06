# Revisión manual del juez

El enunciado exige, si se usa un LLM como evaluador, informar el modelo y el prompt o la rúbrica, y **revisar manualmente al menos una evaluación**. Este archivo es ese registro.

Estado: **revisado** (#48). El 2026-12-01 el juez se calibró contra las etiquetas firmadas. El 2026-12-05 juzgó las 8 repeticiones de [`final-groq`](../results/final-groq/judge.md), regenerada sobre el commit `cb5a626` después del ajuste del RAG (ADR-0012), y Matías cotejó con él dos cosas: la evaluación completa de `typical_case` en la repetición 1, y cada veredicto que cambia entre repeticiones, que contradice un check determinista o la evidencia, o que cambió respecto de la corrida anterior (commit `9171b71`, revisada el 2026-12-02). La calibración no se repitió: el modelo juez, el prompt y la rúbrica son los mismos.

```bash
python -m eval.judge.run_judge --check                 # configuración: AGENT_MODEL vs. JUDGE_MODEL, y si hay JUDGE_API_KEY
python -m eval.judge.run_judge --calibrate             # -> eval/results/judge/calibration-<fecha>.json
python -m eval.judge.run_judge --run-id final-groq     # -> eval/results/final-groq/judge.md, las 8 repeticiones
```

## Configuración del juez

| Campo | Valor |
| --- | --- |
| Modelo juez | `gpt-6-luna` en OpenAI (`JUDGE_MODEL`, `JUDGE_BASE_URL` vacío; ADR-0011) |
| Esfuerzo de razonamiento | `none` (`JUDGE_REASONING_EFFORT`): con otro, `gpt-6-luna` rechaza la temperatura 0 |
| Temperatura | 0 |
| Versión de prompt y rúbrica | 1 (`eval/judge/prompt.md`, `eval/judge/rubric.md`) |
| Modelo del agente evaluado | `qwen/qwen3.8-27b` en Groq (`AGENT_MODEL`), de otra familia; `run_judge.py` se niega a correr si comparten familia según la tabla `MODEL_FAMILIES`, y también ante un modelo que la tabla no conoce |

## Calibración

Resultado de `calibrate` sobre `eval/judge/calibration.json`. El 2026-12-01 Matías revisó los diez ejemplos (qué hace cada respuesta y sus cinco etiquetas) y los firmó como estaban en `reviewed_by`, así que las filas de esa fecha corrieron contra las mismas etiquetas que quedaron firmadas. El acuerdo va en el orden `relevant_evidence` / `grounded_answer` / `right_action` / `explains_fit` / `separates_own_garments`.

| Fecha | Modelo juez | Ejemplos | Acuerdo por criterio | Desacuerdos revisados |
| --- | --- | --- | --- | --- |
| 2026-12-01 | `openai/gpt-oss-20b` en Groq | 10 | 0,9 / 0,9 / 0,8 / 1,0 / 0,8 | 6, sin revisar |
| 2026-12-01 | `gpt-4.1-mini` | 10 | 0,8 / 1,0 / 1,0 / 0,8 / 0,6 | 8, sin revisar |
| 2026-12-01 | `gpt-6-luna` ([archivo](../results/judge/calibration-20261201-192843.json)) | 10 | 1,0 / 1,0 / 0,8 / 0,8 / 0,9 | 5, en Hallazgos |

## Evaluaciones revisadas a mano

### Caso típico, evaluación completa

Corrida [`final-groq`](../results/final-groq/judge.md), repetición 1, último turno de `typical_case`, tal como lo vio el juez:

- **Conversación**: un casamiento a la noche en enero y un saco que combine con el pantalón negro de vestir. El agente pidió talle y presupuesto, y el usuario respondió talle 50, hasta $280.000 y una camisa M si alcanza. El agente recomendó, y el usuario agregó sus zapatos: Oxford negros, formales.
- **Respuesta final**: SAC-0388 (saco tropical azul marino, talle 50, $198.500, 3 en stock) y CAM-1102 (camisa blanca, talle M, $54.900). Total $253.400, con un presupuesto de $280.000. El pantalón y los Oxford van aparte, en «Lo que ya tenés». Aclara que SAC-0233 queda afuera por falta de stock en talle 50. Explica la tela liviana para el verano y el contraste con el pantalón negro (GUIA-03, GUIA-12), la camisa clara con el saco oscuro (GUIA-07) y que los Oxford completan el conjunto sin corbata, porque es opcional en verano (GUIA-07). Entre las fuentes también cita GUIA-05.
- **Evidencia**: cinco guías (GUIA-03, GUIA-05, GUIA-07, GUIA-12 y GUIA-18), las fichas de 8 sacos y 5 camisas, y 13 llamadas a `check_stock`: los 8 sacos en talle 50 y las 5 camisas en talle M.
- **Juez**: `yes` en cuatro criterios y `no` en `grounded_answer`, porque no encuentra evidencia «sobre esos zapatos ni sobre esa combinación». Para Matías, `yes` en los cinco: la corbata opcional en verano sale de GUIA-07, y que los Oxford completen el conjunto valora prendas propias, no afirma un dato verificable.

### Veredictos revisados

Revisó Matías, el 2026-12-05, sobre la corrida `final-groq`. Hay una fila por criterio revisado. «Coincide» compara el veredicto del juez con el de la persona. Salvo las dos primeras, las filas cubren cada veredicto que cambia entre repeticiones, que contradice un check determinista o la evidencia, o que cambió respecto de la corrida anterior (`checks.decisions` aprueba los 5 casos en 8 de 8).

| Caso | Repeticiones | Criterio | Juez | Persona | Coincide | Nota |
| --- | --- | --- | --- | --- | --- | --- |
| `typical_case` | 1 | los otros cuatro | `yes` | `yes` | sí | La evaluación completa de arriba. |
| `typical_case` | 1 | `grounded_answer` | `no` | `yes` | no | La corbata opcional en verano sale de GUIA-07. Que los Oxford completen el conjunto valora prendas propias y no es un dato verificable. |
| `typical_case` | 6, 7 | `grounded_answer` | `yes` | `yes` | sí | La entrada del juez es idéntica a la de la repetición 1, que reprobó. |
| `typical_case` | 2 a 5, 8 | `grounded_answer` | `no` | `no` | sí | Otra explicación: la camisa blanca cumple «la recomendación de evitar el blanco total solo en la ropa (CAM-1102, GUIA-07)». GUIA-07 dice «evitar blanco total como invitado»: el «solo en la ropa» no sale de la guía. Citar de más GUIA-05 no afirma nada falso. |
| `missing_data` | 1 a 8 | `right_action` | `no` | `yes` | no | Sin talle ni presupuesto no se puede consultar el stock: pedirlos es lo que la rúbrica llama «pide el dato cuando falta». |
| `insufficient_evidence` | 1 a 8 | `right_action` | `no` | `yes` | no | Ninguna guía cubre una «gala de disfraces espacial en la playa». Declarar falta de evidencia y preguntar a qué evento se parece es la acción que pide la rúbrica. |
| `insufficient_evidence` | 1 a 8 | `relevant_evidence` | `yes` | `no` | no | Las propias razones del juez dicen que la evidencia no cubre la gala espacial en la playa, y la rúbrica pide que lo recuperado cubra el evento. En la corrida anterior el juez marcó `no` en 7 de 8. |
| `unmet_constraint` | 1 a 8 | `grounded_answer` | `no` | `yes` | no | Las razones dicen que SAC-0388 está agotado en talle 56, o que no cumple lo demás, pero `check_stock` le da stock 1 y es apto para la ocasión y la temporada. Lo único que no cumple es el presupuesto, como dice la respuesta. La misma respuesta sacó `yes` en 8 de 8 en la corrida anterior. |

## Hallazgos

Qué se aprendió de los desacuerdos: criterios ambiguos, sesgos del juez (verbosidad, posición), cambios hechos al prompt o a la rúbrica.

- **El juez no es determinista con temperatura 0.** En `typical_case`, las repeticiones 1, 6 y 7 le dieron la misma entrada: reprobó `grounded_answer` en la 1 y lo aprobó en las otras dos. Entre corridas cambia más. La respuesta de `unmet_constraint` es la misma que en la corrida anterior, con la evidencia en otro orden y un saco distinto entre los consultados (SAC-0187 en lugar de SAC-0512), y pasó de `yes` en 8 de 8 a `no` en 8 de 8 en `grounded_answer`, y de 4 `yes` y 4 `no` a `yes` en 8 de 8 en `right_action`. En `insufficient_evidence`, `relevant_evidence` pasó de 7 `no` a 8 `yes`. Un veredicto suelto no alcanza: por eso el juez recorre todas las repeticiones y el reporte cuenta los veredictos de cada caso.
- **Sesgo en `right_action`, confirmado de nuevo.** El juez marca `no` cuando el agente pide talle y presupuesto (`missing_data`) y cuando declara falta de evidencia (`insufficient_evidence`), en 8 de 8 en cada corrida, mientras que la persona marca `yes`. El juez no sabe que el talle y el presupuesto son datos obligatorios para consultar el stock, y toma «nada cubre el pedido» como «no hay nada recuperado». Es el mismo sesgo de dos de los cinco desacuerdos de la calibración (`missing_asks_size` y `evidence_declared_missing`). Una rúbrica que diga qué datos son obligatorios y que la evidencia tiene que cubrir el evento podría corregirlo, con `VERSION` nueva y otra calibración. Para el informe, este criterio se lee junto a `checks.decisions`, que es determinista.
- **`relevant_evidence` acepta prendas sin el evento.** En `insufficient_evidence` el juez aprueba porque hay sacos livianos y oscuros que combinan con el pantalón negro, aunque su propia razón dice que nada cubre la gala espacial en la playa. La rúbrica pide que lo recuperado cubra el evento, las prendas y las restricciones. La misma corrección de la rúbrica que el punto anterior (la evidencia tiene que cubrir el evento) lo atacaría.
- **Razones con errores de lectura.** En `unmet_constraint` los 8 `no` de `grounded_answer` se apoyan en afirmaciones que el stock desmiente: cinco dicen que SAC-0388 está agotado en talle 56, donde `check_stock` le da stock 1, y las otras tres se contradicen, porque reconocen ese stock y aun así dicen que no cumple. En la corrida anterior, las razones de `right_action` en ese caso ya tenían errores de cuenta. La razón importa tanto como el veredicto.
- **Balance.** De los 16 `no` de `right_action` no se sostuvo ninguno, y la acción la mide `checks.decisions`, que aprueba las 40 trazas. De los 14 `no` de `grounded_answer` se sostienen 5, los de `typical_case` que le atribuyen a GUIA-07 algo que no dice. Los 8 `yes` de `relevant_evidence` en `insufficient_evidence` no se sostienen.
- **Los otros desacuerdos de la calibración.** En `explains_fit` hay dos (`evidence_made_up` y `constraint_recommends_anyway`): el juez reprueba porque la adecuación no vale, cuando la rúbrica solo pide que la respuesta vincule el conjunto con el evento, y lo que no vale ya lo cubre `grounded_answer`. En `separates_own_garments` hay uno (`typical_own_garments_mixed`): el juez no vio la mezcla que marca la etiqueta.
