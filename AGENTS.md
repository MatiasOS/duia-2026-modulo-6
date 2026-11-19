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

- `docs/CONTRACT.md` — el contrato (interfaz + trace). Es la ley.
- `eval/contract.py` — la realización en código: dataclasses, `Assistant` (Protocol)
  y `ETAPAS_CANONICAS`.
- `GLOSSARY.md` — el vocabulario compartido.
- `docs/adr/` — las decisiones ya tomadas.

## Reglas duras (no negociables)

1. Implementá la interfaz `Assistant`: `run_case(caso) -> CaseTrace` y
   `run_turn(estado, mensaje) -> (estado, Turn)`. La evaluación consume el trace,
   nunca la UI.
2. **Anti-fuga**: en `run_case`, leé SOLO `caso["entrada"]`. Prohibido leer
   `caso["contexto"]` o `caso["esperado"]`: son ground truth del evaluador;
   leerlos invalida la evaluación.
3. Usá los nombres de etapa canónicos (`ETAPAS_CANONICAS`) para `Turn.etapas`:
   `entender_pedido`, `retrieval`, `perfil`, `stock`, `ranking`, `generar_respuesta`.
4. Cada producto recomendado debe llevar `id`, `talle`, `stock` y `precio` reales
   (verificados contra `data/catalogo.json` o la base de stock).
5. No cambies el contrato sin actualizar `docs/CONTRACT.md` + `eval/contract.py`
   y coordinar con la evaluación.
6. No modifiques `data/*.json` ni `eval/fixtures/casos.json` sin actualizar los
   esperados en `casos.json`.
7. No commitees secretos: `.env` y API keys van fuera del repo.

## Cómo ejecutar las acciones (pipeline)

Cada turno del asistente sigue estas etapas, en orden, y cada una emite un
`Etapa` con su duración (usá `time.perf_counter()` alrededor de cada una):

1. `entender_pedido` (LLM) — extraé evento, talle, presupuesto, color y prendas
   propias del mensaje. Actualizá el contexto si el usuario cambia algo.
2. `retrieval` (RAG) — búsqueda semántica sobre fichas de producto y guías.
   Emití lo recuperado en `retrieved_contexts` (con `id`, `tipo`, `texto`).
3. `perfil` — personalización con historial del usuario, o popularidad si es nuevo.
4. `stock` (base estructurada) — consultá talle/stock/precio. Emití la llamada
   como `ToolCall` (`nombre="consultar_stock"`, `argumentos`, `resultado`).
5. `ranking` — combiná puntajes en el orden híbrido. Emití `Rankings`
   (`semantica`, `contexto`, `hibrido`).
6. `generar_respuesta` (LLM) — la respuesta final. Si recomendás, completá
   `Recommendation`; si no hay combinación viable, identificá la restricción y
   preguntá qué cambio acepta (`decision="preguntar"`).

## Cómo verificar

```bash
python3 eval/run_benchmark.py
```

- Corre contra `eval/mock_assistant.py` por ahora. Para probar el agente real,
  cambiá `import mock_assistant` por tu módulo en `eval/run_benchmark.py`.
- Los checks deterministas deben dar PASÓ en `caso_tipico`,
  `restriccion_incumplida` y `cambio_preferencia`.

## Convenciones

- Python 3.11; dependencias en `requirements.txt` (sin pin; congelar al entregar).
- Documentación en español; código, identificadores y prompts en inglés.
- Datos de dominio (nombres de productos, textos de guías) en español.
