# Cómo contribuir

## Reparto

- Implementación (`src/`): Jesús + Agustín.
- Evaluación (`eval/`): el tercero.
- Informe y evidencias: en conjunto, al final.

## Flujo de trabajo

1. Abrí un **Issue** en GitHub describiendo el trabajo (es la "request surface").
2. Creá una rama desde `main` con nombre corto (ej. `feat/stock-query`,
   `eval/metricas-ragas`).
3. Implementá en tu parte (`src/` o `eval/`) sin tocar la del otro salvo coordinación.
4. Verificá: `python3 eval/run_benchmark.py` (y tus tests si los tenés).
5. Abrí un **PR**. Describí qué hiciste y qué verificaste.
6. Revisión cruzada: la evaluación revisa que el agente cumpla el contrato; la
   implementación revisa que las métricas no asuman algo que el trace no expone.

## Definición de hecho (definition of done)

- Código contra el contrato (`docs/CONTRACT.md` / `eval/contract.py`).
- Corre sin errores y los checks deterministas pasan donde corresponde.
- Si cambió `data/` o `eval/fixtures/casos.json`, los esperados están actualizados.
- Sin secretos ni archivos temporales commiteados.

## Cómo agregar un caso de evaluación

- Agregalo en `eval/fixtures/casos.json` con `id`, `titulo`, `tipo`, `entrada`,
  `contexto` y `esperado`.
- El `esperado` se escribe a mano (nunca lo calcula el agente — ver ADR-0003).

## Cómo agregar una métrica

- Determinista → `eval/metrics/deterministic.py` o `eval/metrics/latency.py`.
- LLM-as-a-judge → registrala en `eval/metrics/backends.py` (`METRIC_BACKENDS`)
  e implementá el backend (`ragas`/`deepeval`/`custom`) cuando esté el modelo juez.

## Qué NO hacer

- No leas `contexto` ni `esperado` desde `src/` (anti-fuga de ground truth).
- No reinventes el contrato; si algo no encaja, abrí un Issue y coordinalo.
- No commitees `.env`, claves, ni archivos generados.
