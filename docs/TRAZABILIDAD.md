# Trazabilidad: enunciado → verificación → evidencia

Cada requisito del enunciado (`Enunciado_TP_Grupal_Modulo_6.pdf`, Tema 2), qué lo verifica, dónde queda la evidencia y quién lo tiene. Sirve para ver de un vistazo qué falta para entregar.

Estados: **listo** (hecho y verificado), **espera al agente** (la verificación existe y corre contra el mock; falta el agente real), **pendiente** (no existe todavía).

Dueños según `README.md`: implementación (Jesús + Agustín), evaluación, en conjunto. **Sin dueño** marca lo que el repo no le asigna a nadie.

## Tema 2: lo que debe hacer el asistente

| # | Requisito | Verificación | Dueño | Estado |
| --- | --- | --- | --- | --- |
| 1 | Registrar evento, prendas propias, talle y presupuesto | `checks.contexto.*`: los 6 slots del turno final contra el contexto de referencia | implementación | espera al agente |
| 1 | Mantener el contexto si el usuario pide una alternativa o cambia una preferencia | caso `cambio_preferencia` (3 turnos): el contexto final conserva lo del turno 1 con color y presupuesto nuevos | implementación | espera al agente |
| 2 | Recuperar fichas y guías con RAG | `conformidad.fuentes`; recall, precision y MRR contra `contextos_relevantes`; juez `evidencia_pertinente` | implementación | espera al agente |
| 3 | Verificar talle, stock y precio contra una fuente estructurada | `conformidad.productos_reales`, `conformidad.stock_consultado`, `checks.combinacion_viable` | implementación | espera al agente |
| 3 | Si nada es viable, identificar la restricción y preguntar qué cambio acepta | caso `restriccion_incumplida`: `checks.decisiones`, `checks.sin_productos`, `checks.restriccion` | implementación | espera al agente |
| 4 | Distinguir prendas propias de productos del catálogo | `checks.propias`; juez `distingue_propias` | implementación | espera al agente |
| 4 | Mostrar id, talle disponible y precio de cada producto | `Recommendation.productos` verificado por `conformidad.productos_reales` | implementación | espera al agente |
| 4 | Explicar cómo el conjunto responde al evento y a las preferencias | juez `explica_adecuacion` | implementación | espera al agente y al juez |
| Ext. | Ordenar candidatos con un puntaje de compatibilidad | `Turn.rankings` y `Turn.candidatos`; `conformidad.rankings` | implementación | espera al agente |
| Ext. | Comparar el ordenamiento con la búsqueda semántica | τ de Kendall, NDCG de estilo y de utilidad, % de consultas con el primero viable | evaluación | listo |
| Ext. | Análisis de explicaciones o fairness | cobertura del catálogo por talle (no depende del agente); puntajes por candidato | evaluación | listo el del catálogo; el del agente, pendiente |

## Requisitos comunes

| Requisito | Verificación o entregable | Dueño | Estado |
| --- | --- | --- | --- |
| Desarrollar en Python; indicar qué función cumple cada framework y justificar alternativas | sección del informe o ADR de implementación | implementación | pendiente (los 6 ADR son de evaluación) |
| Documentar el corpus y la estrategia de recuperación | documento de RAG: qué se indexa, chunking, embeddings, top-k | implementación | pendiente |
| Identificar las fuentes que respaldan la respuesta | `Turn.citas`; `conformidad.fuentes` exige que toda cita se haya recuperado | implementación | espera al agente |
| Contemplar la evidencia insuficiente | caso `evidencia_insuficiente`: decisión `sin_evidencia` sin recomendación | implementación | espera al agente |
| Documentar la procedencia de los datos | `data/README.md` | evaluación | listo |
| Documentar el almacenamiento de los datos | dónde vive la base de stock y cómo se inicializa | implementación | pendiente (sin decidir: JSON, SQLite o NoSQL) |

## Evaluación y validación

| Requisito | Verificación o entregable | Dueño | Estado |
| --- | --- | --- | --- |
| Validar al menos cinco casos: típico, dato faltante, evidencia insuficiente, restricción incumplida y uno a elección | `eval/fixtures/casos.json` | evaluación | listo |
| Registrar por caso la entrada, el esperado, la salida observada y el resultado | `eval/results/<run_id>/reporte.md` y `resultados.json` | evaluación | listo |
| Evaluar si recuperó evidencia pertinente | métricas de retrieval; juez `evidencia_pertinente` | evaluación | determinista listo; juez pendiente |
| Evaluar si la respuesta se apoya en la evidencia | `conformidad.productos_reales`, `stock_consultado`, `fuentes`; juez `respuesta_fundada` | evaluación | determinista listo; juez pendiente |
| Evaluar si eligió la acción adecuada | `checks.decisiones` por turno; juez `accion_adecuada` | evaluación | determinista listo; juez pendiente |
| Verificar talle, stock y presupuesto | `conformidad.productos_reales`, `checks.combinacion_viable` | evaluación | listo |
| Si se usa un LLM evaluador: informar modelo y prompt o rúbrica | `eval/judge/prompt.md`, `eval/judge/rubrica.md` | evaluación | prompt y rúbrica listos; modelo sin elegir |
| Si se usa un LLM evaluador: revisar a mano al menos una evaluación | `eval/judge/revision_manual.md` | evaluación | pendiente |
| Informar al menos un hallazgo concreto | sección del informe | en conjunto | pendiente (ver Hallazgos disponibles) |

## Acceso para la cátedra

| Requisito | Entregable | Dueño | Estado |
| --- | --- | --- | --- |
| Una forma sencilla de probar el flujo completo: Streamlit, API con documentación interactiva o script con entradas preparadas | interfaz sobre `nuevo_estado` y `run_turn` | **sin dueño** | pendiente (`requirements.txt` lo trata como opcional; el enunciado lo exige) |
| README: cómo iniciar, dónde acceder y qué entradas usar para un caso exitoso y uno problemático | `README.md`; las entradas son los mensajes de `caso_tipico` y `restriccion_incumplida` | **sin dueño** | pendiente |

## Entrega

| Requisito | Entregable | Dueño | Estado |
| --- | --- | --- | --- |
| Versiones de Python y de las bibliotecas | `requirements.txt` con versiones fijas | implementación | pendiente (sin pin; `AGENTS.md` dice 3.11) |
| Configuración de ejemplo y lista de servicios requeridos; credenciales fuera del repo | `.env.example` y sección del README | **sin dueño** | pendiente |
| Datos de demostración | `data/` | evaluación | listo |
| Pasos para cargar datos, construir el índice RAG e inicializar la base | sección del README | implementación | pendiente |
| README reproducible desde una copia limpia hasta el primer caso | `README.md` | en conjunto | la parte de evaluación, lista; la del agente, pendiente |
| Cómo repetir la validación | `README.md`, sección "Cómo correr la evaluación" | evaluación | listo |
| Informe: problema, usuarios, alcance, fuentes y decisiones | informe | en conjunto | pendiente, sin estructura acordada |
| Informe: diagrama del flujo | informe | **sin dueño** | pendiente |
| Informe: casos evaluados, resultados y archivos usados para validarlos | `eval/results/entrega/` | evaluación | espera al agente |
| Informe: limitaciones | informe | en conjunto | pendiente (las de la evaluación están abajo) |

## Decisiones abiertas

- **Contrato revisión 2, ADR-0005 y ADR-0006**: propuestos por evaluación; falta el acuerdo de implementación.
- **Modelo del agente y proveedor**: sin elegir.
- **Modelo juez**: sin elegir. Debe ser distinto del modelo del agente.
- **Base estructurada de stock**: sin decidir.
- **Fecha de entrega e hitos**: no figuran en el repo.
- **Etiquetas escritas sin revisión humana**: la relevancia de estilo de `casos.json` y el set `eval/judge/calibracion.json`. Alguien del equipo tiene que revisarlas.

## Hallazgos disponibles

Medidos sobre el seed, sin depender del agente (`python3 eval/run_benchmark.py`, sección de cobertura):

- Para un casamiento de noche en verano, el talle 54 no tiene ningún saco viable, a ningún presupuesto.
- El talle 46 tiene un único saco viable, a $219.900; los talles 48, 52 y 56 arrancan en $134.000.
- Con $120.000 no hay saco viable en ningún talle.

Cuando corra el agente real, la comparación entre el orden semántico y el híbrido (NDCG de utilidad, % con el primero viable) dará los hallazgos sobre el ranking.

## Limitaciones de la evaluación

- Cinco casos y un corpus de 25 documentos: las métricas de retrieval y de ranking son indicativas, no estadísticas.
- El oráculo modela un evento (`casamiento_noche`) y una prenda buscada (`saco`) con complementos.
- La fairness mide lo que ofrece el catálogo por talle, no cómo trata el agente a cada grupo; eso requiere muchas consultas contra el agente real.
- El mock resuelve los casos con reglas y sirve para probar el harness. No dice nada sobre la calidad del agente.
- El juez LLM todavía no corrió contra ningún modelo.
- El seed no tiene datos de co-compra: "usuarios similares" no se puede implementar ni evaluar sin ampliarlo.
