# src/ — implementación del agente (Jesús + Agustín)

Este directorio aloja el agente (LangChain + LangGraph, RAG sobre `data/`,
consulta de stock). El único compromiso con la evaluación es la interfaz
`Assistant`, definida en `docs/CONTRACT.md` y `eval/contract.py`:

    new_state(user_id: str | None) -> state
    run_turn(state, message: str) -> (state, Turn)

La UI para la cátedra (Streamlit, API o script) y la evaluación manejan al
agente con esos mismos dos métodos. `eval/mock_assistant.py` es un ejemplo que
cumple el contrato de punta a punta.

## Subpaquetes

- `infra/` — almacenamiento: base de stock (SQLite, herramienta `check_stock`) e índice RAG (Chroma). Se construye desde `data/` con `python3 -m src.infra.build`. Uso, esquema y decisiones: `docs/INFRA.md` y `docs/adr/0007-almacenamiento-local-sqlite-y-chroma.md`.

- `rag/` — el RAG: `Retriever` (consulta y fuentes del turno), decisión de evidencia, prompt y `Generator` (Groq). Es la etapa `retrieval` y el LLM de `generate_response`. Firma, ejemplo de uso y decisiones: `docs/RAG.md` y `docs/adr/0008-modelo-del-agente-qwen-en-groq.md`.

Los tests de `src/` van en `tests/`, con la misma estructura (`src/infra/stock_db.py` → `tests/infra/test_stock_db.py`).

Para evaluar el agente real, desde la raíz del repo:

    python3 eval/run_benchmark.py --assistant src.<module>:<object>

`<object>` es una instancia, o una clase que se pueda instanciar sin argumentos.
