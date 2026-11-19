# GLOSSARY

Vocabulario compartido del TP (Tema 2 · Asistente conversacional para elegir un vestuario).
Agrupado en dos contextos: dominio (vestuario) y evaluación.

## Dominio

- **Prenda propia (Tuyo)** — prenda que ya tiene el usuario y que no se vende. No tiene talle, stock ni precio de catálogo; se distingue visualmente del producto de catálogo.
- **Producto del catálogo (Catálogo)** — prenda que vende la tienda. Se identifica por un `id`, y su talle, stock y precio son verificables contra la base de datos.
- **Ficha de producto** — texto descriptivo de un producto del catálogo. Es el documento que se recupera con RAG.
- **Guía de estilo** — texto de recomendación (p. ej. "con pantalón negro funcionan azul marino, gris carbón y verdes profundos de noche"). Se cita como evidencia de la recomendación.
- **Conjunto (outfit)** — combinación de prendas propias + productos del catálogo propuesta al usuario.
- **Prenda** — unidad de vestuario (saco, camisa, pantalón, zapatos).
- **Talle** — tamaño de la prenda (numérico para sacos, p. ej. 50; letra para camisas, p. ej. M).
- **Stock** — unidades disponibles de un producto en un talle dado.
- **Restricción** — condición dura que limita la búsqueda: talle, presupuesto, color, ocasión, temporada.
- **Preferencia** — gusto del usuario (color, tela, estilo). A diferencia de la restricción, se puede negociar.
- **Contexto de la conversación** — lo que el asistente recuerda (evento, talle, presupuesto, color) y que mantiene aunque el usuario pida una alternativa o cambie de idea.
- **Viabilidad / producto viable** — producto que cumple todas las restricciones a la vez: stock en el talle, dentro de presupuesto, apto para la ocasión y la temporada.
- **Motivo de inviabilidad** — la restricción concreta que incumple un producto (agotado en talle, fuera de presupuesto, tela de invierno, no apto para la ocasión).
- **Perfil de usuario** — historial del usuario (compras, colores habituales, rango de precio).
- **Usuario similar** — otro usuario con compras parecidas, usado para personalizar (filtrado colaborativo).

## Evaluación

- **Ground truth (esperado)** — resultado correcto definido a mano por caso, contra el que se compara la salida del agente. Nunca lo calcula el propio agente.
- **Caso de test** — escenario con entrada, resultado esperado y criterio de validación.
- **Benchmark** — conjunto de casos + métricas. Funciona como suite de regresión.
- **Trace (traza)** — registro estructurado de un turno: qué recuperó, qué herramientas llamó y con qué argumentos, y qué respondió. Es el DAG que se evalúa.
- **Métrica determinista** — métrica calculada con código, sin LLM (NDCG, MRR, τ de Kendall, checks por caso).
- **LLM-as-a-judge** — usar un LLM para puntuar calidad semántica de una respuesta. Se calibra antes de confiar en él.
- **Faithfulness (fidelidad)** — ¿la respuesta se basa solo en lo recuperado, sin inventar? Mide alucinaciones.
- **Groundedness** — ¿qué tan anclada está la respuesta en los textos originales (citas)?
- **Context Precision** — ¿qué fracción de lo recuperado era realmente útil? Detecta ruido.
- **Context Recall (cobertura)** — ¿se recuperó toda la información necesaria? Detecta omisiones.
- **Context Relevance** — ¿lo recuperado tiene que ver con la pregunta?
- **Answer Relevancy** — ¿la respuesta responde lo que se preguntó?
- **Correctness** — ¿los hechos de la respuesta son correctos respecto del ground truth?
- **Tool Correctness** — ¿eligió las herramientas correctas y las usó con los argumentos correctos?
- **Task Completion** — ¿cumplió la tarea completa (del pedido a la recomendación verificable)?
- **NDCG@k** — calidad de un ranking con relevancia graduada, descontada por posición.
- **MRR** — qué tan arriba aparece el primer resultado relevante.
- **Recall@k / Precision@k** — métricas clásicas de recuperación.
- **τ de Kendall** — similitud entre dos ordenamientos del mismo conjunto (de -1 a +1).
- **Fairness por grupo** — comparar una métrica entre subgrupos (aquí, por talle).
- **Calibración del juez** — comparar los veredictos del juez LLM contra ejemplos etiquetados a mano antes de confiar en él.
- **Acuerdo entre frameworks** — qué tan parecidos son los scores de dos frameworks para la misma métrica (la base de la meta-evaluación).
- **Etapa (span)** — nodo cronometrado del pipeline dentro de un turno (entender el pedido, retrieval, stock, ranking, generación).
- **Latencia** — cuánto tarda una etapa o un turno completo (en ms).
- **Percentil (p95)** — valor bajo el cual cae el 95% de las mediciones; más robusto a outliers que el promedio.
- **Observabilidad / trazabilidad** — registrar qué pasó y cuánto tardó en cada etapa, para diagnosticar dónde se pierde tiempo.
