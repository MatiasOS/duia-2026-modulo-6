# Asistente conversacional para elegir un vestuario

TP grupal · Módulo 6 (Agentes, LLMs y RAG). Tema 2: asistente que combina las
preferencias y prendas del usuario con el catálogo de una tienda, recuperando
productos con RAG y verificando talle/stock/precio contra una base estructurada.

## División de trabajo

- **Implementación (agente)** — Jesús + Agustín, en `src/`. LangChain + LangGraph,
  RAG sobre fichas y guías, consulta de stock.
- **Evaluación (métricas + benchmark)** — en `eval/`. Checks deterministas
  propios y un juez LLM propio; RAGAS y DeepEval como extensión (ADR-0006).
- **Informe y evidencias** — en conjunto, al final.

Para contribuir, leé `AGENTS.md` (reglas para agentes) y `CONTRIBUTING.md` (flujo).
Qué pide el enunciado, qué lo verifica y qué falta: `docs/TRAZABILIDAD.md`.

## Estructura

```text
GLOSSARY.md              vocabulario compartido (dominio + evaluación)
docs/CONTRACT.md         contrato agente ↔ evaluación (interfaz, caso, trace)
docs/TRAZABILIDAD.md     requisito del enunciado → check → evidencia → dueño
docs/adr/                decisiones de arquitectura (ADRs)
data/                    seed determinista: catálogo, guías, perfiles, popularidad
src/                     implementación del agente (a completar)
eval/
  contract.py            realización en código del contrato
  harness.py             reproduce un caso turno a turno contra un asistente
  seed.py                carga data/
  oracle.py              viabilidad desde el seed + contexto de referencia
  fixtures/casos.json    los 5 casos del benchmark con su resultado esperado
  metrics/conformance.py invariantes del contrato (sin ground truth)
  metrics/deterministic.py   checks por caso, NDCG, τ de Kendall, MRR, fairness
  metrics/latency.py     tiempos por etapa y por turno
  metrics/backends.py    entradas para RAGAS / DeepEval (extensión)
  judge/                 juez LLM: rúbrica, prompt, calibración, revisión manual
  compare.py             acuerdo entre backends (extensión)
  mock_assistant.py      asistente determinista que cumple el contrato
  mock_adversario.py     asistente incorrecto que el benchmark debe desaprobar
  run_benchmark.py       entrypoint: corre, persiste y evalúa
  tests/                 tests de la propia evaluación
requirements.txt         dependencias (sin pin; congelar al entregar)
```

## Cómo correr la evaluación

La evaluación corre sin LLM ni paquetes externos (stdlib puro). Desde la raíz:

```bash
python3 -m unittest discover -s eval/tests -t .   # la evaluación se prueba a sí misma
python3 eval/run_benchmark.py                     # benchmark contra el mock
```

El benchmark registra, por caso, la entrada, el resultado esperado, la salida
observada y el resultado de cada check, y los deja en `eval/results/<run_id>/`
(`traces.json`, `resultados.json`, `reporte.md`). Termina con exit code 0 solo
si todos los casos aprueban.

```bash
python3 eval/run_benchmark.py --assistant eval.mock_adversario:assistant   # debe desaprobar
python3 eval/run_benchmark.py --repeticiones 3 --run-id entrega            # evidencia para el informe
```

`eval/results/` está fuera de git salvo `eval/results/entrega/`, que es la
corrida que acompaña al informe.

## Estado

- [x] Contrato revisión 2 (`contract.py` + `CONTRACT.md`), propuesto a implementación
- [x] Seed determinista (`data/*.json`)
- [x] 5 casos resolubles desde los mensajes, con esperado por turno
- [x] Conformidad con el contrato y checks por caso
- [x] Métricas de retrieval, ranking, fairness por talle y latencia
- [x] Mock que cumple el contrato y mock adversario
- [x] Juez LLM: rúbrica, prompt y set de calibración en borrador
- [ ] Elegir el modelo juez, revisar las etiquetas de calibración y registrar la revisión manual
- [ ] Implementación real del agente (Jesús + Agustín)
- [ ] Acceso para la cátedra, informe y entregables de `docs/TRAZABILIDAD.md`

## Cómo conectar la implementación real

1. Implementar `Assistant` en `src/`: `nuevo_estado(usuario_id)` y
   `run_turn(estado, mensaje)` (ver `docs/CONTRACT.md`).
2. Correr `python3 eval/run_benchmark.py --assistant src.<modulo>:<objeto>`.
3. Para el juez, pasar el modelo elegido como función a `eval/judge/juez.py`
   (`juzgar`, `calibrar`).

## Reproducir la validación (al entregar)

El README final debe indicar, desde una copia limpia: versión de Python,
instalación de dependencias, carga de datos + construcción del índice RAG,
cómo iniciar la interfaz para la cátedra, y qué entradas usar para un caso
exitoso (`caso_tipico`) y uno problemático (`restriccion_incumplida`).
