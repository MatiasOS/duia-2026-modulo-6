# ADR-0002 · Contrato de integración agente ↔ evaluación

**Estado:** Aceptada

## Contexto

La implementación (agente) y la evaluación se desarrollan en paralelo por personas distintas. Para que la evaluación no dependa de que la implementación esté terminada, ambas partes necesitan una interfaz estable definida de antemano.

## Decisión

El agente expone una interfaz Python JSON-serializable, desacoplada de la UI (Streamlit es solo el acceso para la cátedra, no el canal de evaluación). Cada turno devuelve un **trace** estructurado con: lo que recuperó (con `id` y fuente), qué herramientas llamó y con qué argumentos, y la respuesta generada. La evaluación consume el trace, no la pantalla.

Los campos del trace están alineados con lo que RAGAS (`user_input`, `retrieved_contexts`, `response`, `reference`) y DeepEval (`input`, `actual_output`, `retrieval_context`, `tools_called`, `expected_output`) esperan, de modo que la evaluación es un adaptador fino y no una reescritura.

## Consecuencias

- Las dos partes trabajan en paralelo contra el mismo contrato (ver `docs/CONTRACT.md` y `eval/contract.py`).
- El trace es el DAG de la clase 5: cada métrica se asocia a un nodo (recuperación, generación, acción).
- Cambiar la UI no afecta la evaluación; cambiar el contrato sí requiere coordinar.

## Alternativas consideradas

- Evaluar contra la UI (rechazada): acopla evaluación a Streamlit y bloquea el trabajo en paralelo.
- API REST como único canal (rechazada): suma infraestructura innecesaria; la interfaz Python alcanza y la API/Streamlit pueden construirse encima después.
