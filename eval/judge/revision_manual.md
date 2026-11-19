# Revisión manual del juez

El enunciado exige, si se usa un LLM como evaluador, informar el modelo y el prompt o la rúbrica, y **revisar manualmente al menos una evaluación**. Este archivo es ese registro.

Estado: **pendiente**. Todavía no se eligió el modelo juez ni se corrió ninguna evaluación.

## Configuración del juez

| Campo | Valor |
| --- | --- |
| Modelo juez | _por definir_ |
| Temperatura | 0 |
| Versión de prompt y rúbrica | 1 (`eval/judge/prompt.md`, `eval/judge/rubrica.md`) |
| Modelo del agente evaluado | _por definir_ (debe ser distinto del juez) |

## Calibración

Resultado de `calibrar` sobre `eval/judge/calibracion.json`. Las etiquetas del set son un borrador: cada ejemplo necesita la firma de una persona en `revisado_por` antes de contar como referencia humana.

| Fecha | Modelo juez | Ejemplos | Acuerdo por criterio | Desacuerdos revisados |
| --- | --- | --- | --- | --- |
| | | | | |

## Evaluaciones revisadas a mano

Una fila por evaluación revisada. "Coincide" compara el veredicto del juez con el de la persona, criterio por criterio.

| Fecha | Revisor | Corrida (`run_id`) | Caso | Criterio | Juez | Persona | Coincide | Nota |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| | | | | | | | | |

## Hallazgos

Qué se aprendió de los desacuerdos: criterios ambiguos, sesgos del juez (verbosidad, posición), cambios hechos al prompt o a la rúbrica.

-
