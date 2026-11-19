# ADR-0003 · Ground truth a mano y seed determinista

**Estado:** Aceptada

## Contexto

Para validar se necesita un "esperado" contra el que comparar. Es tentador usar el propio ranking o la propia lógica del agente como referencia, pero eso hace que la evaluación se apruebe a sí misma (circularidad).

## Decisión

Los resultados esperados se escriben **a mano**, por caso, en el benchmark (`eval/fixtures/cases.json`), sobre un **seed determinista** versionado en el repo (`data/*.json`). Las etiquetas de relevancia para NDCG las pone un "estilista" simulado, nunca el ranking del agente.

## Consecuencias

- La evaluación es independiente de la implementación: si el agente cambia, el esperado no cambia.
- El seed compartido es la fuente de verdad para verificar talle/stock/precio y para las consultas del ranking.
- Costo: hay que curar el esperado a mano (y recalibrar si cambia el catálogo).

## Alternativas consideradas

- Usar la salida del agente como ground truth (rechazada): circular, no detecta errores.
- Ground truth generado por un LLM sin revisión (rechazada): hereda los sesgos del juez; se revisa a mano al menos un caso (lo exige el enunciado).
