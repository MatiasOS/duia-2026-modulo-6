# ADR-0011 · RAGAS y DeepEval obligatorios, con un juez compatible con OpenAI

**Estado:** Aceptada (acota a ADR-0006)

## Contexto

ADR-0001 buscaba un hallazgo comparativo entre frameworks: calcular cada métrica semántica con RAGAS, DeepEval y un juez propio. ADR-0006 lo postergó porque el modelo juez no estaba elegido. Ya lo está: el juez corrió sobre el piloto `main-groq-pilot-20261201`.

Tres razones piden retomarlo:

- La clase 5 lee las métricas por etapa: context precision y recall miran al retriever, faithfulness al generador y answer relevancy a la respuesta. Hoy el retriever se mide solo por ids, y en 3 de los 5 casos.
- El enunciado pide indicar qué función cumple cada framework.
- El hallazgo comparativo de ADR-0001 sigue sin existir.

El obstáculo es la cuota. El plan gratuito de Groq para `openai/gpt-oss-20b` da 8K tokens por minuto y 200K por día, y una corrida del juez, RAGAS y DeepEval se estima en unos 300K tokens: no entra ni en un día.

## Decisión

**1. RAGAS y DeepEval son obligatorios**, junto al juez propio y con el mismo cliente y el mismo modelo. Reemplaza la decisión 4 de ADR-0006. Las decisiones 1 a 3 de ADR-0006 siguen vigentes.

**2. El juez usa un cliente compatible con OpenAI.** Se configura con `JUDGE_BASE_URL` (vacío es OpenAI), `JUDGE_API_KEY` y `JUDGE_MODEL`. El default es `gpt-4.1-mini`, que acepta temperatura 0 y JSON schema. Groq (`https://api.groq.com/openai/v1`) y DeepSeek (`https://api.deepseek.com`) se eligen cambiando esas variables, sin tocar código. `check_independence` sigue rechazando la familia del agente, y el agente no cambia.

**3. Matriz de métricas.**

| Métrica | RAGAS | DeepEval | Propio |
| --- | --- | --- | --- |
| `faithfulness` | sí | sí | `grounded_answer` del juez (yes=1, no=0, na queda n/a) |
| `answer_relevancy` | sí | sí | no |
| `context_precision` | sí | sí | precisión por ids (`retrieval_metrics`) |
| `context_recall` | sí | sí | recall por ids (`retrieval_metrics`) |
| `tool_correctness` | no | sí | `checks.expected_tools` |

Función de cada uno: RAGAS mide al retriever (`context_precision`, `context_recall`) y al generador (`faithfulness`, `answer_relevancy`). DeepEval mide lo mismo y además el uso de herramientas (`tool_correctness`). El juez propio sigue a cargo de la prosa (`explains_fit`, `separates_own_garments`) y de la acción (`right_action`), que ningún framework cubre. Salen de `METRIC_BACKENDS` `context_relevance`, `answer_correctness` y `task_completion`; el último pediría tracing con `@observe` dentro de `src/`.

**4. Dónde corren.** En `python -m eval.judge.run_judge --run-id X`, sobre la misma repetición (`--repetition`, default 1), en secuencia: el juez, la columna propia (`custom`), RAGAS y DeepEval. Las entradas son las de `ragas_row` y `deepeval_case`: el turno final y, como contextos, `build_evidence` (fichas, guías y resultados de `check_stock`). Una métrica sin entrada queda `n/a`, no 0: `context_precision` y `context_recall` son `n/a` en todos los backends cuando el caso no trae `relevant_contexts`. En `judge.md` el motivo de un `n/a` que viene de un fallo del backend lleva el prefijo `error:`. Un error o un NaN de un backend queda `n/a` con su motivo y no corta la corrida. `judge.json` y `judge.md` se reescriben enteros tras cada etapa. Los puntajes no desaprueban casos y no llevan umbrales. `python3 eval/run_benchmark.py` no cambia: sigue offline, no importa ninguno de los dos frameworks y su exit code no depende de estas métricas (el exit code 1 de `run_judge` es otra cosa).

**5. Telemetría apagada desde el código.** `eval/metrics/frameworks.py` fija `DEEPEVAL_TELEMETRY_OPT_OUT` y `RAGAS_DO_NOT_TRACK` antes de importarlos. Nada se sube a Confident AI y no se usa `deepeval login`.

## Consecuencias

- **Costo.** `gpt-4.1-mini` cuesta USD 0,40 por millón de tokens de entrada y USD 1,60 por millón de salida (verificado el 2026-12-01 en developers.openai.com). Con unos 300K tokens por corrida, la estimación era de unos USD 0,18. Medido el 2026-12-01 sobre la repetición 1 del piloto `main-groq-pilot-20261201` (5 casos): 147 llamadas, 164.362 tokens de entrada y 22.998 de salida, USD 0,10 en total. Por backend: juez USD 0,005 (5 llamadas), RAGAS USD 0,070 (111 llamadas, 83 de ellas de `context_precision`, una por fuente recuperada) y DeepEval USD 0,027 (31 llamadas). La calibración (10 ejemplos) es aparte.
- **El modelo tiene fecha de baja.** La página del modelo lo marca como *Deprecated*, y la página de deprecaciones de OpenAI fija el cierre de `gpt-4.1-mini-2025-04-14` el 2027-01-14, con `gpt-6-luna` como reemplazo. Plan de salida: configurar `JUDGE_MODEL` con otro modelo de una familia distinta a la del agente que acepte temperatura 0 y JSON schema, repetir `--calibrate` y sumar su precio a `PRICES_PER_MILLION` en `eval/judge/client.py`. Los modelos de razonamiento (clases GPT-5 y GPT-6, como `gpt-6-luna`) rechazan `max_tokens`. El cliente lo envía solo si `JUDGE_MAX_TOKENS` está configurado, así que con esos modelos hay que dejarlo sin configurar. Probado el 2026-12-01 con una llamada: `gpt-6-luna` además rechaza `temperature=0` («Only the default (1) value is supported»), así que no cumple el requisito de temperatura 0 y no sirve de reemplazo directo. Sin precio, el costo se informa en tokens solamente.
- **Dependencias.** `ragas==0.4.4` y `deepeval==4.3.4` suman unos 45 paquetes, y `openai` queda fijado porque `eval/judge/client.py` lo importa. `deepeval` 4.3.4 pide `click<8.4.0`, que limita `huggingface-hub` por debajo de 1.31, así que `requirements.txt` acota `transformers<5.18`. La entrega ahora depende de instalarlos: se pierde la ventaja de ADR-0006 de entregar sin reconciliar dos frameworks.
- **Interpretación.** Con 5 casos solo la diferencia absoluta media entre backends es interpretable; la correlación de Pearson se informa desde 10 casos. Cada número lleva su *n*.
- **Proveedor sin `json_schema`.** Si el proveedor rechaza `response_format: json_schema` (DeepSeek solo acepta `json_object`), las métricas de RAGAS y DeepEval que usan el LLM quedan `n/a` con el mensaje del proveedor; `tool_correctness` de DeepEval no usa LLM y conserva su valor. Los veredictos del juez se escriben igual y `run_judge` sale con 1.
- **Calibración.** Cambiar el modelo del juez obliga a repetir `--calibrate`. Firmar la calibración y la revisión manual siguen en #48, y ahora esa revisión también necesita `JUDGE_API_KEY`.
- El juez y el agente siguen necesitando familias distintas (ADR-0006, ADR-0008).

## Alternativas consideradas

- **Quedarse en el plan gratuito de Groq:** rechazada. La cuota (8K TPM, 200K TPD) no alcanza para unos 300K tokens por corrida.
- **Mantener ADR-0006 (frameworks como extensión):** rechazada. Sin los frameworks no hay hallazgo comparativo, el retriever se mide solo por ids y el enunciado pide indicar qué función cumple cada framework.
- **Umbrales que desaprueben casos:** fuera de alcance. Con 5 casos un umbral no tiene respaldo estadístico; los puntajes se informan y no deciden.
