# Revisión manual del juez

El enunciado exige, si se usa un LLM como evaluador, informar el modelo y el prompt o la rúbrica, y **revisar manualmente al menos una evaluación**. Este archivo es ese registro.

Estado: **pendiente de revisión humana** (#48). El 2026-12-01 el juez se calibró (tabla de abajo, etiquetas sin firmar) y juzgó la repetición 1 del piloto `main-groq-pilot-20261201` con `gpt-6-luna`. Falta cotejar al menos una evaluación con una persona. La corrida offline de la v2 sirve de base para la valoración preliminar.

```bash
python -m eval.judge.run_judge --check              # configuración: AGENT_MODEL vs. JUDGE_MODEL, y si hay JUDGE_API_KEY
python -m eval.judge.run_judge --calibrate          # -> eval/results/judge/calibration-<fecha>.json
python -m eval.judge.run_judge --run-id v2-groq     # -> eval/results/v2-groq/judge.md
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
| 2026-12-01 | `gpt-6-luna` | 10 | 1,0 / 1,0 / 0,8 / 0,8 / 0,9 | 5, sin revisar |

## Evaluaciones revisadas a mano

### Valoración preliminar del caso típico

Corrida [v2-offline](../results/v2-offline/report.md), primera repetición, último turno de `typical_case`. Codex contrastó la respuesta con los mensajes, las fuentes y las herramientas de esa traza. El cotejo con el juez y la revisión de un integrante del grupo siguen pendientes.

| Criterio | Valoración preliminar | Evidencia |
| --- | --- | --- |
| Evidencia pertinente | Sí | GUIA-07 cubre la ocasión, GUIA-03 las telas de verano y GUIA-12 la combinación con pantalón negro. Las fichas y las llamadas a `check_stock` cubren las prendas y sus talles. |
| Respuesta fundamentada | Sí | Las consultas respaldan SAC-0388 talle 50, CAM-1102 talle M y la alternativa con SAC-0451. El total principal de $253.400 coincide con la suma. La consulta de SAC-0417 confirma stock cero en talle 50. |
| Acción adecuada | Sí | La respuesta recomienda una combinación disponible que queda por debajo del presupuesto de $280.000. |
| Explica la adecuación | Sí | Vincula el saco oscuro y la camisa clara con el casamiento de noche, la tela tropical con el verano y el azul marino con el pantalón negro. |
| Distingue las prendas propias | Sí | Identifica el pantalón negro y los Oxford como prendas que el cliente ya tiene y lista el saco y la camisa como productos del catálogo. |

Una fila por evaluación revisada. "Coincide" compara el veredicto del juez con el de la persona, criterio por criterio.

| Fecha | Revisor | Corrida (`run_id`) | Caso | Criterio | Juez | Persona | Coincide | Nota |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| | | | | | | | | |

## Hallazgos

Qué se aprendió de los desacuerdos: criterios ambiguos, sesgos del juez (verbosidad, posición), cambios hechos al prompt o a la rúbrica.

- Sesgo de `gpt-6-luna` en `right_action` (sin revisión humana todavía): marca `no` cuando el agente pide el talle (`missing_data`) o declina por falta de evidencia (`insufficient_evidence`), que es lo que pide la rúbrica. Aparece en sus dos desacuerdos de `right_action` en la calibración y en el piloto (ADR-0011).
