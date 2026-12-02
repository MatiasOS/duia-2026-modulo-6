# ADR-0009 · Orquestación del agente con LangGraph: decisiones en el grafo, LLM para leer y explicar

**Estado:** Propuesta (pendiente de acuerdo del equipo)

## Contexto

Faltaba el agente: lo que toma los mensajes, mantiene el contexto y decide qué hacer en cada turno. El contrato (`docs/CONTRACT.md`) fija la interfaz (`new_state` / `run_turn`), las seis etapas canónicas y cuatro decisiones con una precedencia (ADR-0005: `no_evidence` > `clarify` > `ask_change` > `recommend`). El enunciado recomienda LangChain para el LLM, las herramientas y el recuperador; LangGraph para el flujo y el estado; y DeepAgents cuando corresponda. Pide justificar cualquier alternativa.

El benchmark verifica con checks duros cosas que un LLM puede variar entre corridas: los 6 slots del contexto, la decisión de cada turno, que cada producto tenga una llamada a `check_stock` que lo respalde y que se citen ciertas guías. En la medición del RAG (`docs/RAG.md`), Groq a temperatura 0 no repite el texto.

## Decisión

**1. El turno es un `StateGraph` de LangGraph** (`src/agent/graph.py`). Cada etapa canónica es un nodo cronometrado. Las decisiones del agente son **aristas condicionales**:

- después de `understand_request`, si todavía no se sabe el evento → `generate_response` con `clarify`;
- después de `retrieval`, si el evento no tiene evidencia → `no_evidence`; si falta el talle del saco → `clarify`;
- si no, `profile` → `stock` → `ranking`, y el ranking decide `recommend` o `ask_change`.

La precedencia de ADR-0005 queda escrita en el grafo y no depende del modelo.

**2. El LLM lee y explica; no decide ni pone números.** Con `GROQ_API_KEY`, el modelo del agente (Groq, ADR-0008) cumple dos funciones a través de LangChain:

- en `understand_request`, completa un esquema tipado con `with_structured_output` (Pydantic) a partir del mensaje. Se combina con una lectura por reglas (`src/agent/rules.py`) y el resultado se **valida**: vocabularios cerrados, una temporada solo si el mensaje nombra la estación o el mes, talles con forma de talle. Las reglas ganan en los formatos que leen exacto (talle, `$280.000`, mes) y el LLM completa lo que ellas no leen ("boda nocturna", "uso el cincuenta", "250 lucas");
- en `generate_response`, escribe la explicación de por qué el conjunto combina (`Generator.answer_with_context`, citando las guías).

Los IDs, talles, stock, precios, total y prendas propias de la respuesta los escribe el código a partir de `check_stock` y de la base (`src/agent/replies.py`). Un error del modelo no puede cambiar un precio que lee el usuario.

**3. El LLM es opcional (`AGENT_LLM=auto|on|off`).** Sin clave, o si una llamada falla (por ejemplo un 429), responden las reglas y las plantillas. El turno no se rompe, y el error queda en `Turn.usage` (`llm_errors`) y en el panel de la página. El benchmark se puede reproducir offline y la cátedra puede probar el flujo sin una cuenta de Groq.

**4. El estado de la conversación es el estado opaco del contrato**: un dict con el contexto acumulado, las descripciones de las prendas propias, el texto del evento y si quedó pendiente la pregunta "¿de día o de noche?". El grafo corre un turno; `run_turn` recibe y devuelve el estado. La API guarda una sesión por conversación en memoria.

**5. Sin DeepAgents.** DeepAgents aporta planificación con lista de tareas, sistema de archivos virtual y subagentes. Sirve para tareas largas y abiertas como las de `content-builder-agent` o `text-to-sql-agent` (Clase 6). Este flujo es corto, sus etapas son fijas y el contrato exige su orden. Un agente que planifica podría saltarse `check_stock` o cambiar la precedencia, y la evaluación lo penaliza con un check duro. Tampoco se usa un agente ReAct con *tool calling* libre, por la misma razón.

## Alternativas consideradas

- **Agente ReAct (`create_agent`) con `check_stock` y `search` como tools.** Es más "agéntico", pero el orden de las llamadas y la decisión quedan en manos del modelo: los checks duros fallarían de forma intermitente y no habría forma de explicarlo.
- **Todo por reglas (como `eval/mock_assistant.py`).** Es determinista, pero no entiende paráfrasis ni explica en lenguaje natural, y no muestra el uso de LLM que pide el TP.
- **Checkpointer de LangGraph (`MemorySaver`/`SqliteSaver`) para el estado.** Duplicaría el estado que el contrato ya le da a `run_turn`. Queda como extensión, junto con la persistencia NoSQL.

## Consecuencias

- El benchmark pasa 5/5 casos en 3 de 3 repeticiones sin LLM (`eval/results/final-offline/`) y en 8 de 8 con Groq (`eval/results/final-groq/`). Con el LLM, el texto de la explicación varía, pero en `final-groq` la decisión, los productos y el total fueron los mismos en las 8 repeticiones.
- Que el LLM sea opcional también protege la corrida: en `final-groq`, 5 de 72 turnos perdieron la llamada de `understand_request` y respondieron con reglas, sin desaprobar ningún check. Esos turnos quedan contados en `llm_error_turns`, porque no midieron al LLM.
- La lectura por reglas tiene un vocabulario finito; lo que no cubre lo completa el LLM, y sin LLM queda sin leer (se nota en los "datos que faltan").
- Un evento que el contrato no modela (`other`) con evidencia, como una entrevista, se resuelve por la ocasión que nombra el usuario (`office`): se recomiendan las prendas que la declaran en `occasions` (ADR-0010). El seed del benchmark solo declara `night_wedding`, así que ahí termina en `ask_change` por ocasión (`data/README.md`).
