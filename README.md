# Asistente conversacional para elegir un vestuario

TP grupal · Módulo 6 (Agentes, LLMs y RAG). Tema 2: asistente que combina las
preferencias y prendas del usuario con el catálogo de una tienda, recuperando
productos con RAG y verificando talle/stock/precio contra una base estructurada.

## División de trabajo

- **Implementación (agente)** — Jesús + Agustín, en `src/`. LangChain + LangGraph,
  RAG sobre fichas y guías, consulta de stock.
- **Evaluación (métricas + benchmark)** — en `eval/`. Métricas deterministas
  propias + RAGAS + DeepEval + un juez LLM propio, comparadas entre sí.
- **Informe y evidencias** — en conjunto, al final.

Para contribuir, leé `AGENTS.md` (reglas para agentes) y `CONTRIBUTING.md` (flujo).

## Estructura

```
GLOSSARY.md              vocabulario compartido (dominio + evaluación)
docs/adr/                decisiones de arquitectura (ADRs)
docs/CONTRACT.md         contrato agente ↔ evaluación (el trace)
data/                    seed determinista: catálogo, guías, perfil (JSON)
src/                     implementación del agente (a completar)
eval/
  contract.py            realización en código del contrato (trace)
  mock_assistant.py      agente falso para correr la evaluación sin implementación
  fixtures/casos.json    los 5 casos del benchmark con su resultado esperado
  metrics/deterministic.py   NDCG@k, τ de Kendall, MRR, fairness, checks
  metrics/latency.py     tiempos por etapa (latencia) y agregados
  metrics/backends.py    matriz métrica × framework (stubs RAGAS/DeepEval/juez)
  compare.py             acuerdo entre frameworks (meta-evaluación)
  run_benchmark.py       entrypoint: corre los casos e imprime resultados
requirements.txt         dependencias (sin pin; congelar al entregar)
```

## Cómo correr la evaluación (estado actual)

La evaluación corre sin LLM ni paquetes externos (stdlib puro), contra el mock:

```bash
python3 eval/run_benchmark.py
```

Produce, por caso: entrada, resultado esperado, salida observada y el resultado
de cada check determinista (PASÓ / FALLÓ), más un ejemplo de métrica de ranking.

## Estado del scaffolding

- [x] Contrato (`contract.py` + `CONTRACT.md`)
- [x] Seed determinista (`data/*.json`)
- [x] 5 casos con esperado (`eval/fixtures/casos.json`)
- [x] Checks + métricas deterministas (`metrics/deterministic.py`)
- [x] Métricas de latencia por etapa (`metrics/latency.py`)
- [x] Mock para correr sin la implementación
- [ ] Backends RAGAS / DeepEval / juez LLM (falta el modelo juez, postergado)
- [ ] Implementación real del agente (Jesús + Agustín)

## Cómo conectar la implementación real

1. Implementar el agente en `src/` con la interfaz `run_case(caso) -> CaseTrace`
   (ver `docs/CONTRACT.md`).
2. En `eval/run_benchmark.py`, cambiar `import mock_assistant` por el asistente real.
3. Configurar `JUEZ_MODELO` (un único punto) y completar `metrics/backends.py`.

## Reproducir la validación (al entregar)

El README final debe indicar, desde una copia limpia: versión de Python,
instalación de dependencias, carga de datos + construcción del índice RAG,
cómo iniciar la interfaz para la cátedra, y qué entradas usar para un caso
exitoso (`caso_tipico`) y uno problemático (`restriccion_incumplida`).
