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
4. Verificá desde la raíz: `python3 -m unittest discover -s eval/tests -t .`,
   `python3 -m unittest discover -s tests -t .` (si tocaste `src/`),
   `ruff check .` (con `pip install -r requirements-dev.txt`) y
   `python3 eval/run_benchmark.py` (con `--assistant` para el agente real).
5. Abrí un **PR**. Describí qué hiciste y qué verificaste.
6. Revisión cruzada: la evaluación revisa que el agente cumpla el contrato; la
   implementación revisa que las métricas no asuman algo que el trace no expone.

## Con Claude Code

El flujo de arriba sigue igual: issue, rama desde `main`, verificación y PR.
Con Claude Code, los issues salen de `/mattpocock-skills:to-spec` y
`/mattpocock-skills:to-tickets`, y cada ticket se implementa con
`/superpowers:using-superpowers implement #<n>` en la rama `issue-<n>-<slug>`.
Setup por clon, comandos y limitaciones: `docs/claude-code.md`. Reglas para
agentes: `CLAUDE.md` y `docs/workflow.md`.

## Definición de hecho (definition of done)

- Código contra el contrato (`docs/CONTRACT.md` / `eval/contract.py`).
- Los tests de `eval/tests/` y de `tests/` pasan y el benchmark termina con exit code 0.
- Si cambió `data/` o `eval/fixtures/cases.json`, los esperados están actualizados.
- Lo que el código explica está en docstrings, sin comentarios `#` salvo
  directivas (`AGENTS.md`, regla 10), y `ruff check .` pasa.
- Sin secretos ni archivos temporales commiteados.

## Cómo agregar un caso de evaluación

- Agregalo en `eval/fixtures/cases.json` con `id`, `title`, `type`, `input`
  (`user_id` y `messages`), `context` y `expected`. Los campos de `expected`
  están en `docs/CONTRACT.md`.
- Todo lo que afirme `context` tiene que estar dicho en `messages`.
- El `expected` se escribe a mano (nunca lo calcula el agente — ver ADR-0003).
  `eval/tests/test_fixtures.py` lo cruza contra el oráculo y el seed.

## Cómo agregar una métrica

- Invariante del contrato → `eval/metrics/conformance.py`.
- Check por caso o métrica de ranking → `eval/metrics/deterministic.py`.
- Latencia → `eval/metrics/latency.py`.
- Criterio del juez → `eval/judge/rubric.md` y `eval/judge/prompt.md`, con un
  ejemplo que pase y uno que falle en `calibration.json`; subí `VERSION`.
- Toda métrica nueva lleva su test en `eval/tests/`.

## Qué NO hacer

- No leas `eval/fixtures/` desde `src/` (anti-fuga de ground truth).
- No reinventes el contrato; si algo no encaja, abrí un Issue y coordinalo.
- No commitees `.env`, claves, ni archivos generados.
- No escribas comentarios `#` ni dejes código comentado: lo que explica va en un docstring.
