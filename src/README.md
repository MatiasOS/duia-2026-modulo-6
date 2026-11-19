# src/ — implementación del agente (Jesús + Agustín)

Este directorio aloja el agente (LangChain + LangGraph, RAG sobre `data/`,
consulta de stock). El único compromiso con la evaluación es la interfaz:

    run_case(caso: dict) -> CaseTrace

definida en `docs/CONTRACT.md` y `eval/contract.py`. La evaluación consume el
`CaseTrace`, no la UI (Streamlit/API/script son acceso para la cátedra y se
construyen encima).

Para que `eval/run_benchmark.py` use el agente real, cambiar
`import mock_assistant` por este módulo.
