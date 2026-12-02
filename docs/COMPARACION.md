# Comparación de implementaciones y criterio de unificación

Hubo dos implementaciones del chatbot hechas en paralelo sobre el mismo `main` (commit `82a5a11`): `implementacion-claude` e `implementacion-codex`. Esta rama, `implementacion-unificada`, toma la de Claude como base y le suma lo mejor de la de Codex. Medido el 2026-11-23.

## Resultados medidos

| | Claude | Codex | Unificada |
| --- | --- | --- | --- |
| Benchmark sin LLM (5 casos) | 5/5 en 3 de 3 repeticiones | no corre: exige `GROQ_API_KEY` | **5/5 en 3 de 3 repeticiones** |
| Benchmark con LLM de Groq (1 repetición) | no se pudo correr (sin permiso para usar la clave en ese worktree) | **4/5**: en `typical_case` el LLM no registró los zapatos del turno 3 | no se corrió ese día |
| Tests de `src/` | 135 | 107 | **151** |
| Tests de `eval/` | 101 | 96 | 101 |

El 4/5 de Codex con LLM sale de una sola corrida, y sus archivos no están en el repositorio: es una observación, no una tasa. Con el LLM como único lector del pedido, un slot («Estos son los zapatos (Oxford negros, formales)») se perdió, y falló el check duro `context.own_garments`. Ese caso motivó la lectura doble (reglas y LLM, con validación) de la versión unificada.

La versión unificada siguió cambiando después de esta comparación (la revisión de #12 a #47). Sus corridas finales, del 2026-12-02, son [`final-offline`](../eval/results/final-offline/report.md), con 5/5 casos en 3 de 3 repeticiones, y [`final-groq`](../eval/results/final-groq/report.md), con 5/5 casos en 8 de 8 repeticiones. En `final-groq`, `context.own_garments` aprobó las 8 repeticiones de `typical_case`, incluida una en la que falló la llamada al LLM de ese tercer turno y los zapatos los registraron las reglas (`docs/INFORME.md`, hallazgo 4).

## Pros y contras

### Claude

**Pros**

- Orquesta el turno con **LangGraph** (`StateGraph`): las decisiones son aristas condicionales, como recomienda el enunciado.
- Usa **LangChain** con salida estructurada (Pydantic) para leer el pedido, y combina esa lectura con reglas y una validación.
- **LLM opcional**: si falta la clave o falla una llamada, responden las reglas y las plantillas. El turno no se rompe y el benchmark se puede reproducir offline.
- Expone una **API FastAPI con documentación interactiva** (`/docs`), que es una de las opciones que menciona el enunciado.
- **Página explicativa**: muestra contexto, fuentes con score, llamadas a `check_stock`, los tres rankings y las etapas, además de entradas preparadas y una demo por terminal.
- **RAG con guías por faceta**, que corrige que GUIA-12 y GUIA-03 no se recuperaban.
- El juez usa `JUDGE_MODEL` y `AGENT_MODEL` por separado y verifica que sean de familias distintas.
- Documentación completa: informe con diagrama, 4 hallazgos y limitaciones, ADR-0009, `docs/AGENT.md`, trazabilidad.

**Contras**

- Las sesiones viven en memoria: se pierden al reiniciar.
- No entiende "que no sea azul" (color descartado), "mostrame otra opción" ni "si alcanza una camisa" (camisa opcional).
- Si nada es viable con una restricción relajada, no prueba con pares.
- No se validó con el LLM real.

### Codex

**Pros**

- **Persistencia de conversaciones** en SQLite (`storage/conversations.db`), recuperables por la URL (`?chat=`) y protegidas contra turnos simultáneos.
- Entiende el **color descartado**, **otra opción** (no repite lo ya mostrado) y la **camisa opcional**.
- Si una sola restricción no alcanza, **relaja combinaciones** de restricciones.
- Pide a Groq el formato JSON y oculta el razonamiento de Qwen (`reasoning_format: hidden`).
- La página es más limpia (sin menú de Streamlit) y tiene commits ordenados.

**Contras**

- **No usa LangGraph** (el flujo es Python plano) ni salida estructurada de LangChain. Sacó `langchain` y `langgraph` de `requirements.txt`.
- **Exige el LLM**: sin clave no arranca, y el benchmark con LLM dio 4/5.
- Servidor HTTP de la stdlib, **sin documentación interactiva**.
- `insufficient_evidence` decide `no_evidence` para todo evento que no sea casamiento de noche, aunque haya una guía que lo cubra.
- Informe más corto: un solo hallazgo, y la corrida versionada sigue siendo la del mock.
- El juez compara el modelo exacto, no la familia, y usa `GROQ_JUDGE_MODEL`.

## Qué tomó la versión unificada

| Funcionalidad | Origen | Dónde quedó |
| --- | --- | --- |
| LangGraph, LangChain structured output, reglas + validación, LLM opcional | Claude | `src/agent/` |
| FastAPI con `/docs`, página explicativa, entradas preparadas, demo de terminal | Claude | `src/api/`, `src/ui/`, `src/demo.py` |
| Guías por faceta (RAG) | Claude | `src/rag/retriever.py` |
| Juez con `JUDGE_MODEL`/`AGENT_MODEL` y chequeo de familia | Claude + Codex (revisa el modelo registrado en las trazas; leía `GROQ_JUDGE_MODEL` hasta ADR-0011) | `eval/judge/run_judge.py` |
| **Conversaciones persistentes** en SQLite, recuperables por `?chat=` | Codex | `src/api/sessions.py`, `src/ui/app.py` |
| **Color descartado**, **otra opción**, **camisa opcional** | Codex (reimplementados sobre reglas + LLM) | `src/agent/rules.py`, `understanding.py`, `ranking.py` |
| **Relajar pares** de restricciones | Codex | `ranking.blocking_constraint` |
| `Generator.invoke(**options)` y razonamiento oculto para Qwen | Codex | `src/rag/generator.py` |
| Página sin menú de Streamlit | Codex | `run.py`, `src/ui/app.py` |
| **Validador de datos** antes del build (nuevo) | — | `src/infra/validate.py` |

## Qué quedó afuera y por qué

- **El flujo Python plano de Codex.** El enunciado recomienda LangGraph, y el grafo deja la precedencia de decisiones visible y testeable.
- **Que el LLM sea obligatorio.** En la única corrida con LLM, la lectura hecha solo por el LLM perdió un slot. Además, la cátedra tiene que poder probar el sistema sin cuenta de Groq.
- **El servidor HTTP de la stdlib.** FastAPI agrega la documentación interactiva sin costo para la página.
