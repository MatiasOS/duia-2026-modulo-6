# AGENTS.md

Instrucciones para agentes (y personas) que trabajan en este repositorio.
Leé esto entero antes de tocar código.

## Qué es

TP grupal · Diplomatura en IA · Módulo 6 · Tema 2: asistente conversacional que
elige un vestuario combinando las prendas del usuario con el catálogo de una
tienda, usando RAG y verificando talle/stock/precio contra una base estructurada.

## Quién es dueño de qué

- `src/agent/`, `src/api/`, `src/ui/`, `run.py` — el chatbot: agente, API y página (Agustín).
- `src/rag/`, `src/infra/` — RAG y almacenamiento (Jesús).
- `eval/` — evaluación: métricas, benchmark y juez (Matías).
- `data/` — seed determinista compartido (transversal).
- `docs/` — glosario, ADRs, contrato (transversal).

## Fuentes de verdad (leé antes de decidir)

- `docs/CONTRACT.md` — el contrato (interfaz, caso, trace, decisiones,
  invariantes). Es la ley.
- `eval/contract.py` — la realización en código: dataclasses, `Assistant`
  (Protocol) y los vocabularios cerrados.
- `eval/mock_assistant.py` — un asistente que cumple el contrato de punta a
  punta; miralo para ver la forma de un `Turn` correcto.
- `GLOSSARY.md` — el vocabulario compartido.
- `docs/adr/` — las decisiones ya tomadas.
- `docs/TRAZABILIDAD.md` — qué pide el enunciado, qué lo verifica y quién lo hace.

## Reglas duras (no negociables)

1. Implementá la interfaz `Assistant`: `new_state(user_id) -> state` y
   `run_turn(state, message) -> (state, Turn)`. La UI y la evaluación manejan
   al agente con esos dos métodos; reproducir un caso es tarea del harness
   (`eval/harness.py`).
2. **Anti-fuga**: la única entrada del agente son el `user_id` y los mensajes
   que recibe `run_turn`. `eval/fixtures/` es ground truth del evaluador: código
   de `src/` que lo lea invalida la evaluación.
3. Usá los nombres de etapa canónicos (`CANONICAL_STAGES`), en ese orden, para
   `Turn.stages`: `understand_request`, `retrieval`, `profile`, `stock`,
   `ranking`, `generate_response`.
4. Cada producto recomendado lleva `id`, `size`, `stock` y `price` reales, y
   una llamada `check_stock(sku, size)` en el mismo turno que lo respalda.
5. La `decision` fija la forma del turno (`recommendation`, `missing`,
   etapas). La tabla está en `docs/CONTRACT.md`, sección Decisión.
6. Un cambio de contrato va en `docs/CONTRACT.md` y `eval/contract.py` a la vez,
   coordinado con la evaluación.
7. Un cambio en `data/*.json` va junto con los esperados de
   `eval/fixtures/cases.json`. `eval/tests/test_fixtures.py` falla si quedan
   desalineados.
8. Los secretos (`.env`, API keys) viven fuera del repo.
9. **El código se escribe en inglés**: identificadores, nombres de archivos de
   código y de datos, claves y valores de vocabulario de los JSON,
   docstrings, prompts y todo texto que emite el código (errores, consola,
   reporte). En español va solo el contenido para quien lee: la documentación
   (`*.md`), las respuestas del asistente y los datos de dominio (nombres de
   productos, textos de guías, mensajes de los casos).
   `eval/tests/test_code_language.py` falla ante un identificador en español.
   Excepción: `PROTOTYPE-vestuario-fiesta-ui.standalone.html` queda como está.
   También quedan en inglés `CLAUDE.md`, `docs/workflow.md`,
   `docs/claude-code.md`, `docs/agents/` y `.claude/skills/`: vienen de
   skills-template y se sincronizan con él.
10. **Solo docstrings.** Lo que el código necesita explicar va en un docstring:
    de módulo, de clase, de función o de atributo (un string en la línea
    siguiente a la constante o al campo). Antes de explicar, probá con un nombre
    más claro. Un `#` se usa solo en directivas para herramientas (`# noqa: …`,
    `# pragma: no cover`, `# type: …`, `# pyright: …`) y en el shebang.
    `ruff check .` marca el código comentado; la revisión controla el resto.
    Dos cuidados: el docstring de clase de un modelo Pydantic que va a
    `with_structured_output` es parte del prompt del LLM; y en las páginas de
    Streamlit (`src/ui/app.py`, `src/ui/pages/`) un string suelto que no es el
    primero de un módulo o de una función se muestra en pantalla, así que ahí lo
    explicado va al docstring del módulo o de la función.

## Cómo ejecutar las acciones (pipeline)

Un turno corre las etapas que necesita, en este orden, y cada una emite un
`Stage` con su duración (usá `time.perf_counter()` alrededor de cada una).
`understand_request` y `generate_response` corren siempre.

1. `understand_request` (LLM) — extraé evento, estación, talle, presupuesto,
   color y prendas propias. Emití lo entendido hasta ahora, acumulado, en
   `Turn.context`: lo que el usuario dijo en un turno anterior sigue valiendo.
2. `retrieval` (RAG) — búsqueda semántica sobre fichas de producto y guías.
   Emití lo recuperado en `retrieved_contexts` y la consulta en
   `retrieval_query`.
3. `profile` — personalización con el historial de `user_id`, o popularidad
   (`data/popularity.json`) si es `None`.
4. `stock` (base estructurada) — llamá `check_stock(sku, size)` y emití cada
   llamada como `ToolCall` con su resultado `{stock, price}`.
5. `ranking` — emití `Rankings`: tres órdenes (`semantic`, `context`,
   `hybrid`) del mismo conjunto de candidatos.
6. `generate_response` (LLM) — elegí la `decision`, escribí la respuesta y
   listá en `citations` las fuentes que usa.

## Cómo verificar

```bash
python3 -m unittest discover -s eval/tests -t .
python3 -m unittest discover -s tests -t .
ruff check .                                     # pip install -r requirements-dev.txt
python3 eval/run_benchmark.py --assistant src.agent:OutfitAssistant
python3 run.py                                   # storage + API (:8000) + página (:8501)
```

El agente usa el LLM si hay `GROQ_API_KEY` (`AGENT_LLM=auto|on|off`). El modelo del agente (`AGENT_MODEL`) y el del juez (`JUDGE_MODEL`) se configuran por separado y tienen que ser de familias distintas.

- `eval/tests/` prueba la evaluación; `tests/` prueba `src/` (misma estructura que `src/`).

- Sin `--assistant` corre contra `eval/mock_assistant.py`.
- Exit code 0 significa que todos los casos aprueban. `conformance.*` verifica
  el contrato y `checks.*` el caso; un check blando figura como DIFFERS y no
  desaprueba.
- Cada corrida deja traces, resultados y reporte en `eval/results/<run_id>/`.

## Convenciones

- Corré todo desde la raíz del repo e importá el contrato como
  `from eval.contract import ...`.
- Python 3.11 (`.python-version`); dependencias con versión fija en `requirements.txt`.
