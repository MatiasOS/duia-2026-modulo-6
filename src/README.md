# src/ — implementación del agente (Jesús + Agustín)

Este directorio aloja el agente (LangChain + LangGraph, RAG sobre `data/`,
consulta de stock). El único compromiso con la evaluación es la interfaz
`Assistant`, definida en `docs/CONTRACT.md` y `eval/contract.py`:

    nuevo_estado(usuario_id: str | None) -> estado
    run_turn(estado, mensaje: str) -> (estado, Turn)

La UI para la cátedra (Streamlit, API o script) y la evaluación manejan al
agente con esos mismos dos métodos. `eval/mock_assistant.py` es un ejemplo que
cumple el contrato de punta a punta.

Para evaluar el agente real, desde la raíz del repo:

    python3 eval/run_benchmark.py --assistant src.<modulo>:<objeto>

`<objeto>` es una instancia, o una clase que se pueda instanciar sin argumentos.
