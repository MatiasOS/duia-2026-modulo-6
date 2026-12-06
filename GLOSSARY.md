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
- **Talle** — tamaño de la prenda (numérico para sacos, pantalones y zapatos, p. ej. 50; letra para camisas, p. ej. M).
- **Stock** — unidades disponibles de un producto en un talle dado.
- **Restricción** — condición dura que limita la búsqueda: talle, presupuesto, color, ocasión, temporada. Filtra: lo que la incumple no se recomienda. El color es restricción cuando el usuario lo pide en la conversación.
- **Preferencia** — gusto del usuario que sale de su perfil (color habitual, tela, estilo, rango de precio). Ordena entre lo viable; no filtra. Lo dicho en la conversación la pisa.
- **Prenda buscada** — la prenda que el usuario quiere comprar y sobre la que se arma el ranking (en esta prueba de concepto, el saco).
- **Complemento** — producto del catálogo que acompaña a la prenda buscada (p. ej. una camisa).
- **Contexto de la conversación** — lo que el asistente recuerda (evento, talle, presupuesto, color) y que mantiene aunque el usuario pida una alternativa o cambie de idea.
- **Viabilidad / producto viable** — producto que cumple todas las restricciones a la vez: stock en el talle, dentro de presupuesto, apto para la ocasión y la temporada.
- **Motivo de inviabilidad** — la restricción concreta que incumple un producto (agotado en talle, fuera de presupuesto, tela de invierno, no apto para la ocasión).
- **Perfil de usuario** — historial del usuario (compras, colores habituales, rango de precio).
- **Usuario similar** — otro usuario con compras parecidas, usado para personalizar (filtrado colaborativo).
- **Popularidad** — unidades vendidas de un producto. Reemplaza al perfil cuando el usuario es nuevo.
- **Combinación viable** — un producto por cada prenda pedida, todos viables y con el total dentro del presupuesto.
- **Combinación preferida** — la combinación viable que elige la política de ranking. Coincidir con ella es deseable, no obligatorio.
- **Restricción bloqueante** — cuando nada es viable, restricción que relajada sola deja al menos una combinación viable. Puede haber más de una.
- **Decisión** — lo que hace el asistente en un turno: recomendar, preguntar, aclarar o declarar que no hay evidencia.
- **Recomendar** — proponer una combinación viable.
- **Preguntar** — ante ninguna combinación viable, nombrar la restricción bloqueante y preguntar qué cambio acepta el usuario.
- **Aclarar** — pedir un dato que falta para poder buscar (p. ej. el talle). No es lo mismo que preguntar: acá todavía no se buscó.
- **Sin evidencia** — declarar que lo recuperado no cubre el pedido, en lugar de inventar.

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
- **viable@k** — fracción de pedidos con al menos un producto relevante y comprable (stock en el talle, dentro del presupuesto) entre los k primeros recuperados.
- **Set de ajuste** — consultas propias, etiquetadas por atributos del catálogo, con las que se eligen los parámetros del RAG: se elige en una parte y se controla en otra reservada (`holdout`). No es el benchmark ni su ground truth.
- **τ de Kendall** — similitud entre dos ordenamientos del mismo conjunto (de -1 a +1).
- **Fairness por grupo** — comparar una métrica entre subgrupos (aquí, por talle).
- **Calibración del juez** — comparar los veredictos del juez LLM contra ejemplos etiquetados a mano antes de confiar en él.
- **Acuerdo entre frameworks** — qué tan parecidos son los scores de dos frameworks para la misma métrica (la base de la meta-evaluación).
- **Etapa (span)** — nodo cronometrado del pipeline dentro de un turno (entender el pedido, retrieval, perfil, stock, ranking, generación).
- **Latencia** — cuánto tarda una etapa o un turno completo (en ms).
- **Percentil (p95)** — valor bajo el cual cae el 95% de las mediciones; más robusto a outliers que el promedio.
- **Observabilidad / trazabilidad** — registrar qué pasó y cuánto tardó en cada etapa, para diagnosticar dónde se pierde tiempo.
- **Contexto de referencia** — el contexto correcto al final de la conversación, escrito a mano por caso. Contra él se compara lo que el asistente entendió.
- **Conformidad** — que un trace respete los invariantes del contrato. Se verifica sin ground truth.
- **Check duro / check blando** — el duro decide si un caso aprueba; el blando se informa como diferencia y no desaprueba.
- **Oráculo de viabilidad** — cálculo del evaluador, independiente del agente, que dice qué es viable a partir del seed y del contexto de referencia.
- **Doble entrada** — el esperado escrito a mano y el oráculo deben coincidir; ninguno se da por bueno solo.
- **Harness** — el código de evaluación que reproduce un caso contra el asistente, turno a turno, sin mostrarle el caso.
- **Mock adversario** — asistente deliberadamente incorrecto que el benchmark debe desaprobar. Prueba que los checks discriminan.
- **Evidencia** — todo aquello en lo que puede apoyarse una respuesta: fichas y guías recuperadas, más los resultados de la consulta de stock.
- **NDCG de estilo / NDCG de utilidad** — el de estilo puntúa contra las etiquetas del estilista; el de utilidad les pone grado cero a los productos que no se pueden comprar.
