# ADR-0001 · Evaluación comparativa multi-framework

**Estado:** Aceptada. ADR-0006 (propuesta) acota su alcance: el juez propio es obligatorio y la comparación multi-framework pasa a extensión. ADR-0011 (aceptada) restituye RAGAS y DeepEval como obligatorios.

## Contexto

La parte de evaluación debe medir la calidad del asistente de vestuario. Hay dos formas de usar los frameworks de evaluación (RAGAS, DeepEval, un juez propio):

1. Repartir cada métrica a un único framework (RAGAS para RAG, DeepEval para agentes, código propio para lo determinista).
2. Calcular cada métrica con todos los frameworks y comparar los resultados.

## Decisión

Adoptamos la opción 2: calcular todas las métricas con todos los frameworks disponibles y compararlas. El informe no solo reporta la calidad del agente, sino también qué framework conviene para cada caso y cómo se comparan sus coberturas y scores.

## Consecuencias

- Más trabajo: se paga redundancia (la misma métrica se computa varias veces).
- Se gana un hallazgo de meta-evaluación: el acuerdo/desacuerdo entre frameworks valida (o cuestiona) los scores, y conecta con la calibración del juez de la clase 5.
- Cada framework queda justificado por su función en el informe (lo exige el enunciado).

## Alternativas consideradas

- Repartir métricas (rechazada): menos trabajo, pero pierde el valor comparativo y el hallazgo meta.
- Un solo framework (rechazada): no demuestra criterio ni cobertura.
