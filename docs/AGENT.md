# El agente

Código en `src/agent/`, tests en `tests/agent/`. La decisión de diseño está en `docs/adr/0009-orquestacion-del-agente-con-langgraph.md`. Este documento explica cómo funciona y dónde tocar.

## Uso

```python
from src.agent import OutfitAssistant

assistant = OutfitAssistant()              # abre storage/ (python -m src.infra.build) y, si hay clave, Groq
state = assistant.new_state("U-2041")      # o None para un usuario nuevo
state, turn = assistant.run_turn(state, "Tengo un casamiento a la noche en enero...")
turn.decision, turn.response, turn.recommendation, turn.citations
assistant.describe()                       # LLM, modelo, versión del prompt, embeddings
```

Lo usan, sin cambios, el benchmark (`--assistant src.agent:OutfitAssistant`), la API (`src/api/server.py`) y la demo de terminal (`src/demo.py`).

## Módulos

| Módulo | Qué hace |
| --- | --- |
| `assistant.py` | `OutfitAssistant`: `new_state`, `run_turn` y `describe`. Decide si hay LLM (`AGENT_LLM`) y guarda en el estado lo acumulado |
| `graph.py` | El `StateGraph`: seis nodos cronometrados (las etapas canónicas) y las aristas condicionales con las decisiones |
| `rules.py` | Lectura por patrones de un mensaje: evento, temporada (mes del hemisferio sur), talles, presupuesto, color y prendas propias con su descripción |
| `understanding.py` | Lectura con el LLM (`with_structured_output`), validación, combinación con las reglas y acumulación sobre el contexto anterior |
| `ranking.py` | Restricciones por candidato, puntaje híbrido, los tres órdenes, la combinación y la restricción bloqueante |
| `replies.py` | Las respuestas en español: aclarar, sin evidencia, pedir un cambio y la recomendación verificable |

## Un turno

1. **`understand_request`.** `rules.read` y, si hay LLM, `LLMReader.read` leen el mensaje. `validate` descarta lo que no cumple los vocabularios cerrados o lo que el mensaje no dice (una temporada sin estación ni mes). `combine` junta las dos lecturas: las reglas ganan en talle, presupuesto, temporada y color; el LLM gana en el evento y en la descripción de las prendas. `apply` acumula sobre el contexto anterior. Un casamiento sin hora queda pendiente y se completa cuando el usuario dice "de noche".
2. **`retrieval`.** `Retriever.retrieve` trae 8 fichas por prenda, las guías del pedido y una guía por faceta (`docs/RAG.md`). Si la similitud del evento queda bajo el umbral → `no_evidence`. Si el catálogo no tiene ningún producto de una prenda que el usuario quiere comprar (una búsqueda de fichas filtrada por esa prenda no trae nada) → `no_evidence` también, antes de pedirle el talle: la respuesta dice que el catálogo no tiene esa prenda y la conversación se olvida de ella, así que la respuesta siguiente sigue con el resto. Si falta el talle del saco → `clarify`.
3. **`profile`.** Busca el perfil del usuario o, si es nuevo, usa la popularidad.
4. **`stock`.** Llama a `check_stock(sku, talle)` para cada ficha recuperada de una prenda a comprar, en el talle que dio el usuario. Cada llamada queda en `Turn.tool_calls`.
5. **`ranking`.** Calcula las restricciones incumplidas, el puntaje y los órdenes semántico, de contexto e híbrido. Elige la primera combinación viable o, si no hay, la restricción bloqueante más negociable → `recommend` o `ask_change`. Una prenda pedida sin ningún candidato no se le atribuye a ninguna restricción → `no_evidence`.
6. **`generate_response`.** Arma la respuesta de la decisión. En `recommend`, los productos, el total y las prendas propias salen de la base; la explicación la escribe el LLM con las guías por faceta y las fichas elegidas, o una plantilla si no hay LLM. Las citas son esas guías y fichas, más lo que cite la explicación.

## Preferencias que no son slots del contrato

Además de los 6 slots, el estado guarda lo que el usuario dijo y moldea la elección (tomado de la versión Codex):

- **Colores descartados** («que no sea azul», «nada gris»): un saco de ese color incumple `color`. Pedir después ese color levanta el descarte; descartar el color pedido lo borra.
- **Camisa opcional** («si alcanza una camisa M»): si no hay combinación con camisa, se recomienda el saco solo y se avisa.
- **Otra opción** («mostrame otra opción»): se elige la mejor combinación viable que no se haya mostrado; si no hay otra, se repite y se avisa.
- **Pares de restricciones**: si relajar una sola restricción no alcanza, se nombra el par más negociable.

## Variables de entorno

| Variable | Valor por defecto | Efecto |
| --- | --- | --- |
| `GROQ_API_KEY` | — | Habilita el LLM |
| `AGENT_LLM` | `auto` | `auto`: LLM si hay clave. `on`: exige el LLM; si el «on» viene de la administración y no se puede usar, arranca offline y `describe()` dice por qué en `llm_unavailable`. `off`: nunca lo usa |
| `AGENT_MODEL` | `qwen/qwen3.8-27b` | Modelo del agente (también se lee `GROQ_MODEL`) |
| `GROQ_TEMPERATURE`, `GROQ_MAX_TOKENS` | `0`, `1024` | Parámetros del modelo |
| `GROQ_TIMEOUT` | `30` | Segundos que puede tardar una llamada a Groq; al vencer, el turno responde con la plantilla. No se edita desde la administración |
| `JUDGE_MODEL` | `gpt-6-luna` | Modelo del juez de la evaluación (no lo usa el agente; ADR-0011) |
| `JUDGE_REASONING_EFFORT` | `none` con el modelo por defecto; sin enviar con otro | Esfuerzo de razonamiento del juez; `gpt-6-luna` solo acepta temperatura 0 con `none` (ADR-0011) |
| `JUDGE_API_KEY` | — | Clave del proveedor del juez (compatible con OpenAI): la del proveedor que nombra `JUDGE_BASE_URL` (OpenAI si está vacío) |
| `JUDGE_BASE_URL` | vacío (OpenAI) | Proveedor del juez, p. ej. `https://api.groq.com/openai/v1` |
| `JUDGE_TEMPERATURE`, `JUDGE_MAX_TOKENS` | `0`, sin tope | Parámetros del juez; `JUDGE_MAX_TOKENS` se envía solo si está configurado, porque los modelos de razonamiento lo rechazan |

## Cómo extenderlo

- **Otro evento:** agregar la ocasión a `OCCASIONS` de `src/infra/validate.py` (la lista única), su patrón a `rules.OCCASION_PATTERNS` y su etiqueta a `OCCASION_LABEL` de la página de administración; después, declararla en `occasions` de los productos que sirven y sumar la guía. No se agregan columnas por evento (ADR-0010). Si cambian los datos del benchmark, alinear `eval/fixtures/` (regla 7 de `AGENTS.md`).
- **Otra prenda buscada:** hoy los rankings ordenan sacos (`PRIMARY_GARMENT`), como pide el contrato.
- **Otra base para las conversaciones:** la API ya guarda el estado de `run_turn` (un dict con dataclasses, serializado a JSON) y cada turno en SQLite (`SessionStore`, en `src/api/sessions.py`). Pasar a una base NoSQL es cambiar `SessionStore`; el agente no cambia.
