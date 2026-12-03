# Trazabilidad: enunciado → verificación → evidencia

Cada requisito del enunciado (`Enunciado_TP_Grupal_Modulo_6.pdf`, Tema 2), qué lo verifica, dónde queda la evidencia y quién lo tiene. Sirve para ver de un vistazo qué falta para entregar.

Estados:

- **listo**: hecho y verificado.
- **pendiente**: no existe todavía.

Dueños (`README.md`): Matías (evaluación), Jesús (datos y RAG), Agustín (chatbot), en conjunto.

## Tema 2: lo que debe hacer el asistente

| # | Requisito | Verificación | Dueño | Estado |
| --- | --- | --- | --- | --- |
| 1 | Registrar evento, prendas propias, talle y presupuesto | `checks.context.*`: los 6 slots del turno final contra el contexto de referencia | Agustín | listo: 3/3 offline, 8/8 con Groq |
| 1 | Mantener el contexto si el usuario pide una alternativa o cambia una preferencia | caso `preference_change` (3 turnos); «otra opción» y color descartado (`tests/agent/test_assistant.py`) | Agustín | listo: 3/3 offline, 8/8 con Groq |
| 2 | Recuperar fichas y guías con RAG | `conformance.sources`; recall, precision y MRR; juez `relevant_evidence` | Jesús + Agustín | listo: 3/3 offline, 8/8 con Groq; juez sobre `final-groq`, calibrado y revisado por modelos, sin revisión de una persona |
| 3 | Verificar talle, stock y precio contra una fuente estructurada | `conformance.real_products`, `conformance.stock_checked`, `checks.viable_combination` | Agustín | listo: 3/3 offline, 8/8 con Groq |
| 3 | Si nada es viable, identificar la restricción y preguntar qué cambio acepta | caso `unmet_constraint`: `checks.decisions`, `checks.no_products`, `checks.constraint` | Agustín | listo: 3/3 offline, 8/8 con Groq |
| 4 | Distinguir prendas propias de productos del catálogo | `checks.own_garments`; juez `separates_own_garments` | Agustín | listo: 3/3 offline, 8/8 con Groq; juez sobre `final-groq`, calibrado y revisado por modelos, sin revisión de una persona |
| 4 | Mostrar id, talle disponible y precio de cada producto | `conformance.real_products`; tabla de la página | Agustín | listo |
| 4 | Explicar cómo el conjunto responde al evento y a las preferencias | juez `explains_fit` | Agustín | listo: explicación del LLM o de la plantilla; juez sobre `final-groq`: `yes` en las 16 trazas donde aplica |
| Ext. | Ordenar candidatos con un puntaje de compatibilidad | `Turn.rankings`, `Turn.candidates`; `conformance.rankings` | Agustín | listo |
| Ext. | Comparar el ordenamiento con la búsqueda semántica | τ de Kendall, NDCG de estilo y de utilidad, % con el primero viable | Matías | listo: semántico 0% vs. híbrido 100% |
| Ext. | Análisis de explicaciones o fairness | cobertura del catálogo por talle; puntajes por candidato (pestaña Ranking de la página) | Matías + Agustín | listo |

## Requisitos comunes

| Requisito | Verificación o entregable | Dueño | Estado |
| --- | --- | --- | --- |
| Desarrollar en Python; indicar qué función cumple cada framework y justificar alternativas | `docs/INFORME.md` §4, ADR-0009 | Agustín | listo, a la espera del acuerdo del equipo |
| Documentar el corpus y la estrategia de recuperación | `docs/INFRA.md`, `docs/RAG.md` (incluye guías por faceta) | Jesús | listo |
| Identificar las fuentes que respaldan la respuesta | `Turn.citations`; `conformance.sources` | Agustín | listo |
| Contemplar la evidencia insuficiente | caso `insufficient_evidence` | Agustín | listo: 3/3 offline, 8/8 con Groq |
| Documentar la procedencia de los datos | `data/README.md` | Matías | listo |
| Documentar el almacenamiento de los datos | `docs/INFRA.md`, ADR-0007, `docs/INFORME.md` §2 | Jesús | listo |
| Persistencia: qué operación concreta resuelve | guardar y restaurar conversaciones (`src/api/sessions.py`, `tests/api/test_sessions.py`) | Agustín | listo |

## Evaluación y validación

| Requisito | Verificación o entregable | Dueño | Estado |
| --- | --- | --- | --- |
| Validar al menos cinco casos | `eval/fixtures/cases.json` | Matías | listo |
| Registrar por caso entrada, esperado, salida observada y resultado | `report.md` y `results.json` de `eval/results/final-offline/` (3 repeticiones) y `eval/results/final-groq/` (8 repeticiones) | Matías + Agustín | listo: 5/5 casos, cada check en 3/3 y 8/8 |
| Evaluar si recuperó evidencia pertinente | métricas de retrieval; `context_precision` y `context_recall` (RAGAS, DeepEval y por ids); juez `relevant_evidence` | Matías | listo: determinista, juez, RAGAS y DeepEval sobre `final-groq` (`docs/INFORME.md` §5 y §7) |
| Evaluar si la respuesta se apoya en la evidencia | `conformance.*`; `faithfulness` (RAGAS, DeepEval y juez `grounded_answer`) | Matías | listo: determinista, juez, RAGAS y DeepEval sobre `final-groq` (`docs/INFORME.md` §7) |
| Evaluar si eligió la acción adecuada | `checks.decisions`; juez `right_action` | Matías | listo: `checks.decisions` aprueba 40 de 40 trazas; el juez tiene un sesgo en `right_action` (`eval/judge/manual_review.md`) |
| Verificar talle, stock y presupuesto | `conformance.real_products`, `checks.viable_combination` | Matías | listo |
| LLM evaluador: informar modelo y prompt o rúbrica | `JUDGE_MODEL=gpt-6-luna`, con `reasoning_effort` `none` (ADR-0011), `eval/judge/prompt.md`, `rubric.md`, `run_judge.py` | Matías | listo |
| LLM evaluador: revisar a mano al menos una evaluación | `eval/judge/manual_review.md` | Matías | pendiente: `typical_case` completo y cada veredicto dudoso de `final-groq` los revisaron dos modelos de Anthropic (Claude Fable 5.2 y Claude Opus 5.5, con esfuerzo de razonamiento *extra high*); falta que una persona revise al menos una evaluación |
| Indicar qué función cumple cada framework (evaluación) | ADR-0011; sección «Semantic metrics» de `judge.md` | Matías | listo: `final-groq`, 8 repeticiones (`docs/INFORME.md` §7) |
| Informar al menos un hallazgo concreto | `docs/INFORME.md` §6 | en conjunto | listo: 5 hallazgos |

## Acceso para la cátedra

| Requisito | Entregable | Dueño | Estado |
| --- | --- | --- | --- |
| Una forma sencilla de probar el flujo completo | `python run.py`: API FastAPI + página Streamlit; también `python -m src.demo` | Agustín | listo |
| README: cómo iniciar, dónde acceder y entradas para un caso exitoso y uno problemático | `README.md` §Inicio rápido y §Cómo probarlo | Agustín | listo |

## Entrega

| Requisito | Entregable | Dueño | Estado |
| --- | --- | --- | --- |
| Versiones de Python y de las bibliotecas | `.python-version` (3.11), `requirements.txt` con versión fija | Agustín | listo |
| Configuración de ejemplo y servicios requeridos; credenciales fuera del repo | `.env.example`, `README.md` §Servicios | Agustín | listo |
| Datos de demostración | `data/` | Matías | listo |
| Pasos para cargar datos, construir el índice e inicializar la base | `run.py` (automático), `python -m src.infra.build` | Jesús + Agustín | listo |
| README reproducible desde una copia limpia | `README.md` | en conjunto | listo; falta probarlo en otra máquina |
| Cómo repetir la validación | `README.md` §Cómo repetir la validación | Matías | listo |
| Informe: problema, usuarios, alcance, fuentes y decisiones | `docs/INFORME.md` | en conjunto | listo |
| Informe: diagrama del flujo | `docs/INFORME.md` §3 (Mermaid) | Agustín | listo |
| Informe: casos evaluados, resultados y archivos | `docs/INFORME.md` §5, `eval/results/final-offline/`, `eval/results/final-groq/` | en conjunto | listo |
| Informe: limitaciones | `docs/INFORME.md` §8 | en conjunto | listo |

## Decisiones abiertas

- **Acuerdo del equipo** sobre el contrato (revisión 2) y los ADR 0005–0009.
- **Etiquetas sin revisión humana:** las relevancias de estilo de `cases.json` y las de `eval/judge/calibration.json`. Estas últimas las revisaron dos modelos de Anthropic (Claude Fable 5.2 y Claude Opus 5.5), no una persona.
- **Revisión manual del juez:** pendiente. La que está registrada en `eval/judge/manual_review.md` la hicieron esos dos modelos.
- **Fecha de entrega e hitos:** no figuran en el repo.

## Limitaciones de la evaluación

- Cinco casos y un corpus de 25 documentos: las métricas de retrieval y de ranking son indicativas, no estadísticas.
- El oráculo modela un evento (`night_wedding`) y una prenda buscada (`jacket`) con complementos.
- La fairness mide lo que ofrece el catálogo por talle, no cómo trata el agente a cada grupo.
- Con 8 de 8 repeticiones sin fallas en `final-groq`, la tasa de falla por caso que no se puede descartar con 95% de confianza es del 31%. Las 3 repeticiones offline solo confirman que el agente es determinista sin LLM.
- En `final-groq`, 5 de 72 turnos cayeron a reglas porque falló la llamada al LLM: esos turnos no midieron al LLM.
- El juez (`gpt-6-luna`) no es determinista a temperatura 0, y su `right_action` da por incorrecto pedir el talle o declarar falta de evidencia. Sus veredictos se leen como recuentos entre repeticiones, junto a la revisión que hicieron dos modelos de Anthropic y que ninguna persona validó (`eval/judge/manual_review.md`). RAGAS, DeepEval y el juez propio miden distinto con el mismo nombre de métrica (`docs/INFORME.md` §7).
- El seed no tiene datos de co-compra: "usuarios similares" no se puede implementar ni evaluar sin ampliarlo.
