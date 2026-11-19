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
4. Verificá desde la raíz: `python3 -m unittest discover -s eval/tests -t .` y
   `python3 eval/run_benchmark.py` (con `--assistant` para el agente real).
5. Abrí un **PR**. Describí qué hiciste y qué verificaste.
6. Revisión cruzada: la evaluación revisa que el agente cumpla el contrato; la
   implementación revisa que las métricas no asuman algo que el trace no expone.

## Definición de hecho (definition of done)

- Código contra el contrato (`docs/CONTRACT.md` / `eval/contract.py`).
- Los tests de `eval/tests/` pasan y el benchmark termina con exit code 0.
- Si cambió `data/` o `eval/fixtures/casos.json`, los esperados están actualizados.
- Sin secretos ni archivos temporales commiteados.

## Cómo agregar un caso de evaluación

- Agregalo en `eval/fixtures/casos.json` con `id`, `titulo`, `tipo`, `entrada`
  (`usuario_id` y `mensajes`), `contexto` y `esperado`. Los campos de `esperado`
  están en `docs/CONTRACT.md`.
- Todo lo que afirme `contexto` tiene que estar dicho en `mensajes`.
- El `esperado` se escribe a mano (nunca lo calcula el agente — ver ADR-0003).
  `eval/tests/test_fixtures.py` lo cruza contra el oráculo y el seed.

## Cómo agregar una métrica

- Invariante del contrato → `eval/metrics/conformance.py`.
- Check por caso o métrica de ranking → `eval/metrics/deterministic.py`.
- Latencia → `eval/metrics/latency.py`.
- Criterio del juez → `eval/judge/rubrica.md` y `eval/judge/prompt.md`, con un
  ejemplo que pase y uno que falle en `calibracion.json`; subí `VERSION`.
- Toda métrica nueva lleva su test en `eval/tests/`.

## Qué NO hacer

- No leas `eval/fixtures/` desde `src/` (anti-fuga de ground truth).
- No reinventes el contrato; si algo no encaja, abrí un Issue y coordinalo.
- No commitees `.env`, claves, ni archivos generados.
