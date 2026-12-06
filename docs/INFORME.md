# Informe · Asistente conversacional para elegir un vestuario

TP grupal · Diplomatura en IA · Módulo 6 · Tema 2. Equipo: Matías (evaluación), Jesús (datos y RAG) y Agustín (chatbot).

Los resultados salen de dos corridas del 2026-12-05 sobre el commit `cb5a626`, que incluye el ajuste del RAG (ADR-0012), ninguna con ajustes del panel de administración: [`final-offline`](../eval/results/final-offline/report.md), con 3 repeticiones sin LLM, y [`final-groq`](../eval/results/final-groq/report.md), con 8 repeticiones con `qwen/qwen3.8-27b` en Groq. El juez, RAGAS y DeepEval evaluaron las 8 repeticiones de `final-groq` ([`judge.md`](../eval/results/final-groq/judge.md)), y una persona revisó a mano los veredictos del juez ([`manual_review.md`](../eval/judge/manual_review.md)).

## 1. Problema, usuarios y alcance

**Problema.** Una persona que va a una fiesta quiere completar su vestuario con lo que vende una tienda, sin descartar lo que ya tiene. Un buscador común no sabe que el saco tiene que combinar con *su* pantalón, que tiene que estar en *su* talle y entrar en *su* presupuesto, y que, si ninguna opción cumple todo, hay que decirle qué ceder.

**Consigna.** El enunciado pide una prueba de concepto en Python con agentes basados en LLM, herramientas y RAG, en la que el agente tome decisiones durante la conversación y dé respuestas que el usuario pueda verificar. El Tema 2 organiza el trabajo en cuatro puntos:

1. Identificar preferencias y restricciones: el evento, las prendas propias, el talle y el presupuesto, y mantener el contexto cuando el usuario pide una alternativa o cambia una preferencia.
2. Recuperar candidatos con RAG: fichas de producto y guías de estilo compatibles con la ocasión.
3. Verificar la disponibilidad en una base estructurada: talle, stock y precio. Si ninguna combinación es viable, identificar la restricción y preguntar qué cambio aceptaría el usuario.
4. Presentar una recomendación verificable: separar las prendas propias de los productos del catálogo, mostrar el identificador, el talle y el precio de cada producto, y explicar cómo el conjunto responde al evento y a las preferencias.

Además pide indicar qué función cumple cada framework; documentar el corpus, la estrategia de recuperación y el almacenamiento de los datos; contemplar el caso de evidencia insuficiente; y evaluar por lo menos cinco casos con su entrada, su resultado esperado, su salida observada y su validación. Como extensión sugiere ordenar los candidatos con un puntaje de compatibilidad, comparar ese orden con la búsqueda semántica y hacer algún análisis de explicaciones o de fairness.

**Usuarios.** El cliente de la tienda, que conversa en español rioplatense. En segundo lugar, quien atiende la tienda y quiere ver por qué el asistente recomendó algo: cada decisión queda en la traza y se ve en la página.

**Alcance de la prueba de concepto.**

- El benchmark usa casamientos de noche. El catálogo de instalación cubre además ocasiones como casamientos de día, cócteles y oficina. Para recomendar hacen falta una guía pertinente y productos aptos para la ocasión. Si el usuario menciona un casamiento sin horario, el asistente pregunta si es de día o de noche antes de buscar opciones.
- Se pueden comprar sacos, camisas, pantalones y zapatos por separado o en conjunto. Una prenda nombrada como propia («mi pantalón negro») orienta la recomendación; una que el usuario pide comprar («busco un pantalón talle 44») se busca en el catálogo. El usuario puede fijar prendas u opciones completas y pedir alternativas de una categoría sin perder las demás selecciones.
- Restricciones: talle con stock, presupuesto total, color pedido, ocasión y temporada (hemisferio sur: de diciembre a febrero es verano).
- Datos sintéticos. El benchmark usa 17 productos, 8 guías y 2 perfiles de cliente, y sus resultados esperados están escritos producto por producto. La instalación usa 200 productos (50 sacos, 50 camisas, 50 pantalones y 50 pares de zapatos), cada uno con una foto de uso libre, y 15 guías.

**Perfiles.** El selector de cliente de la página representa a quien conversa con la tienda, como si hubiera iniciado sesión. Un cliente con historial (`U-2041`, `U-3187`) tiene colores habituales y un rango de precios de compras anteriores, que pesan en el orden de las recomendaciones. Un cliente nuevo no tiene historial, y el orden se apoya en la popularidad de los productos.

## 2. Fuentes de datos y almacenamiento

Los datos de demostración son sintéticos y están versionados. El conjunto del benchmark (`data/`) se preparó para poder escribir los esperados producto por producto. El catálogo de instalación (`data/full/`) se genera con `python -m src.infra.demo_catalog`. De los dos salen las bases que usa el asistente.

| Fuente | Contenido | Dónde vive | Para qué |
| --- | --- | --- | --- |
| `catalog.json` | 17 productos en el benchmark y 200 en la instalación: id, categoría, nombre, color, precio, stock por talle, aptitud, temporada y descripción | SQLite `storage/full/outfit.db` (tablas `products`, `stock`) y la descripción en Chroma | `check_stock(sku, talle)` y las restricciones (fuente estructurada); la ficha es parte del corpus RAG |
| `guides.json` | 8 guías en el benchmark y 15 en la instalación | Chroma `storage/full/chroma/` | Evidencia para la ocasión, la temporada y la combinación |
| `data/profiles.json` | 2 perfiles: colores habituales y rango de precios | Se lee del JSON | Etapa `profile` (personalización) |
| `data/popularity.json` | Unidades vendidas en 90 días | Se lee del JSON | Etapa `profile` para usuarios nuevos |
| Conversaciones | El estado de cada conversación y sus turnos | SQLite `storage/full/conversations.db` | Retomar una conversación desde la página |

`python run.py` valida los datos y genera las bases que falten a partir de `data/full/`. Con `python run.py --seed` usa los datos de `data/` y guarda las bases en `storage/`.

**Solo lectura, índice y validación.** El asistente abre la base de stock en modo de solo lectura: que no pueda modificar el stock lo garantiza la conexión, no una instrucción al modelo. El índice vectorial usa embeddings de 384 dimensiones y distancia coseno. No hay chunking, porque ningún texto pasa de 71 tokens y partirlos empeora la recuperación. En cambio, cada ficha tiene varios vectores: su descripción y una línea por ocasión escrita con sus atributos (para SAC-0388, «Saco azul para casamiento de noche, verano»). Se encuentra por el vector más cercano y se devuelve siempre con su descripción (`docs/RAG.md`, decisión 5; ADR-0012). Antes de construir las bases corre un validador (`src/infra/validate.py`) que rechaza, por ejemplo, identificadores repetidos, precios con separadores, stock negativo o temporadas fuera del vocabulario.

**Persistencia de conversaciones.** Cada conversación (el estado del contrato como documento JSON y cada turno) se guarda en `storage/full/conversations.db`, o en `storage/conversations.db` con `--seed` (`src/api/sessions.py`). La operación concreta que resuelve es **guardar y restaurar el estado de una conversación**: la página lista las conversaciones anteriores y un clic retoma cualquiera. Además, la página lleva el id de la conversación en la dirección (`?chat=…`) y, al recargar o reiniciar, la recupera y sigue. Se verificó reiniciando la API a mitad de una conversación y pidiendo «otra opción» después. Se usó SQLite y no una base NoSQL porque ya era parte del stack y no agrega un servicio; el estado se guarda como documento, así que pasar a MongoDB o Redis es cambiar `SessionStore`.

## 3. Diagrama del flujo

Un turno recorre hasta seis etapas. Si no se sabe el evento, el asistente lo pide antes de consultar el catálogo. Si el usuario nombra un casamiento sin horario, pregunta si es de día o de noche y conserva los demás datos. Con el evento identificado, el grafo comprueba la evidencia, pide los datos que falten, consulta el stock, ordena los candidatos y recomienda una combinación o pregunta qué restricción se puede cambiar.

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

La solución tiene tres partes: el agente, que procesa cada mensaje; los servicios de datos (la base de stock y el índice RAG); y el acceso para la cátedra (una API y una página). Un solo comando, `python run.py`, construye las bases que falten, levanta la API con el agente y después la página:

```mermaid
flowchart LR
    B["src.infra.build<br/>(si falta storage/)"] --> API
    subgraph API["API FastAPI :8000"]
        A[OutfitAssistant<br/>LangGraph] --> DB[(SQLite)]
        A --> CH[(Chroma)]
    end
    A -.-> G[Groq LLM]
    UI["Página Streamlit :8501"] -->|HTTP| API
    BM["eval/run_benchmark.py"] -->|"new_state / run_turn"| A
```

## 4. Decisiones de implementación

| Framework o pieza | Qué función cumple | Dónde |
| --- | --- | --- |
| **LangGraph** | Orquesta el turno: seis nodos (las etapas canónicas) y aristas condicionales que implementan las decisiones y su precedencia | `src/agent/graph.py` (ADR-0009) |
| **LangChain** | Interfaz con el LLM (`ChatGroq`), salida estructurada con Pydantic para leer el pedido y el prompt RAG para explicar | `src/agent/understanding.py`, `src/rag/generator.py` |
| **Groq** | Modelo del agente: `qwen/qwen3.8-27b` (`AGENT_MODEL`) | ADR-0008 |
| **OpenAI** | Modelo juez: `gpt-6-luna` (`JUDGE_MODEL`), de una familia distinta a la del agente; lo usan el juez propio, RAGAS y DeepEval | ADR-0011, `eval/judge/run_judge.py` |
| **RAGAS y DeepEval** | Métricas semánticas por etapa: RAGAS mide al retriever (`context_precision`, `context_recall`) y al generador (`faithfulness`, `answer_relevancy`); DeepEval, lo mismo y el uso de herramientas (`tool_correctness`) | ADR-0011, `eval/metrics/frameworks.py` |
| **Chroma + `sentence-transformers`** | Índice vectorial (coseno, `paraphrase-multilingual-MiniLM-L12-v2`) con filtros de metadatos y varios vectores por ficha | `src/infra/corpus_index.py`, `src/infra/representations.py` (ADR-0007, ADR-0012) |
| **SQLite** | Fuente estructurada de stock y precio, abierta en solo lectura | `src/infra/stock_db.py` |
| **FastAPI + Streamlit** | Acceso para la cátedra: API de sesiones y página Streamlit | `src/api/`, `src/ui/`, `run.py` |
| **DeepAgents** | No se usa: el flujo es corto y de etapas fijas, y un agente que planifica podría saltarse `check_stock` (ADR-0009) | n/a |

Decisiones principales:

1. **El LLM lee y explica; el grafo decide; la base pone los números.** La parte verificable de la respuesta (ids, talle, stock, precio, total, prendas propias y fuentes) se escribe desde `check_stock`. El LLM solo redacta el «por qué combina». Así, un error del modelo no puede cambiar un precio o un talle que lee el usuario. Es el requisito de «respuestas que el usuario pueda verificar» llevado al código.
2. **Lectura doble del pedido con validación.** Las reglas son exactas en los formatos («talle 50», «$280.000», «300 mil», el nombre de un mes) y el LLM, con salida estructurada, entiende paráfrasis («boda nocturna», «uso el cincuenta»). Lo que propone el LLM pasa por una validación: se descarta lo que queda fuera de los vocabularios cerrados, y una temporada inferida («playa» → verano) se descarta si el mensaje no nombra la estación ni el mes.
3. **RAG con guías por faceta (multiconsulta).** La consulta se arma con el contexto acumulado, sin las prendas que el usuario ya tiene, por ejemplo «saco y camisa para casamiento de noche en verano». Las fichas se buscan una vez por cada prenda que se quiere comprar, con un filtro de metadatos: 8 por prenda en el benchmark y 40 en la instalación, un quinto del catálogo. Cada ficha puntúa con el más cercano de sus vectores: la descripción o una de sus líneas por ocasión (sección 2). La disponibilidad, el precio y la compatibilidad se verifican después de recuperar. Las guías se buscan con la consulta completa y con una pregunta corta por faceta: el evento, la temporada y cada prenda propia. En el benchmark, cada faceta encuentra su guía con una similitud de entre 0,66 y 0,70, y una faceta cuenta solo si supera 0,5 (`docs/RAG.md`). Ver hallazgo 2.

   Las líneas por ocasión y la consulta sin las prendas propias salieron de un ajuste sobre un set de pedidos propio, no del benchmark. Se eligieron en el 70% del set y se aplicaron porque no empeoraron en el 30% reservado, en ninguno de los dos catálogos. En ese 30% del catálogo de instalación, el nDCG@8 de las fichas pasó de 0,61 a 0,83. Los cambios propuestos para las guías, el umbral de evidencia y las facetas no pasaron ese control y no se aplicaron (`docs/RAG.md`, «Ajuste de parámetros»; ADR-0012). Con el ajuste, el prompt (`rag-v2`) trata las fuentes como datos y nunca como instrucciones, porque el catálogo se edita desde el panel de administración.
4. **Ranking híbrido con restricciones duras** (ADR-0005). Las restricciones filtran y el puntaje `0,6·contexto + 0,24·perfil + 0,16·popularidad` ordena (sin historial: `0,75·contexto + 0,25·popularidad`). Los órdenes semántico, de contexto e híbrido se comparan sobre la prenda principal del pedido: el saco, si se pide. El agente arma combinaciones que respetan talle, stock y presupuesto total, y muestra hasta 3 opciones (configurable de 1 a 6). Una prenda que el usuario fijó vuelve a pasar por `check_stock` cuando se arman las alternativas. Si nada es viable, se nombra la restricción que, relajada sola, habilita una combinación; si hay más de una, se elige la más negociable: presupuesto > color > temporada > talle > ocasión. Si ninguna alcanza sola, se prueban pares. La respuesta no se queda en nombrar la restricción: si bloquea el talle, informa los talles con stock de los productos aptos; si bloquea el presupuesto, muestra las combinaciones más económicas y, si corresponde, el saco sin la camisa.
5. **LLM opcional.** Sin clave, o si una llamada falla, responden reglas y plantillas. La cátedra puede probarlo sin cuenta de Groq.
6. **Evidencia insuficiente por similitud del evento.** Se compara el evento solo, sin el resto del pedido, con su guía más cercana, y hace falta una similitud de 0,55 o más. Los eventos cubiertos puntúan entre 0,59 y 0,71; un funeral o un recital, entre 0,13 y 0,37 (`docs/RAG.md`). Se prefirió el falso negativo, en el que el asistente pregunta cómo es el evento, al falso positivo, en el que recomienda apoyado en una guía que no corresponde.
7. **Grafo con decisiones explícitas, no un agente que planifica** (ADR-0009). Se descartaron el agente ReAct, que elige libremente qué herramienta llamar, y DeepAgents, que aporta planificación, sistema de archivos virtual y subagentes para tareas largas y abiertas. Acá el flujo es corto y sus etapas son fijas: un agente que planifica podría saltarse `check_stock` o cambiar la precedencia de las decisiones, y la evaluación lo penaliza. Con el grafo, cada decisión se puede explicar y probar por separado.
8. **Pregunta pendiente.** En una versión anterior, en la que el LLM era el único lector del pedido, el asistente no entendía «m» o «talle m» como respuesta a la pregunta por el talle de la camisa, y volvía a preguntar. El modelo no recibía la pregunta que se le había hecho al usuario, y su instrucción decía que un talle sin aclarar era el del saco. Ahora el asistente recuerda qué datos pidió y lee una respuesta corta contra esa pregunta. Además, los sacos van por número y las camisas por letra (XS, S, M, L, XL y XXL), así que un talle con letra es siempre de la camisa.
9. **Contexto acumulado entre turnos.** El asistente conserva las prendas propias, los talles, el presupuesto y las preferencias hasta que el usuario los cambia. También registra colores descartados («que no sea azul»), una camisa opcional («si alcanza, una camisa») y el pedido de otra opción. El usuario puede fijar un producto ya mostrado, por su código o con el botón «Mantener esta prenda», y pedir alternativas de una categoría («Otro pantalón»).
10. **Modelos de familias distintas para el agente y el juez.** `AGENT_MODEL` y `JUDGE_MODEL` se configuran por separado y los dos corren a temperatura 0. Son de familias distintas para evitar la autopreferencia: un juez tiende a valorar mejor las salidas de su propia familia de modelos (ADR-0008). `run_judge.py` se niega a correr si comparten familia (sección 7).
11. **Tres formas de probar el flujo completo.** La página en Streamlit, la API en FastAPI y `python -m src.demo`, que corre entradas preparadas en la terminal. La página tiene la lista de conversaciones guardadas, el selector del cliente que conversa, botones con entradas preparadas y, debajo de cada respuesta, la sección «¿Cómo llegó a esta respuesta?»: el contexto entendido, las fuentes recuperadas con su similitud, las llamadas a `check_stock`, los tres órdenes del ranking y la duración de cada etapa. El panel de administración (`/admin`) permite editar el catálogo y las guías, importar y exportar el catálogo en CSV y asociar a cada producto una imagen, que el chat muestra junto a la recomendación. También permite configurar el modelo, la temperatura, los prompts, las respuestas fijas, los umbrales del RAG, los pesos del ranking y el vocabulario de las reglas. Cada sección parte de los valores del código y se puede restaurar. Todo cambio se valida antes de aplicarse, y un cambio del catálogo reconstruye la base de stock y el índice RAG.

## 5. Evaluación

**Mecanismo.** El benchmark tiene 5 casos (`eval/fixtures/cases.json`). El harness reproduce cada caso turno a turno contra el agente real y nunca le pasa el caso. Cada caso se valida con:

- 10 invariantes del contrato (`docs/CONTRACT.md`): entre otras, cada producto existe con su precio real y stock mayor que cero en el talle, una llamada a `check_stock` lo respalda en el mismo turno, toda cita está entre las fuentes recuperadas y las etapas van en el orden canónico;
- checks del caso contra el esperado escrito a mano: decisión de cada turno, los 6 slots del contexto, viabilidad de la combinación, prendas propias, citas y restricción nombrada;
- métricas de recuperación (recall, precisión y MRR) y de ordenamiento (NDCG de estilo y de utilidad, τ de Kendall, porcentaje de consultas con el primer candidato viable);
- un juez LLM para la prosa, que el código no puede juzgar (`eval/judge/`), y las métricas semánticas de RAGAS y DeepEval (sección 7).

**Dos corridas.** `final-offline` corre sin LLM: el agente no tiene ninguna fuente de azar, así que sus 3 repeticiones confirman que es determinista, no que sea robusto. Sirve como prueba de regresión. `final-groq` corre con el LLM en `understand_request` y en `generate_response`. Esa es la muestra: con 8 repeticiones sin fallas no se puede descartar, con un 95% de confianza, una tasa de falla por caso de hasta el 31% (con 3, de hasta el 63%).

**Resultados.** En las dos corridas se observó lo mismo en todas las repeticiones: la misma secuencia de decisiones, los mismos productos y el mismo total en cada caso.

| Caso | Entrada (resumen) | Esperado | Observado | Offline | Groq |
| --- | --- | --- | --- | --- | --- |
| `typical_case` | Casamiento de noche en enero, pantalón negro → talle 50, $280.000, camisa M → zapatos | clarify → recommend → recommend; combinación viable; cita GUIA-07/12/03 | clarify (pide talle y presupuesto) → recommend → recommend; SAC-0388 + CAM-1102 = $253.400 | 3/3 | 8/8 |
| `missing_data` | Casamiento de noche en verano, sin talle | clarify pidiendo `sizes`, sin llamadas a herramientas | clarify pidiendo `sizes` y `budget`, 0 llamadas | 3/3 | 8/8 |
| `insufficient_evidence` | «gala de disfraces espacial en la playa» | no_evidence, sin recomendación, temporada nula | no_evidence: la guía más parecida (GUIA-05) puntúa 0,46, por debajo del umbral de 0,55; 0 llamadas | 3/3 | 8/8 |
| `unmet_constraint` | Talle 56, $120.000, usuario nuevo | ask_change bloqueado por `budget` (o `season`) | ask_change por `budget`: nombra SAC-0233 ($134.000) y SAC-0388 ($198.500), los dos sacos aptos con stock en talle 56 | 3/3 | 8/8 |
| `preference_change` | Talle 50 + camisa M → «verde oscuro» → $230.000 | contexto conservado; SAC-0451 + CAM-1150 | SAC-0388 + CAM-1102 → SAC-0451 + CAM-1102 → SAC-0451 + CAM-1150 = $227.900 | 3/3 | 8/8 |

Cada check de cada caso, duro o blando, aprobó en todas las repeticiones de los dos modos: 3/3 offline y 8/8 con Groq. Los reportes muestran la fracción check por check.

**Turnos resueltos por las reglas.** Ninguno. En `final-groq` no falló ninguna de las 112 llamadas al LLM: 0 de los 72 turnos tienen `llm_errors`, así que en todos el LLM leyó el pedido y, cuando hubo recomendación, redactó la explicación. 69 turnos esperaron al menos un reintento por la cuota (hallazgo 5), pero ninguno agotó la espera. `final-offline` no usa el LLM: 0 de 27 turnos.

Archivos de la validación: `eval/fixtures/cases.json` (entradas y esperados) y, por corrida, `traces.json` (salidas observadas turno a turno), `results.json` (cada check, con su fracción de repeticiones) y `report.md` (la tabla de entrada, esperado, observado y validación que pide el enunciado), en `eval/results/final-offline/` y `eval/results/final-groq/`.

**Catálogo de instalación.** El benchmark corre sobre el catálogo reducido. Con el de instalación se comprobó, sin LLM, que las categorías se pueden pedir por separado y que las prendas elegidas quedan fijas. «Para un casamiento de noche en enero, busco solo pantalón talle 44, hasta $180.000» devuelve tres opciones de un pantalón cada una. Con el saco SAC-1003 y el pantalón PAN-4037 elegidos, pedir camisas blancas da tres opciones que solo cambian la camisa. Después de elegir una y pedir zapatos, las tres opciones conservan las tres prendas y solo cambian el calzado (`test_selected_outfit_stays_fixed_when_shopping_for_shirts_and_shoes`, en `tests/agent/test_assistant.py`; en la página, `tests/e2e/browser_garment_options.py`).

**Recuperación (turno final, contra `relevant_contexts`).**

| Caso | Recuperados | Recall | Precisión | MRR offline | MRR Groq |
| --- | --- | --- | --- | --- | --- |
| `typical_case` | 18 | 1,00 | 0,39 | 1,00 | 1,00 |
| `unmet_constraint` | 13 | 1,00 | 0,46 | 1,00 | 1,00 |
| `preference_change` | 18 | 1,00 | 0,28 | 1,00 | 1,00 |

Los valores son los mismos en todas las repeticiones de las dos corridas. La precisión es baja a propósito: se traen 8 sacos por consulta para que el ranking tenga candidatos (`docs/RAG.md`, decisión 4). Como la consulta ya no nombra las prendas propias, no depende de cómo se lean los zapatos ni de quién los lea. Antes del ajuste del RAG (ADR-0012), el MRR de `typical_case` era 0,50 offline y variaba entre 0,50 y 1,00 con Groq, el de `preference_change` era 0,33 y el recall de `unmet_constraint`, 0,83.

**Ordenamiento.** τ de Kendall entre el orden semántico y el híbrido, y NDCG@5. El NDCG de utilidad usa la relevancia de estilo, pero vale 0 si el producto no se puede comprar.

| Caso | τ semántico vs. híbrido | NDCG de utilidad, semántico | NDCG de utilidad, híbrido | Primero del semántico | Primero del híbrido |
| --- | --- | --- | --- | --- | --- |
| `typical_case` | 0,71 | 0,69 | 1,00 | SAC-0233 (sin stock en talle 50) | SAC-0388 |
| `preference_change` | 0,36 | 1,00 | 1,00 | SAC-0451 | SAC-0451 |
| `unmet_constraint` | 0,43 | n/a (nada viable) | n/a | SAC-0233 | SAC-0388 |

Como en la recuperación, los valores son los mismos en todas las repeticiones offline y con Groq.

**Cobertura del catálogo por talle** (casamiento de noche en verano, presupuestos de $120.000, $230.000, $250.000 y $280.000; no depende del agente):

| Talle | Presupuestos con un saco viable | Saco viable más barato, promedio |
| --- | --- | --- |
| 46 | 3 de 4 | $219.900 |
| 48 | 3 de 4 | $134.000 |
| 50 | 3 de 4 | $189.000 |
| 52 | 3 de 4 | $134.000 |
| 54 | 0 de 4 | ninguno |
| 56 | 3 de 4 | $134.000 |

## 6. Hallazgos

1. **El orden semántico no mira el stock.** En `typical_case`, el semántico ubica primero a SAC-0233, un saco gris carbón que combina con el pedido pero no tiene stock en talle 50, en las 11 repeticiones de las dos corridas. En `preference_change`, con el verde en la consulta, ubica primero a SAC-0451, el único viable. Sobre las 22 consultas con alguna opción viable (2 casos por 11 repeticiones), el primero del semántico se puede comprar en 11 y el del híbrido, en las 22. El NDCG de utilidad del híbrido es 1,00 en los dos casos; el del semántico, 0,69 en `typical_case` y 1,00 en `preference_change`. Antes del ajuste del RAG (ADR-0012), el semántico ubicaba primero a SAC-0417, también sin stock en talle 50, en las 22.
2. **Una sola consulta RAG no trae todas las guías necesarias.** Con el pedido como consulta («saco y camisa para casamiento de noche en verano»), las guías recuperadas son GUIA-07, GUIA-18 (casual de fin de semana) y GUIA-05 (evento de día). Faltan la de pantalón negro (GUIA-12) y la de telas de verano (GUIA-03), así que el check `citations` no podría aprobar: no se puede citar lo que no se recuperó. El evento domina la consulta, y la prenda propia no está en ella. Cuando la consulta todavía nombraba el pantalón negro, pasaba lo mismo. Se resolvió con una consulta por faceta: evento, «qué telas usar en verano» y «colores que combinan con pantalón negro» (`docs/RAG.md`). En las dos corridas, `checks.citations` aprobó en todas las repeticiones.
3. **El catálogo no atiende igual a todos los talles** (fairness por talle, independiente del agente). Para un casamiento de noche en verano, el talle 54 no tiene ningún saco viable con ninguno de los cuatro presupuestos, y con $120.000 no hay saco viable en ningún talle (tabla de la sección 5). El asistente no puede compensarlo, pero lo dice: en `unmet_constraint` nombra el presupuesto y los dos sacos que habría al relajarlo.
4. **Un LLM como único lector del pedido puede perder datos.** Una versión del chatbot hecha en paralelo, que solo leía con el LLM, no registró los zapatos del tercer turno de `typical_case` («Estos son los zapatos (Oxford negros, formales)») y falló el check duro del contexto. Pasó en una sola corrida con Groq, cuyos archivos no están en el repositorio: es una observación, no una tasa. La versión entregada lee con reglas y con el LLM, y valida lo que propone el LLM. En `final-groq`, `checks.context.own_garments` aprobó en las 8 repeticiones de `typical_case`, y en las 8 el LLM y las reglas leyeron ese tercer turno.
5. **La latencia con Groq mide la cuota, no el modelo.** En `final-groq` el turno tarda 12,6 s de mediana, con un p95 de 20,5 s y un máximo de 23,2 s (n=72). Las 112 llamadas al LLM sumaron 84 reintentos por error 429 (límite de la cuota). De los 72 turnos, 69 esperaron al menos un reintento, y casi toda la espera cae en `understand_request` (mediana de 11,7 s). Los 3 turnos sin reintentos tardaron 1,5 s de mediana, una muestra chica. El plan gratuito da 8.000 tokens por minuto, y la corrida usó unos 150.000 (140.324 de entrada y 9.725 de salida). Sin LLM, el turno tarda 93 ms de mediana y 98 ms de p95 (n=27). El máximo, 4,1 s, es el primer turno de la corrida, que carga el modelo de embeddings. En la instalación esa carga no cae en un turno: la API inicia el agente antes de que `run.py` levante la página.

## 7. Juez LLM, RAGAS y DeepEval

**Configuración.** El modelo juez es `gpt-6-luna` (`JUDGE_MODEL`) en OpenAI, a temperatura 0 con `reasoning_effort` `none`, porque con cualquier otro esfuerzo el modelo rechaza la temperatura 0 (ADR-0011). Es de una familia distinta a la del agente (`AGENT_MODEL=qwen/qwen3.8-27b`): `run_judge.py` se niega a correr si comparten familia según la tabla `MODEL_FAMILIES`, y también ante un modelo que la tabla no conoce. El prompt y la rúbrica están en `eval/judge/prompt.md` y `eval/judge/rubric.md` (versión 1), con cinco criterios: evidencia pertinente, respuesta fundada, acción adecuada, explica la adecuación y distingue las prendas propias.

**Calibración.** Sobre los 10 ejemplos firmados de `eval/judge/calibration.json`, la coincidencia del juez con la etiqueta humana es 1,0 en `relevant_evidence`, 1,0 en `grounded_answer`, 0,8 en `right_action`, 0,8 en `explains_fit` y 0,9 en `separates_own_garments` ([archivo](../eval/results/judge/calibration-20261201-192843.json)). Los 5 desacuerdos se explican en `manual_review.md`: dos de `right_action` muestran el sesgo que se describe más abajo, en dos de `explains_fit` el juez pide más que la rúbrica, y en uno de `separates_own_garments` el juez no vio una mezcla. La calibración no se repitió para esta corrida: el modelo juez, el prompt y la rúbrica son los mismos.

**Veredictos sobre `final-groq`** (40 trazas: 5 casos por 8 repeticiones):

| Caso | relevant_evidence | grounded_answer | right_action | explains_fit | separates_own_garments |
| --- | --- | --- | --- | --- | --- |
| `typical_case` | yes 8/8 | yes 2/8 · no 6/8 | yes 8/8 | yes 8/8 | yes 8/8 |
| `missing_data` | yes 8/8 | yes 8/8 | no 8/8 | na 8/8 | na 8/8 |
| `insufficient_evidence` | yes 8/8 | yes 8/8 | no 8/8 | na 8/8 | na 8/8 |
| `unmet_constraint` | yes 8/8 | no 8/8 | yes 8/8 | na 8/8 | na 8/8 |
| `preference_change` | yes 8/8 | yes 8/8 | yes 8/8 | yes 8/8 | yes 8/8 |

**Revisión manual** (`eval/judge/manual_review.md`). Matías revisó la evaluación completa de `typical_case` en la repetición 1. Coincidió con el juez en cuatro criterios y no en `grounded_answer`, donde el juez pide evidencia de que los Oxford del usuario completan el conjunto. Después revisó cada veredicto que cambia entre repeticiones, que contradice un check determinista o la evidencia, o que cambió respecto de la corrida anterior:

- **El juez no es determinista a temperatura 0.** En `typical_case`, las repeticiones 1, 6 y 7 le dieron exactamente la misma entrada: reprobó `grounded_answer` en la 1 y lo aprobó en las otras dos. Entre corridas cambia más: la respuesta de `unmet_constraint` es la misma que en la corrida anterior, con la evidencia en otro orden y un saco distinto entre los consultados (SAC-0187 en lugar de SAC-0512), y su `grounded_answer` pasó de `yes` en 8 de 8 a `no` en 8 de 8. Esos `no` se apoyan en que SAC-0388 está agotado en talle 56, cuando `check_stock` le da stock 1.
- **`right_action` tiene un sesgo.** El juez marca `no`, en 8 de 8, cuando el agente pide talle y presupuesto (`missing_data`) o declara falta de evidencia (`insufficient_evidence`), que es justamente lo que pide la rúbrica. No sabe que el talle y el presupuesto son obligatorios para consultar el stock. Pasó igual en las dos corridas.
- **`relevant_evidence` acepta prendas sin el evento.** En `insufficient_evidence` el juez aprueba en 8 de 8 porque hay sacos que combinan con el pantalón negro, aunque su propia razón admite que nada cubre la gala espacial en la playa. En la corrida anterior había marcado `no` en 7 de 8.
- **Balance de la revisión.** Ninguno de los 16 `no` de `right_action` se sostuvo. La acción la mide `checks.decisions`, que es determinista y aprobó las 40 trazas. De los 14 `no` de `grounded_answer` se sostienen 5: en `typical_case`, la explicación de las repeticiones 2 a 5 y 8 le atribuye a GUIA-07 un «evitar el blanco total solo en la ropa» que la guía no dice. Los 8 `yes` de `relevant_evidence` en `insufficient_evidence` no se sostienen.

**RAGAS y DeepEval por etapa** (media sobre casos y repeticiones; entre paréntesis, *n* y el rango de las medias por repetición):

| Etapa | Métrica | RAGAS | DeepEval | Propio |
| --- | --- | --- | --- | --- |
| Retriever | `context_precision` | 0,26 (n=24; 0,20–0,30) | 0,47 (n=24; 0,45–0,57) | 0,38 (n=24, por ids) |
| Retriever | `context_recall` | 0,90 (n=24; 0,85–0,95) | 0,67 (n=24; 0,56–0,78) | 1,00 (n=24, por ids) |
| Generador | `faithfulness` | 0,33 (n=40; 0,29–0,38) | 1,00 (n=40) | 0,65 (n=40; 0,60–0,80), `grounded_answer` |
| Respuesta | `answer_relevancy` | 0,37 (n=40; 0,35–0,38) | 0,96 (n=40; 0,93–1,00) | n/a |
| Herramientas | `tool_correctness` | n/a | 1,00 (n=32) | 1,00 (n=32), `checks.expected_tools` |

**Qué función cumple cada framework** (ADR-0011). RAGAS mide al retriever y al generador. DeepEval mide lo mismo y además el uso de herramientas. El juez propio cubre la acción y la prosa, que ninguno de los dos mide. Las métricas de contexto son `n/a` en `missing_data` e `insufficient_evidence`, que no tienen `relevant_contexts`: por eso *n* es 24, 3 casos por 8 repeticiones.

**Los frameworks no coinciden, y la diferencia es de definición.** En `faithfulness`, RAGAS cuenta como fiel solo la afirmación que se puede inferir de la evidencia, mientras que DeepEval descuenta solo las que la contradicen. Por eso la diferencia absoluta media entre los dos es 0,67. La del juez propio con DeepEval es 0,35: el juez reprueba `grounded_answer` en 14 trazas que DeepEval da por fieles, 5 por una afirmación sin respaldo y 9 por errores del juez (revisión manual, arriba). En `answer_relevancy`, RAGAS genera preguntas a partir de la respuesta, las compara con el pedido usando el modelo de embeddings local y pone 0 a una respuesta evasiva: declarar falta de evidencia en `insufficient_evidence` recibe 0,00. DeepEval, en cambio, cuenta qué fracción de las afirmaciones es pertinente (0,88 en ese caso). En `context_recall`, la medición propia por ids da 1,00 en los 24 puntos, porque cada fuente esperada se recuperó, mientras que RAGAS da 0,90 y DeepEval 0,67. La mayor diferencia está en `unmet_constraint`: con la misma recuperación, RAGAS da 0,87 y DeepEval 0,13. Los 24 puntos son 3 casos repetidos, no 24 casos independientes. Un puntaje de estas métricas se compara solo con otro del mismo framework y el mismo modelo juez.

**Costo.** Juzgar y puntuar las 8 repeticiones costó USD 0,22 en 1.176 llamadas: 40 del juez, 888 de RAGAS y 248 de DeepEval.

## 8. Limitaciones

- **Muestra chica y datos sintéticos.** Son 5 casos sobre un corpus sintético de 25 documentos. Con 8 de 8 repeticiones sin fallas, la tasa de falla por caso puede llegar al 31% sin que se note, con un 95% de confianza. Las métricas indican un orden de magnitud, no una distribución. El catálogo de instalación amplía la cobertura de productos y ocasiones, pero no pasa por el benchmark: se probó con tests y conversaciones complementarias (sección 5).
- **Las repeticiones offline no agregan información.** Sin LLM el agente es determinista, así que 3 de 3 confirman eso, no la robustez.
- **Un turno con `llm_errors` no mide al LLM.** En `final-groq` no hubo ninguno (0 de 72), pero con la cuota del plan gratuito puede pasar: si un 429 agota la espera, el mensaje lo leen las reglas. La traza no guarda el motivo del error, así que no se puede separar un 429 de otra falla.
- **La latencia con Groq mide la cuota del plan gratuito** (hallazgo 5). Una cuota mayor daría otros números.
- **El juez no es determinista y tiene sesgos en `right_action` y en `relevant_evidence`** (sección 7). Sus veredictos se leen como recuentos entre repeticiones, junto a la revisión manual, y la acción se mide con `checks.decisions`.
- **RAGAS, DeepEval y el juez propio miden cosas distintas con el mismo nombre.** Sus puntajes no se comparan entre sí, y cambian con el modelo juez (ADR-0011).
- **La fairness por talle mide el catálogo, no al agente.**
- **El modelo del agente está en *preview*** (ADR-0008). Groq puede darlo de baja, y una corrida con otro modelo no se compara con esta.
- **Cobertura de eventos.** Depende de las guías disponibles y de las ocasiones declaradas en los productos, y las dos se cargan a mano (ver «Cada evento nuevo se carga a mano», abajo). El benchmark usa casamientos de noche.
- **Las reglas de lectura tienen vocabulario finito.** Sin LLM, una paráfrasis fuera de ese vocabulario («uso el cincuenta») no se lee y el asistente vuelve a preguntar.
- **El umbral de evidencia tiene una zona gris.** El evento «casamiento de día» puntúa alto contra la guía de casamiento de noche, y «cóctel» a secas puntúa bajo (`docs/RAG.md`).
- **El texto del LLM varía entre repeticiones** aunque la temperatura sea 0. En `final-groq`, la decisión, los productos y el total fueron los mismos en las 8.
- **Las conversaciones viven en una base local.** No hay usuarios ni autenticación, y quien tenga la dirección de una conversación la ve.
- **La personalización es simple.** Usa los colores y el rango de precios del perfil. No hay datos de compras en común entre clientes, así que no hay «usuarios similares».
- **Las relevancias de estilo de `cases.json` no tienen revisión humana.** Las etiquetas de calibración del juez sí: están firmadas.

### Cada evento nuevo se carga a mano

El asistente no atiende un evento que nadie cargó. Para sumar uno, por ejemplo un bautismo, una persona tiene que hacer todo esto (`docs/DATOS_NUEVOS.md`):

1. **Escribir al menos una guía del evento.** Las guías son texto libre de una o dos oraciones, y ningún código las genera. Si ninguna se parece lo suficiente al evento (similitud menor a 0,55), el turno termina en `no_evidence`.
2. **Medir cómo quedó redactada.** Escribirla no alcanza: la redacción decide si pasa el umbral. «Cóctel o after office» es el comienzo literal de GUIA-15 y puntúa 0,38 contra ella, por debajo del umbral (`docs/RAG.md`). Para esas ocasiones el código suma un respaldo que depende del texto de la guía: una frase fija por ocasión (`OCCASION_PHRASE`) y una búsqueda de las palabras de la ocasión dentro de la guía.
3. **Escribir las guías de las facetas que falten.** Una por temporada («qué telas usar en verano») y una por prenda propia («colores que combinan con pantalón negro»). Sin la guía de una faceta, esa parte de la explicación no tiene fuente que citar. El benchmark tiene una sola guía de prenda propia, la del pantalón negro.
4. **Sumar la ocasión al vocabulario cerrado.** Son 7 ocasiones, y cada una vive en tres listas del código: su valor en `OCCASIONS` (`src/infra/validate.py`), el patrón con que la nombra el usuario en `OCCASION_PATTERNS` (`src/agent/rules.py`) y su etiqueta en `OCCASION_LABEL` (`src/ui/pages/admin.py`).
5. **Declararla en `occasions` de cada producto que sirva.** Con la guía pero sin este paso, ningún producto es apto y el turno termina en `ask_change` por ocasión.
6. **Sumarlo al benchmark, si lo tiene que evaluar.** Hay que cambiar el contrato (`EVENTS`) y el oráculo de viabilidad, y escribir un caso con sus esperados en `eval/fixtures/cases.json`.

Es un trabajo tedioso, y crece con cada evento, temporada y prenda propia que se quiera cubrir. Además, el mismo criterio se carga dos veces. La guía da la evidencia y la cita, pero el código no lee sus reglas («evitar blanco total»): lo que filtra son los campos `occasions`, `season` y `color_name` de cada producto, y nada controla que coincidan con la guía. Hoy la instalación tiene 15 guías para 7 ocasiones: 8 de evento, 2 de temporada y 5 de prendas y colores.

**Por qué se hizo así.** Los datos son sintéticos: no hay un manual de estilo de una tienda para indexar, así que las guías se escribieron para la prueba de concepto (`data/README.md`). Además, el asistente no completa con lo que el LLM sabe de moda. El LLM solo redacta sobre las fuentes recuperadas (decisión 1 de la sección 4), y ante un evento sin guía se prefirió responder «sin evidencia» antes que recomendar con una guía que no corresponde (`docs/RAG.md`). ADR-0010 ya bajó este costo en el código, de seis capas por evento a las tres listas del paso 4. El de las guías sigue igual: se escriben una por una.

## 9. Reproducción

El [README](../README.md#inicio-rápido-desde-una-copia-limpia) contiene los comandos de instalación y arranque desde una copia limpia del repositorio. También trae, para el catálogo reducido (`python run.py --seed`), las entradas de un caso exitoso y de uno problemático ([Cómo probarlo](../README.md#cómo-probarlo)).

Entradas para probar el catálogo de instalación:

- **Una sola categoría.** «Para un casamiento de noche en enero, busco solo pantalón talle 44, hasta $180.000» devuelve solo pantalones.
- **Mantener una prenda.** Pedir un conjunto completo, tocar «Mantener esta prenda» en el saco y escribir «Mostrame opciones de camisa»: las tres opciones conservan el saco y cambian la camisa.
- **Mantener varias.** Elegir un saco y un pantalón, pedir camisas blancas y seleccionar una opción. Al pedir zapatos, las tres prendas elegidas quedan fijas mientras varía el calzado.

Las corridas de este informe se regeneran desde el commit `cb5a626`, sin `storage/admin_settings.json`:

```bash
DATA_DIR=data STORAGE_DIR=storage python -m src.infra.build
DATA_DIR=data STORAGE_DIR=storage AGENT_LLM=off python eval/run_benchmark.py --assistant src.agent:OutfitAssistant --repetitions 3 --run-id final-offline
DATA_DIR=data STORAGE_DIR=storage AGENT_LLM=on python eval/run_benchmark.py --assistant src.agent:OutfitAssistant --repetitions 8 --run-id final-groq
python -m eval.judge.run_judge --calibrate
python -m eval.judge.run_judge --run-id final-groq
```

`final-offline` da los mismos resultados en cada corrida; solo cambian los tiempos. `final-groq` necesita `GROQ_API_KEY` y unos 150.000 tokens, que entran una vez por día en el plan gratuito. Su texto y su latencia varían entre corridas. El juez necesita `JUDGE_API_KEY` y cuesta unos USD 0,22.

## 10. Conclusiones

Se desarrolló una prueba de concepto de un asistente conversacional que combina las prendas del usuario con el catálogo de una tienda, recupera fichas y guías con RAG, verifica talle, stock y precio en una base estructurada y presenta recomendaciones verificables. Las decisiones del agente se implementaron como un grafo de LangGraph con una precedencia explícita, y el LLM se limitó a leer el pedido y a redactar la explicación.

La evaluación sobre cinco casos, repetidos 3 veces sin LLM y 8 veces con el modelo de Groq, mostró que el asistente toma las decisiones esperadas en todas las repeticiones. El ranking híbrido ubica primero un producto viable en todas las consultas que tienen solución; el orden semántico, que no mira el stock, en la mitad. El ajuste del RAG sobre un set de pedidos propio llevó el MRR de recuperación del benchmark a 1,00 en los tres casos que lo miden, sin cambiar ninguna decisión. La revisión manual mostró que los veredictos del juez cambian entre repeticiones con la misma entrada: por eso se informan como recuentos, y la acción se mide con `checks.decisions`, que es determinista. Las pruebas con el catálogo de instalación comprobaron que se puede comprar por categoría, y mantener una prenda mientras se varía otra.

## 11. Bibliografía

- Enunciado del Trabajo Práctico Grupal, Módulo 6. Diplomatura Universitaria en Inteligencia Artificial, Facultad de Ciencias Exactas, UNICEN, 2026.
- Material de las clases 1 a 6 del Módulo 6 y notebooks de la cátedra (RAG con Chroma, agentes y evaluación con LLM como juez).
- LangChain. Documentación oficial. <https://python.langchain.com>
- LangGraph. Documentación oficial. <https://langchain-ai.github.io/langgraph>
- Chroma. Documentación oficial. <https://docs.trychroma.com>
- Reimers, N. y Gurevych, I. (2019). *Sentence-BERT: Sentence Embeddings using Siamese BERT-Networks*. EMNLP 2019.
- Groq. Documentación de la API y catálogo de modelos. <https://console.groq.com/docs>
- Zheng, L. et al. (2023). *Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena*. NeurIPS 2023.
- Es, S., James, J., Espinosa-Anke, L. y Schockaert, S. (2024). *RAGAS: Automated Evaluation of Retrieval Augmented Generation*. EACL 2024 (System Demonstrations).
- RAGAS. Documentación oficial. <https://docs.ragas.io>
- DeepEval. Documentación oficial. <https://deepeval.com/docs>
- OpenAI. Documentación de la API. <https://developers.openai.com>
