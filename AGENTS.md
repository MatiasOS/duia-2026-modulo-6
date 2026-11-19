# AGENTS.md

Instrucciones para agentes (y personas) que trabajan en este repositorio.
Leé esto entero antes de tocar código.

## Qué es

TP grupal · Diplomatura en IA · Módulo 6 · Tema 2: asistente conversacional que
elige un vestuario combinando las prendas del usuario con el catálogo de una
tienda, usando RAG y verificando talle/stock/precio contra una base estructurada.

## Quién es dueño de qué

- `src/` — implementación del agente (Jesús + Agustín).
- `eval/` — evaluación: métricas + benchmark (el tercero).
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

1. Implementá la interfaz `Assistant`: `nuevo_estado(usuario_id) -> estado` y
   `run_turn(estado, mensaje) -> (estado, Turn)`. La UI y la evaluación manejan
   al agente con esos dos métodos; reproducir un caso es tarea del harness
   (`eval/harness.py`).
2. **Anti-fuga**: la única entrada del agente son el `usuario_id` y los mensajes
   que recibe `run_turn`. `eval/fixtures/` es ground truth del evaluador: código
   de `src/` que lo lea invalida la evaluación.
3. Usá los nombres de etapa canónicos (`ETAPAS_CANONICAS`), en ese orden, para
   `Turn.etapas`: `entender_pedido`, `retrieval`, `perfil`, `stock`, `ranking`,
   `generar_respuesta`.
4. Cada producto recomendado lleva `id`, `talle`, `stock` y `precio` reales, y
   una llamada `consultar_stock(sku, talle)` en el mismo turno que lo respalda.
5. La `decision` fija la forma del turno (`recommendation`, `faltantes`,
   etapas). La tabla está en `docs/CONTRACT.md`, sección Decisión.
6. Un cambio de contrato va en `docs/CONTRACT.md` y `eval/contract.py` a la vez,
   coordinado con la evaluación.
7. Un cambio en `data/*.json` va junto con los esperados de
   `eval/fixtures/casos.json`. `eval/tests/test_fixtures.py` falla si quedan
   desalineados.
8. Los secretos (`.env`, API keys) viven fuera del repo.

## Cómo ejecutar las acciones (pipeline)

Un turno corre las etapas que necesita, en este orden, y cada una emite un
`Etapa` con su duración (usá `time.perf_counter()` alrededor de cada una).
`entender_pedido` y `generar_respuesta` corren siempre.

1. `entender_pedido` (LLM) — extraé evento, estación, talle, presupuesto, color
   y prendas propias. Emití lo entendido hasta ahora, acumulado, en
   `Turn.contexto`: lo que el usuario dijo en un turno anterior sigue valiendo.
2. `retrieval` (RAG) — búsqueda semántica sobre fichas de producto y guías.
   Emití lo recuperado en `retrieved_contexts` y la consulta en
   `consulta_retrieval`.
3. `perfil` — personalización con el historial de `usuario_id`, o popularidad
   (`data/popularidad.json`) si es `None`.
4. `stock` (base estructurada) — llamá `consultar_stock(sku, talle)` y emití
   cada llamada como `ToolCall` con su resultado `{stock, precio}`.
5. `ranking` — emití `Rankings`: tres órdenes (`semantica`, `contexto`,
   `hibrido`) del mismo conjunto de candidatos.
6. `generar_respuesta` (LLM) — elegí la `decision`, escribí la respuesta y
   listá en `citas` las fuentes que usa.

## Cómo verificar

```bash
python3 -m unittest discover -s eval/tests -t .
python3 eval/run_benchmark.py --assistant src.<modulo>:<objeto>
```

- Sin `--assistant` corre contra `eval/mock_assistant.py`.
- Exit code 0 significa que todos los casos aprueban. `conformidad.*` verifica
  el contrato y `checks.*` el caso; un check blando figura como DIFIERE y no
  desaprueba.
- Cada corrida deja traces, resultados y reporte en `eval/results/<run_id>/`.

## Convenciones

- Corré todo desde la raíz del repo e importá el contrato como
  `from eval.contract import ...`.
- Python 3.11; dependencias en `requirements.txt` (sin pin; congelar al entregar).
- Documentación en español; código, identificadores y prompts en inglés.
- Datos de dominio (nombres de productos, textos de guías) en español.
