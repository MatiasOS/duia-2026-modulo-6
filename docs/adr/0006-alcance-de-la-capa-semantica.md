# ADR-0006 · Alcance de la capa semántica: un juez obligatorio, multi-framework como extensión

**Estado:** Propuesta (acota a ADR-0001); acotada por ADR-0011

## Contexto

ADR-0001 decidió calcular cada métrica semántica con RAGAS, DeepEval y un juez propio, y comparar los resultados. Eso son 20 pares métrica × backend, todos bloqueados por una decisión postergada (el modelo juez) y pensados para compararse sobre cinco casos, donde una correlación no dice nada.

Mientras tanto, lo que el enunciado exige de un LLM evaluador es más acotado: informar el modelo y el prompt o la rúbrica, y revisar a mano al menos una evaluación. Y exige evaluar tres cosas: si se recuperó evidencia pertinente, si la respuesta se apoya en ella y si se eligió la acción adecuada.

## Decisión

**1. Lo determinista primero.** Todo lo que se puede verificar con código se verifica con código: conformidad con el contrato, decisión, contexto extraído, viabilidad, citas. El juez LLM queda para la prosa.

**2. Un juez obligatorio.** La capa semántica obligatoria es el juez propio de `eval/judge/`: cinco criterios con veredicto `yes`/`no`/`na`, prompt y rúbrica versionados, y un set de calibración. El modelo se inyecta como una función, así que elegirlo no toca código.

**3. Ningún juez sin calibrar.** Antes de reportar un veredicto del juez, se corre contra el set de calibración y se registra una revisión manual en `eval/judge/manual_review.md`.

~~**4. RAGAS y DeepEval son extensión.** `eval/metrics/backends.py` arma sus entradas desde el trace, así que sumarlos después es un adaptador.~~ Reemplazada por ADR-0011: RAGAS y DeepEval son obligatorios. Sigue vigente que la comparación entre backends informa la diferencia absoluta media y la correlación solo a partir de 10 casos.

## Consecuencias

- ~~La entrega no depende de instalar ni de reconciliar las versiones de dos frameworks.~~ Reemplazada por ADR-0011: la entrega depende de instalarlos.
- ~~Se pierde, salvo que se haga la extensión, el hallazgo comparativo que motivó ADR-0001.~~ Reemplazada por ADR-0011: el hallazgo comparativo se recupera.
- El juez y el agente deben usar modelos distintos para evitar la autopreferencia.

## Alternativas consideradas

- Sostener ADR-0001 completo (rechazada como obligatorio): el costo es alto y con cinco casos el acuerdo entre frameworks no es interpretable.
- No usar juez LLM (rechazada): la fidelidad de la prosa y la calidad de la explicación no se pueden verificar con código.
