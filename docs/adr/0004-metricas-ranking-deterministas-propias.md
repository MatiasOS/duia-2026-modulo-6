# ADR-0004 · Métricas de ranking deterministas propias

**Estado:** Aceptada

## Contexto

El TP exige comparar el ordenamiento del agente con la búsqueda semántica y analizar fairness (extensión del enunciado). RAGAS y DeepEval traen métricas de RAG y de agentes, pero no métricas de ranking por dominio (NDCG contra etiquetas de estilista, % primer viable, τ de Kendall, fairness por talle).

## Decisión

Implementar en código propio (sin framework) las métricas deterministas de ranking y de dominio: NDCG@k, % primer viable, τ de Kendall, fairness por talle, más los checks por caso (id/talle/stock/precio correctos, restricción identificada, citas presentes).

## Consecuencias

- Son cuentas simples y auditables; no dependen de un LLM ni de un paquete externo, así que corren rápido y de forma reproducible.
- Es la capa que ningún framework cubre: justifica el "juez propio" frente a RAGAS/DeepEval.
- Los frameworks quedan para la capa semántica (fidelidad, relevancia, uso de herramientas).

## Alternativas consideradas

- Forzar estas métricas en RAGAS/DeepEval (rechazada): no están disponibles o requieren adaptaciones frágiles.
