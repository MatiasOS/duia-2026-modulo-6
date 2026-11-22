# Trazabilidad: enunciado → verificación → evidencia

Cada requisito del enunciado (`Enunciado_TP_Grupal_Modulo_6.pdf`, Tema 2), qué lo verifica, dónde queda la evidencia y quién lo tiene. Sirve para ver de un vistazo qué falta para entregar.

Estados: **listo** (hecho y verificado), **espera al agente** (la verificación existe y corre contra el mock; falta el agente real), **pendiente** (no existe todavía).

Dueños según `README.md`: implementación (Jesús + Agustín), evaluación, en conjunto. **Sin dueño** marca lo que el repo no le asigna a nadie.

## Tema 2: lo que debe hacer el asistente

| # | Requisito | Verificación | Dueño | Estado |
| --- | --- | --- | --- | --- |
| 1 | Registrar evento, prendas propias, talle y presupuesto | `checks.context.*`: los 6 slots del turno final contra el contexto de referencia | implementación | espera al agente |
| 1 | Mantener el contexto si el usuario pide una alternativa o cambia una preferencia | caso `preference_change` (3 turnos): el contexto final conserva lo del turno 1 con color y presupuesto nuevos | implementación | espera al agente |
| 2 | Recuperar fichas y guías con RAG | `conformance.sources`; recall, precision y MRR contra `relevant_contexts`; juez `relevant_evidence` | implementación | espera al agente |
| 3 | Verificar talle, stock y precio contra una fuente estructurada | `conformance.real_products`, `conformance.stock_checked`, `checks.viable_combination` | implementación | espera al agente |
| 3 | Si nada es viable, identificar la restricción y preguntar qué cambio acepta | caso `unmet_constraint`: `checks.decisions`, `checks.no_products`, `checks.constraint` | implementación | espera al agente |
| 4 | Distinguir prendas propias de productos del catálogo | `checks.own_garments`; juez `separates_own_garments` | implementación | espera al agente |
| 4 | Mostrar id, talle disponible y precio de cada producto | `Recommendation.products` verificado por `conformance.real_products` | implementación | espera al agente |
| 4 | Explicar cómo el conjunto responde al evento y a las preferencias | juez `explains_fit` | implementación | espera al agente y al juez |
| Ext. | Ordenar candidatos con un puntaje de compatibilidad | `Turn.rankings` y `Turn.candidates`; `conformance.rankings` | implementación | espera al agente |
| Ext. | Comparar el ordenamiento con la búsqueda semántica | τ de Kendall, NDCG de estilo y de utilidad, % de consultas con el primero viable | evaluación | listo |
| Ext. | Análisis de explicaciones o fairness | cobertura del catálogo por talle (no depende del agente); puntajes por candidato | evaluación | listo el del catálogo; el del agente, pendiente |

## Requisitos comunes

| Requisito | Verificación o entregable | Dueño | Estado |
| --- | --- | --- | --- |
| Desarrollar en Python; indicar qué función cumple cada framework y justificar alternativas | sección del informe o ADR de implementación | implementación | pendiente (los 6 ADR son de evaluación) |
| Documentar el corpus y la estrategia de recuperación | documento de RAG: qué se indexa, chunking, embeddings, top-k | implementación | listo, a la espera del acuerdo del equipo: corpus, chunking y embeddings en `docs/INFRA.md`; recuperación, top-k, umbral de evidencia y prompt en `docs/RAG.md` |
| Identificar las fuentes que respaldan la respuesta | `Turn.citations`; `conformance.sources` exige que toda cita se haya recuperado | implementación | espera al agente |
| Contemplar la evidencia insuficiente | caso `insufficient_evidence`: decisión `no_evidence` sin recomendación | implementación | espera al agente |
| Documentar la procedencia de los datos | `data/README.md` | evaluación | listo |
| Documentar el almacenamiento de los datos | dónde vive la base de stock y cómo se inicializa | implementación | listo, a la espera del acuerdo del equipo (SQLite + Chroma: `docs/INFRA.md`, ADR-0007) |

## Evaluación y validación

| Requisito | Verificación o entregable | Dueño | Estado |
| --- | --- | --- | --- |
| Validar al menos cinco casos: típico, dato faltante, evidencia insuficiente, restricción incumplida y uno a elección | `eval/fixtures/cases.json` | evaluación | listo |
| Registrar por caso la entrada, el esperado, la salida observada y el resultado | `eval/results/<run_id>/report.md` y `results.json` | evaluación | listo |
| Evaluar si recuperó evidencia pertinente | métricas de retrieval; juez `relevant_evidence` | evaluación | determinista listo; juez pendiente |
| Evaluar si la respuesta se apoya en la evidencia | `conformance.real_products`, `stock_checked`, `sources`; juez `grounded_answer` | evaluación | determinista listo; juez pendiente |
| Evaluar si eligió la acción adecuada | `checks.decisions` por turno; juez `right_action` | evaluación | determinista listo; juez pendiente |
| Verificar talle, stock y presupuesto | `conformance.real_products`, `checks.viable_combination` | evaluación | listo |
| Si se usa un LLM evaluador: informar modelo y prompt o rúbrica | `eval/judge/prompt.md`, `eval/judge/rubric.md` | evaluación | prompt y rúbrica listos; modelo sin elegir |
| Si se usa un LLM evaluador: revisar a mano al menos una evaluación | `eval/judge/manual_review.md` | evaluación | pendiente |
| Informar al menos un hallazgo concreto | sección del informe | en conjunto | pendiente (ver Hallazgos disponibles) |

## Acceso para la cátedra

| Requisito | Entregable | Dueño | Estado |
| --- | --- | --- | --- |
| Una forma sencilla de probar el flujo completo: Streamlit, API con documentación interactiva o script con entradas preparadas | interfaz sobre `new_state` y `run_turn` | **sin dueño** | pendiente (`requirements.txt` lo trata como opcional; el enunciado lo exige) |
| README: cómo iniciar, dónde acceder y qué entradas usar para un caso exitoso y uno problemático | `README.md`; las entradas son los mensajes de `typical_case` y `unmet_constraint` | **sin dueño** | pendiente |

## Entrega

| Requisito | Entregable | Dueño | Estado |
| --- | --- | --- | --- |
| Versiones de Python y de las bibliotecas | `requirements.txt` con versiones fijas | implementación | parcial: fijadas las del almacenamiento (`chromadb`, `sentence-transformers`, `python-dotenv`); `AGENTS.md` dice 3.11 |
| Configuración de ejemplo y lista de servicios requeridos; credenciales fuera del repo | `.env.example` y sección del README | **sin dueño** | parcial: `.env.example` con el almacenamiento (local) y la clave y el modelo de Groq (`GROQ_API_KEY`, `GROQ_MODEL`); falta la sección del README |
| Datos de demostración | `data/` | evaluación | listo |
| Pasos para cargar datos, construir el índice RAG e inicializar la base | `docs/INFRA.md` y README | implementación | listo para el almacenamiento (`python3 -m src.infra.build`) |
| README reproducible desde una copia limpia hasta el primer caso | `README.md` | en conjunto | la parte de evaluación, lista; la del agente, pendiente |
| Cómo repetir la validación | `README.md`, sección "Cómo correr la evaluación" | evaluación | listo |
| Informe: problema, usuarios, alcance, fuentes y decisiones | informe | en conjunto | pendiente, sin estructura acordada |
| Informe: diagrama del flujo | informe | **sin dueño** | pendiente |
| Informe: casos evaluados, resultados y archivos usados para validarlos | `eval/results/delivery/` | evaluación | espera al agente |
| Informe: limitaciones | informe | en conjunto | pendiente (las de la evaluación están abajo) |

## Decisiones abiertas

- **Contrato revisión 2, ADR-0005 y ADR-0006**: propuestos por evaluación; falta el acuerdo de implementación.
- **Modelo del agente y proveedor**: propuesto Groq `qwen/qwen3.8-27b`, configurable (ADR-0008); falta el acuerdo del equipo. Es un modelo en *preview*.
- **Modelo juez**: sin elegir. Debe ser distinto del modelo del agente; con el agente en Qwen (ADR-0008), `openai/gpt-oss-120b` (el de Clase 5) cumple la condición.
- **Base estructurada de stock**: propuesta SQLite + Chroma local (ADR-0007); falta el acuerdo del equipo.
- **Fecha de entrega e hitos**: no figuran en el repo.
- **Etiquetas escritas sin revisión humana**: la relevancia de estilo de `cases.json` y el set `eval/judge/calibration.json`. Alguien del equipo tiene que revisarlas.

## Hallazgos disponibles

Medidos sobre el seed, sin depender del agente (`python3 eval/run_benchmark.py`, sección de cobertura):

- Para un casamiento de noche en verano, el talle 54 no tiene ningún saco viable, a ningún presupuesto.
- El talle 46 tiene un único saco viable, a $219.900; los talles 48, 52 y 56 arrancan en $134.000.
- Con $120.000 no hay saco viable en ningún talle.

Cuando corra el agente real, la comparación entre el orden semántico y el híbrido (NDCG de utilidad, % con el primero viable) dará los hallazgos sobre el ranking.

## Limitaciones de la evaluación

- Cinco casos y un corpus de 25 documentos: las métricas de retrieval y de ranking son indicativas, no estadísticas.
- El oráculo modela un evento (`night_wedding`) y una prenda buscada (`jacket`) con complementos.
- La fairness mide lo que ofrece el catálogo por talle, no cómo trata el agente a cada grupo; eso requiere muchas consultas contra el agente real.
- El mock resuelve los casos con reglas y sirve para probar el harness. No dice nada sobre la calidad del agente.
- El juez LLM todavía no corrió contra ningún modelo.
- El seed no tiene datos de co-compra: "usuarios similares" no se puede implementar ni evaluar sin ampliarlo.
