# src/ — implementación

El único compromiso con la evaluación es la interfaz `Assistant`, definida en `docs/CONTRACT.md` y `eval/contract.py`:

    new_state(user_id: str | None) -> state
    run_turn(state, message: str) -> (state, Turn)

La API, la página y la evaluación manejan al agente con esos mismos dos métodos.

## Subpaquetes

- `agent/` — **el chatbot** (Agustín): `OutfitAssistant`, un grafo LangGraph con las seis etapas canónicas, la lectura del pedido (reglas + LLM), el ranking y las respuestas. Ver `docs/AGENT.md` y ADR-0009.
- `api/` — API FastAPI (sesiones de conversación) y las entradas preparadas (`scenarios.py`).
- `ui/` — página Streamlit, cliente de la API.
- `demo.py` — entradas preparadas en la terminal: `python -m src.demo`.
- `rag/` — el RAG (Jesús): `Retriever` (fichas por prenda, guías y guías por faceta), decisión de evidencia, prompt y `Generator` (Groq). Ver `docs/RAG.md` y ADR-0008.
- `infra/` — almacenamiento (Jesús): base de stock SQLite (`check_stock`) e índice Chroma. Se construye con `python -m src.infra.build`. Ver `docs/INFRA.md` y ADR-0007.

Los tests de `src/` van en `tests/`, con la misma estructura.

Para evaluar el agente, desde la raíz del repo:

    python eval/run_benchmark.py --assistant src.agent:OutfitAssistant

Para levantar todo (storage, API y página): `python run.py`.
