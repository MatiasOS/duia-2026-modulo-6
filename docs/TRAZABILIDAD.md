# Trazabilidad: enunciado → verificación → evidencia

Cada requisito del enunciado (`Enunciado_TP_Grupal_Modulo_6.pdf`, Tema 2), qué lo verifica, dónde queda la evidencia y quién lo tiene. Sirve para ver de un vistazo qué falta para entregar.

Estados:

- **listo**: hecho y verificado.
- **listo (offline)**: verificado con el agente real sin LLM; falta repetirlo con Groq.
- **pendiente**: no existe todavía.

Dueños (`README.md`): Matías (evaluación), Jesús (datos y RAG), Agustín (chatbot), en conjunto.

## Tema 2: lo que debe hacer el asistente

| # | Requisito | Verificación | Dueño | Estado |
| --- | --- | --- | --- | --- |
| 1 | Registrar evento, prendas propias, talle y presupuesto | `checks.context.*`: los 6 slots del turno final contra el contexto de referencia | Agustín | listo (offline) |
| 1 | Mantener el contexto si el usuario pide una alternativa o cambia una preferencia | caso `preference_change` (3 turnos); «otra opción» y color descartado (`tests/agent/test_assistant.py`) | Agustín | listo (offline) |
| 2 | Recuperar fichas y guías con RAG | `conformance.sources`; recall, precision y MRR; juez `relevant_evidence` | Jesús + Agustín | listo (offline); juez corrido en el piloto (calibración sin firmar, #48) |
| 3 | Verificar talle, stock y precio contra una fuente estructurada | `conformance.real_products`, `conformance.stock_checked`, `checks.viable_combination` | Agustín | listo (offline) |
| 3 | Si nada es viable, identificar la restricción y preguntar qué cambio acepta | caso `unmet_constraint`: `checks.decisions`, `checks.no_products`, `checks.constraint` | Agustín | listo (offline) |
| 4 | Distinguir prendas propias de productos del catálogo | `checks.own_garments`; juez `separates_own_garments` | Agustín | listo (offline); juez corrido en el piloto (calibración sin firmar, #48) |
| 4 | Mostrar id, talle disponible y precio de cada producto | `conformance.real_products`; tabla de la página | Agustín | listo |
| 4 | Explicar cómo el conjunto responde al evento y a las preferencias | juez `explains_fit` | Agustín | explicación lista (LLM o plantilla); juez corrido en el piloto (calibración sin firmar, #48) |
| Ext. | Ordenar candidatos con un puntaje de compatibilidad | `Turn.rankings`, `Turn.candidates`; `conformance.rankings` | Agustín | listo |
| Ext. | Comparar el ordenamiento con la búsqueda semántica | τ de Kendall, NDCG de estilo y de utilidad, % con el primero viable | Matías | listo: semántico 0% vs. híbrido 100% |
| Ext. | Análisis de explicaciones o fairness | cobertura del catálogo por talle; puntajes por candidato (pestaña Ranking de la página) | Matías + Agustín | listo |

## Requisitos comunes

| Requisito | Verificación o entregable | Dueño | Estado |
| --- | --- | --- | --- |
| Desarrollar en Python; indicar qué función cumple cada framework y justificar alternativas | `docs/INFORME.md` §4, ADR-0009 | Agustín | listo, a la espera del acuerdo del equipo |
| Documentar el corpus y la estrategia de recuperación | `docs/INFRA.md`, `docs/RAG.md` (incluye guías por faceta) | Jesús | listo |
| Identificar las fuentes que respaldan la respuesta | `Turn.citations`; `conformance.sources` | Agustín | listo |
| Contemplar la evidencia insuficiente | caso `insufficient_evidence` | Agustín | listo (offline) |
| Documentar la procedencia de los datos | `data/README.md` | Matías | listo |
| Documentar el almacenamiento de los datos | `docs/INFRA.md`, ADR-0007, `docs/INFORME.md` §2 | Jesús | listo |
| Persistencia: qué operación concreta resuelve | guardar y restaurar conversaciones (`src/api/sessions.py`, `tests/api/test_sessions.py`) | Agustín | listo |

## Evaluación y validación

| Requisito | Verificación o entregable | Dueño | Estado |
| --- | --- | --- | --- |
| Validar al menos cinco casos | `eval/fixtures/cases.json` | Matías | listo |
| Registrar por caso entrada, esperado, salida observada y resultado | `eval/results/delivery/report.md` y `results.json` (agente real, 3 repeticiones) | Matías + Agustín | listo (offline): 5/5 |
| Evaluar si recuperó evidencia pertinente | métricas de retrieval; `context_precision` y `context_recall` (RAGAS, DeepEval y por ids); juez `relevant_evidence` | Matías | determinista listo; juez corrido en el piloto con `gpt-6-luna` (calibración sin firmar, #48) |
| Evaluar si la respuesta se apoya en la evidencia | `conformance.*`; `faithfulness` (RAGAS, DeepEval y juez `grounded_answer`) | Matías | determinista listo; juez corrido en el piloto con `gpt-6-luna` (calibración sin firmar, #48) |
| Evaluar si eligió la acción adecuada | `checks.decisions`; juez `right_action` | Matías | determinista listo; juez corrido en el piloto con `gpt-6-luna` (calibración sin firmar, #48) |
| Verificar talle, stock y presupuesto | `conformance.real_products`, `checks.viable_combination` | Matías | listo |
| LLM evaluador: informar modelo y prompt o rúbrica | `JUDGE_MODEL=gpt-6-luna`, con `reasoning_effort` `none` (ADR-0011), `eval/judge/prompt.md`, `rubric.md`, `run_judge.py` | Matías | listo |
| LLM evaluador: revisar a mano al menos una evaluación | `eval/judge/manual_review.md` | Matías | **pendiente** (requiere `JUDGE_API_KEY`) |
| Indicar qué función cumple cada framework (evaluación) | ADR-0011; sección «Semantic metrics» de `judge.md` | Matías | listo: piloto `main-groq-pilot-20261201` (5 casos, 1 repetición) |
| Informar al menos un hallazgo concreto | `docs/INFORME.md` §6 | en conjunto | listo: 4 hallazgos |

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
| Informe: problema, usuarios, alcance, fuentes y decisiones | `docs/INFORME.md` | en conjunto | borrador |
| Informe: diagrama del flujo | `docs/INFORME.md` §3 (Mermaid) | Agustín | listo |
| Informe: casos evaluados, resultados y archivos | `docs/INFORME.md` §5, `eval/results/delivery/` | en conjunto | listo (offline) |
| Informe: limitaciones | `docs/INFORME.md` §8 | en conjunto | borrador |

## Decisiones abiertas

- **Acuerdo del equipo** sobre el contrato (revisión 2) y los ADR 0005–0009.
- **Corrida con LLM:** con `GROQ_API_KEY`, `python eval/run_benchmark.py --assistant src.agent:OutfitAssistant --repetitions 3 --run-id delivery-llm`, y después el juez, que necesita `JUDGE_API_KEY`. El modelo del agente está en *preview* (ADR-0008).
- **Etiquetas sin revisión humana:** las relevancias de estilo de `cases.json` y `eval/judge/calibration.json`.
- **Fecha de entrega e hitos:** no figuran en el repo.

## Limitaciones de la evaluación

- Cinco casos y un corpus de 25 documentos: las métricas de retrieval y de ranking son indicativas, no estadísticas.
- El oráculo modela un evento (`night_wedding`) y una prenda buscada (`jacket`) con complementos.
- La fairness mide lo que ofrece el catálogo por talle, no cómo trata el agente a cada grupo.
- El juez LLM y las métricas de RAGAS y DeepEval corrieron sobre una sola repetición del piloto `main-groq-pilot-20261201` (5 casos), con `gpt-6-luna`. Las etiquetas de calibración del juez siguen sin firmar (#48), así que sus veredictos son indicativos. Con `gpt-6-luna`, `right_action` da por incorrecto pedir el talle o declinar por falta de evidencia (ADR-0011).
- El seed no tiene datos de co-compra: "usuarios similares" no se puede implementar ni evaluar sin ampliarlo.
