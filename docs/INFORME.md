# Informe · Asistente conversacional para elegir un vestuario

TP grupal · Diplomatura en IA · Módulo 6 · Tema 2. Equipo: Matías (evaluación), Jesús (datos y RAG) y Agustín (chatbot).

> **Estado: borrador.** El benchmark offline de la v2 aprobó los cinco casos en tres repeticiones. Se volvió a ejecutar sobre el código de `feature/chatbot` con el mismo resultado. La corrida final con Groq y la revisión humana siguen pendientes; el juez ya se calibró y juzgó un piloto (sección 7).

## 1. Problema, usuarios y alcance

**Problema.** Una persona que va a una fiesta quiere completar su vestuario con lo que vende una tienda, sin descartar lo que ya tiene. Un buscador común no sabe que el saco tiene que combinar con *su* pantalón, que tiene que estar en *su* talle y entrar en *su* presupuesto, y que si nada cumple todo hay que decirle qué ceder.

**Usuarios.** El cliente de la tienda, que conversa en español rioplatense. Secundariamente, quien atiende la tienda y quiere ver por qué el asistente recomendó algo: cada decisión queda en la traza y se ve en la página.

**Alcance de la prueba de concepto.**

- El benchmark usa casamientos de noche. El catálogo de instalación cubre además ocasiones como casamientos de día, cócteles y oficina. Si el usuario menciona un casamiento sin horario, el asistente pregunta si es de día o de noche antes de buscar opciones.
- Se pueden comprar sacos, camisas, pantalones y zapatos por separado o en conjunto. El usuario puede fijar prendas u opciones completas y pedir alternativas de una categoría sin perder las demás selecciones.
- Restricciones: talle con stock, presupuesto total, color pedido, ocasión y temporada (hemisferio sur).
- Datos sintéticos. El benchmark usa 17 productos y 8 guías. La instalación usa 200 productos y 15 guías.

## 2. Fuentes de datos y almacenamiento

| Fuente | Contenido | Dónde vive | Para qué |
| --- | --- | --- | --- |
| `catalog.json` | 17 productos en el benchmark y 200 en la instalación: id, nombre, color, precio, stock por talle, aptitud, temporada y descripción | SQLite `storage/full/outfit.db` (tablas `products`, `stock`) y la descripción en Chroma | `check_stock(sku, talle)` y las restricciones (fuente estructurada); la ficha es parte del corpus RAG |
| `guides.json` | 8 guías en el benchmark y 15 en la instalación | Chroma `storage/full/chroma/` | Evidencia para la ocasión, la temporada y la combinación |
| `data/profiles.json` | 2 perfiles: colores habituales y rango de precio | se lee del JSON | Etapa `profile` (personalización) |
| `data/popularity.json` | unidades vendidas en 90 días | se lee del JSON | Etapa `profile` para usuarios nuevos |

`python run.py` valida los datos y genera las bases que falten a partir de `data/full/`. Con `python run.py --seed` usa los datos de `data/` y guarda las bases en `storage/`.

**Persistencia de conversaciones.** Cada conversación (el estado del contrato como documento JSON y cada turno) se guarda en `storage/full/conversations.db` (`storage/conversations.db` con `--seed`) (`src/api/sessions.py`). La operación concreta que resuelve es **guardar y restaurar el estado de una conversación**: la página lleva el id en la dirección (`?chat=…`) y, al recargar o reiniciar, la recupera y sigue (verificado reiniciando la API a mitad de una conversación y pidiendo «otra opción» después). Se usó SQLite y no una base NoSQL porque ya era parte del stack y no agrega un servicio; el estado se guarda como documento, así que pasar a MongoDB o Redis es cambiar `SessionStore`.

## 3. Diagrama del flujo

```mermaid
flowchart TD
    U([Mensaje del usuario]) --> UR["understand_request<br/>reglas + LLM structured output<br/>validación · contexto acumulado"]
    UR -->|"no se sabe el evento"| GR
    UR --> R["retrieval (RAG, Chroma)<br/>fichas por prenda + guías por faceta<br/>evidencia: similitud del evento ≥ 0,55"]
    R -->|"evento no cubierto o<br/>prenda que el catálogo no tiene"| NE[/no_evidence/]
    R -->|"falta el talle"| CL[/clarify/]
    R --> P["profile<br/>historial (U-2041, U-3187) o popularidad"]
    P --> S["stock<br/>check_stock(sku, talle) en SQLite<br/>por cada candidato"]
    S --> RK["ranking<br/>restricciones duras filtran<br/>híbrido = contexto + perfil + popularidad"]
    RK -->|"hay combinación viable"| RE[/recommend/]
    RK -->|"ninguna viable"| AC[/ask_change<br/>restricción más negociable/]
    RK -->|"prenda sin candidatos"| NE
    NE --> GR
    CL --> GR
    RE --> GR
    AC --> GR
    GR["generate_response<br/>productos, precios y total: desde la base<br/>explicación: LLM (Groq) o plantilla<br/>citas: guías + fichas recomendadas"] --> T([Turn: respuesta + traza])
```

Arquitectura de ejecución (`python run.py`):

```mermaid
flowchart LR
    B["src.infra.build<br/>(si falta storage/)"] --> API
    subgraph API["API FastAPI :8000"]
        A[OutfitAssistant<br/>LangGraph] --> DB[(SQLite)]
        A --> CH[(Chroma)]
        A -.-> G[Groq LLM]
    end
    UI["Página Streamlit :8501"] -->|HTTP| API
    BM["eval/run_benchmark.py"] -->|"new_state / run_turn"| A
```

## 4. Decisiones de implementación

| Framework o pieza | Qué función cumple | Dónde |
| --- | --- | --- |
| **LangGraph** | Orquesta el turno: seis nodos (las etapas canónicas) y aristas condicionales que implementan las decisiones y su precedencia | `src/agent/graph.py` (ADR-0009) |
| **LangChain** | Interfaz con el LLM (`ChatGroq`), salida estructurada con Pydantic para leer el pedido y el prompt RAG para explicar | `src/agent/understanding.py`, `src/rag/generator.py` |
| **Groq** | Modelo del agente `qwen/qwen3.8-27b` (`AGENT_MODEL`) | ADR-0008 |
| **OpenAI** | Modelo juez `gpt-6-luna` (`JUDGE_MODEL`), de otra familia que el agente, para el juez propio, RAGAS y DeepEval | ADR-0011, `eval/judge/run_judge.py` |
| **RAGAS y DeepEval** | Métricas semánticas por etapa: RAGAS mide al retriever (`context_precision`, `context_recall`) y al generador (`faithfulness`, `answer_relevancy`); DeepEval, lo mismo y el uso de herramientas (`tool_correctness`) | ADR-0011, `eval/metrics/frameworks.py` |
| **Chroma + sentence-transformers** | Índice vectorial (coseno, `paraphrase-multilingual-MiniLM-L12-v2`) con filtros de metadatos | `src/infra/corpus_index.py` (ADR-0007) |
| **SQLite** | Fuente estructurada de stock y precio, abierta en solo lectura | `src/infra/stock_db.py` |
| **FastAPI + Streamlit** | Acceso para la cátedra: API de sesiones y página Streamlit | `src/api/`, `src/ui/`, `run.py` |
| **DeepAgents** | No se usa: el flujo es corto y de etapas fijas, y un agente que planifica podría saltarse `check_stock` (ADR-0009) | — |

Decisiones principales:

1. **El LLM lee y explica; el grafo decide; la base pone los números.** La parte verificable de la respuesta (IDs, talle, stock, precio, total, prendas propias y fuentes) se escribe desde `check_stock`. El LLM solo redacta el "por qué combina". Es el requisito de "respuestas que el usuario pueda verificar" llevado al código.
2. **Lectura doble del pedido con validación.** Las reglas son exactas en los formatos y el LLM entiende paráfrasis. Lo que propone el LLM pasa por una validación: una temporada inferida ("playa" → verano) se descarta si el mensaje no nombra la estación ni el mes.
3. **RAG con guías por faceta (multi-consulta).** Ver hallazgo 2.
4. **Ranking híbrido con restricciones duras** (ADR-0005): las restricciones filtran y el puntaje `0,6·contexto + 0,24·perfil + 0,16·popularidad` ordena (sin historial: `0,75·contexto + 0,25·popularidad`). Si nada es viable, se nombra la restricción que, relajada sola, habilita una combinación, eligiendo la más negociable: presupuesto > color > temporada > talle > ocasión.
5. **LLM opcional.** Sin clave, o si una llamada falla, responden reglas y plantillas. La cátedra puede probarlo sin cuenta de Groq.

## 5. Evaluación

**Mecanismo.** Benchmark de 5 casos (`eval/fixtures/cases.json`) que se reproducen turno a turno contra el agente real mediante el harness, que nunca le pasa el caso al agente. Cada caso se valida con:

- 10 invariantes del contrato: productos reales, `check_stock` que respalda cada producto, citas recuperadas, etapas, etc.;
- checks del caso contra el esperado escrito a mano: decisión de cada turno, los 6 slots del contexto, viabilidad de la combinación, prendas propias, citas y restricción nombrada;
- métricas de recuperación (recall, precision, MRR) y de ordenamiento (NDCG de estilo y de utilidad, τ de Kendall, % de consultas con el primer candidato viable);
- un juez LLM para lo que el código no puede juzgar: la prosa (`eval/judge/`).

**Resultados** (`eval/results/v2-offline/report.md`, 3 repeticiones, modo offline):

| Caso | Entrada (resumen) | Esperado | Observado | Resultado |
| --- | --- | --- | --- | --- |
| `typical_case` | Casamiento de noche en enero, pantalón negro → talle 50, $280.000, camisa M → zapatos | clarify → recommend → recommend; combinación viable; cita GUIA-07/12/03 | clarify → recommend → recommend; SAC-0388 + CAM-1102 = $253.400 (la preferida) | 3/3 ✔ |
| `missing_data` | Casamiento de noche en verano, sin talle | clarify pidiendo `sizes`, sin llamadas a herramientas | clarify pidiendo `sizes` y `budget`, 0 llamadas | 3/3 ✔ |
| `insufficient_evidence` | "gala de disfraces espacial en la playa" | no_evidence, sin recomendación, temporada nula | no_evidence (similitud del evento 0,48 < 0,55) | 3/3 ✔ |
| `unmet_constraint` | Talle 56, $120.000, usuario nuevo | ask_change bloqueado por `budget` (o `season`) | ask_change por `budget`: "opciones desde $134.000" | 3/3 ✔ |
| `preference_change` | Talle 50 + camisa M → "verde oscuro" → $230.000 | contexto conservado; SAC-0451 + CAM-1150 | SAC-0388 → SAC-0451 + CAM-1102 → SAC-0451 + CAM-1150 = $227.900 | 3/3 ✔ |

Archivos de la validación: `eval/fixtures/cases.json` (entradas y esperados), `eval/results/v2-offline/traces.json` (salidas observadas, turno por turno), `results.json` (cada check) y `report.md` (la tabla entrada / esperado / observado / validación del enunciado).

**Recuperación (turno final).** El recall de los contextos relevantes es 1,00 en `typical_case` y `preference_change` y 0,83 en `unmet_constraint`. La precisión es baja a propósito (0,28–0,39): se traen 8 sacos por consulta para que el ranking tenga candidatos (`docs/RAG.md`, decisión 4).

**Ordenamiento.** El NDCG de utilidad@5 (relevancia de estilo, pero 0 si no se puede comprar) es 1,00 para el híbrido contra 0,50 en el caso típico y 1,00 en el cambio de preferencia para el semántico.

## 6. Hallazgos

1. **Viabilidad del primer candidato.** En el caso típico, el orden semántico ubica primero a SAC-0417, agotado en talle 50. En el cambio de preferencia, la v2 interpreta la preferencia por verde como una selección y ordena un único saco. De los dos casos con una opción viable, el orden semántico acierta en uno y el híbrido en ambos.
2. **Una sola consulta RAG no trae todas las guías necesarias.** Con el pedido completo como consulta ("saco y camisa para casamiento de noche en verano con pantalón negro…"), las guías recuperadas eran GUIA-07, GUIA-18 (casual de fin de semana) y GUIA-05 (evento de día). Faltaban la de pantalón negro (GUIA-12) y la de telas de verano (GUIA-03), así que el check `citations` del benchmark no podía aprobar: no se puede citar lo que no se recuperó. Nuestra hipótesis: el embedding de una consulta larga queda dominado por su parte más larga. Se resolvió con una consulta por faceta (evento, "qué telas usar en verano", "colores que combinan con pantalón negro"), que encuentra cada guía con similitud 0,66–0,70 y deja afuera las irrelevantes por umbral (`docs/RAG.md`).
3. **El catálogo no atiende igual a todos los talles** (*fairness* por talle, independiente del agente). Para un casamiento de noche en verano, el talle 54 no tiene ningún saco viable a ningún presupuesto, y con $120.000 no hay saco viable en ningún talle. El asistente no puede compensarlo, pero sí lo dice: el caso `unmet_constraint` nombra el presupuesto y las opciones que habría al relajarlo.
4. **Un LLM como único lector del pedido pierde datos.** La versión Codex del chatbot (solo LLM) dio 4/5 en el benchmark con Groq: en `typical_case` no registró los zapatos del tercer turno («Estos son los zapatos (Oxford negros, formales)») y falló el check duro del contexto. La versión unificada lee con reglas y con el LLM y valida la combinación; offline aprueba 5/5 (`docs/COMPARACION.md`).
5. **Latencia.** El benchmark offline de la v2 registró una mediana de 38 ms por turno y un máximo de 3,3 s. La API inicia el agente antes de que `run.py` levante la página.

## 7. Juez LLM

- Modelo juez: `gpt-6-luna` (`JUDGE_MODEL`) en OpenAI, a temperatura 0 con `reasoning_effort` `none` (ADR-0011). Es de otra familia que el agente (`AGENT_MODEL=qwen/qwen3.8-27b`); `run_judge.py` se niega a correr si comparten familia según la tabla `MODEL_FAMILIES`, y también ante un modelo que la tabla no conoce.
- Prompt y rúbrica: `eval/judge/prompt.md` y `eval/judge/rubric.md` (versión 1), con cinco criterios: evidencia pertinente, respuesta fundada, acción adecuada, explica la adecuación y distingue prendas propias.
- **Pendiente (#48).** El 2026-12-01 el juez se calibró (etiquetas sin firmar) y juzgó el piloto `main-groq-pilot-20261201` (ADR-0011). Quedan la corrida final con LLM, su juicio y el cotejo humano con la [valoración preliminar](../eval/judge/manual_review.md).

## 8. Limitaciones

- **Datos sintéticos y chicos:** 25 documentos y 5 casos. Las métricas indican un orden de magnitud, no una distribución.
- **Cobertura de eventos.** Depende de las guías disponibles y de las ocasiones declaradas en los productos. El benchmark usa casamientos de noche.
- **Las reglas de lectura tienen vocabulario finito.** Sin LLM, una paráfrasis fuera de ese vocabulario ("uso el cincuenta") no se lee y el asistente vuelve a preguntar.
- **Umbral de evidencia en zona gris:** "casamiento de día" puntúa alto contra la guía de casamiento de noche, y "cóctel" a secas puntúa bajo (`docs/RAG.md`).
- **El texto del LLM varía entre corridas** aunque la temperatura sea 0. La decisión, los productos y las citas no dependen de él.
- **Conversaciones en una base local:** no hay usuarios ni autenticación; quien tenga la dirección de una conversación la ve.
- **Personalización simple:** colores y rango de precio del perfil; no hay datos de co-compra para "usuarios similares".
- **Sin revisión humana todavía** de las etiquetas de calibración del juez y de las relevancias de estilo de los casos.

## 9. Reproducción

El [README](../README.md#inicio-rápido-desde-una-copia-limpia) contiene los comandos de instalación y arranque desde el repositorio original. Para la prueba del catálogo completo, elegí un saco y un pantalón, pedí camisas blancas y seleccioná una opción. Al pedir zapatos, las tres prendas elegidas quedan fijas mientras varía el calzado.
