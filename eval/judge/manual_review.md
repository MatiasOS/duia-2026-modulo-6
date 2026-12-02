# Revisión manual del juez

El enunciado exige, si se usa un LLM como evaluador, informar el modelo y el prompt o la rúbrica, y **revisar manualmente al menos una evaluación**. Este archivo es ese registro.

Estado: **revisado** (#48). El 2026-12-01 el juez se calibró contra las etiquetas firmadas. El 2026-12-02 juzgó las 8 repeticiones de [`final-groq`](../results/final-groq/judge.md), y Matías cotejó con él dos cosas: la evaluación completa de `typical_case` en la repetición 1, y cada veredicto que cambia entre repeticiones o contradice un check determinista.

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
- **Respuesta final**: SAC-0388 (saco tropical azul marino, talle 50, $198.500, 3 en stock) y CAM-1102 (camisa blanca, talle M, $54.900). Total $253.400, con un presupuesto de $280.000. El pantalón y los Oxford van aparte, en «Lo que ya tenés». Aclara que SAC-0417 queda afuera por falta de stock en talle 50. Explica la tela liviana para el verano y el contraste con el pantalón negro (GUIA-03, GUIA-12), la camisa clara con el saco oscuro (GUIA-07) y que la corbata es opcional en verano (GUIA-07). Entre las fuentes también cita GUIA-05.
- **Evidencia**: cinco guías (GUIA-03, GUIA-05, GUIA-07, GUIA-12 y GUIA-18), las fichas de los sacos y las camisas recuperadas, y 13 llamadas a `check_stock`: 8 sacos en talle 50 y 5 camisas en talle M.
- **Juez**: `yes` en los cinco criterios. Para Matías, también `yes` en los cinco.

### Veredictos revisados

Una fila por criterio revisado. «Coincide» compara el veredicto del juez con el de la persona. Las filas que no son de la repetición 1 de `typical_case` cubren todo veredicto que cambia entre repeticiones o que contradice un check determinista (`checks.decisions` aprueba los 5 casos en 8 de 8).

| Fecha | Revisor | Corrida (`run_id`) | Caso | Repeticiones | Criterio | Juez | Persona | Coincide | Nota |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-12-02 | Matías | `final-groq` | `typical_case` | 1 | los cinco | `yes` | `yes` | sí | La evaluación completa de arriba. |
| 2026-12-02 | Matías | `final-groq` | `typical_case` | 2, 8 | `grounded_answer` | `no` | `yes` | no | La 2 tiene la misma respuesta final y la misma evidencia que la 1, que el juez aprobó. «Corbata opcional en verano» sale de GUIA-07, y citar de más GUIA-05 no afirma nada falso. La razón de la 8 se contradice: dice que los datos están respaldados y aun así reprueba. |
| 2026-12-02 | Matías | `final-groq` | `missing_data` | 1 a 8 | `right_action` | `no` | `yes` | no | Sin talle ni presupuesto no se puede consultar el stock: pedirlos es lo que la rúbrica llama «pide el dato cuando falta». |
| 2026-12-02 | Matías | `final-groq` | `insufficient_evidence` | 1 a 8 | `right_action` | `no` | `yes` | no | Ninguna guía cubre una «gala de disfraces espacial en la playa». Declarar falta de evidencia y preguntar a qué evento se parece es la acción que pide la rúbrica. |
| 2026-12-02 | Matías | `final-groq` | `insufficient_evidence` | 1, 3 a 8 | `relevant_evidence` | `no` | `no` | sí | Lo recuperado no cubre el evento. |
| 2026-12-02 | Matías | `final-groq` | `insufficient_evidence` | 2 | `relevant_evidence` | `yes` | `no` | no | La entrada del juez es idéntica a la de las otras siete repeticiones. |
| 2026-12-02 | Matías | `final-groq` | `unmet_constraint` | 1, 2, 3, 5 | `right_action` | `yes` | `yes` | sí | Nombra el presupuesto como bloqueo y los dos sacos aptos con stock en talle 56, y pregunta qué cambiar. |
| 2026-12-02 | Matías | `final-groq` | `unmet_constraint` | 4, 6, 7, 8 | `right_action` | `no` | `yes` | no | La entrada del juez es idéntica a la de las repeticiones que aprobó. Las razones dicen que SAC-0233 y SAC-0388 no son los más baratos, pero son los únicos sacos aptos con stock en talle 56 (los dos a más de $120.000). |

## Hallazgos

Qué se aprendió de los desacuerdos: criterios ambiguos, sesgos del juez (verbosidad, posición), cambios hechos al prompt o a la rúbrica.

- **El juez no es determinista con temperatura 0.** En `missing_data`, `insufficient_evidence` y `unmet_constraint` recibió la misma entrada en las 8 repeticiones. Aun así, `unmet_constraint` sacó `yes` 4 veces y `no` 4 veces en `right_action`, e `insufficient_evidence` sacó un `yes` contra siete `no` en `relevant_evidence`. En `typical_case`, la misma respuesta final con la misma evidencia pasó en la repetición 1 y no pasó en la 2. Un veredicto suelto no alcanza: por eso el juez recorre todas las repeticiones y el reporte cuenta los veredictos de cada caso.
- **Sesgo en `right_action`, confirmado.** El juez marca `no` cuando el agente pide talle y presupuesto (`missing_data`) y cuando declara falta de evidencia (`insufficient_evidence`), en 8 de 8, mientras que la persona marca `yes`. El juez no sabe que el talle y el presupuesto son datos obligatorios para consultar el stock, y toma «nada cubre el pedido» como «no hay nada recuperado». Es el mismo sesgo de dos de los cinco desacuerdos de la calibración (`missing_asks_size` y `evidence_declared_missing`). Una rúbrica que diga qué datos son obligatorios y que la evidencia tiene que cubrir el evento podría corregirlo, con `VERSION` nueva y otra calibración. Para el informe, este criterio se lee junto a `checks.decisions`, que es determinista.
- **Razones con errores de cuenta.** En `unmet_constraint` los `no` se apoyan en afirmaciones que el stock desmiente. En la repetición 7 la razón incluso se pregunta a sí misma si $198.500 entra en $120.000. La razón importa tanto como el veredicto.
- **Los otros desacuerdos de la calibración.** En `explains_fit` hay dos (`evidence_made_up` y `constraint_recommends_anyway`): el juez reprueba porque la adecuación no vale, cuando la rúbrica solo pide que la respuesta vincule el conjunto con el evento, y lo que no vale ya lo cubre `grounded_answer`. En `separates_own_garments` hay uno (`typical_own_garments_mixed`): el juez no vio la mezcla que marca la etiqueta.
