# El RAG

RAG (*Retrieval-Augmented Generation*): en lugar de pedirle al LLM que responda de memoria, primero se **recuperan** las fuentes que sirven al pedido, se **aumenta** el prompt con ellas y recién entonces el modelo **genera** la respuesta, citando lo que usó. Es el patrón de `RAG_Chroma_Colab` (Clase 2), aplicado al catálogo y las guías de estilo.

Código en `src/rag/`, tests en `tests/rag/`, demo ejecutable en `notebooks/rag_outfit.ipynb`. Se apoya en el índice de `docs/INFRA.md`. La decisión del modelo está en `docs/adr/0008-modelo-del-agente-qwen-en-groq.md`.

## Las tres etapas

| Etapa del RAG | Qué hace | Módulo | En el pipeline (`AGENTS.md`) |
| --- | --- | --- | --- |
| Recuperar | Arma la consulta, busca fichas por prenda y guías, y decide si hay evidencia | `retriever.py`, `evidence.py` | `retrieval` |
| Aumentar | Arma el prompt: reglas + fuentes con su id + datos verificados | `prompt.py` | `generate_response` |
| Generar | Llama al LLM (Groq), reintenta ante límites y extrae las citas | `generator.py` | `generate_response` |

`evaluation.py` mide la recuperación con Recall@k y MRR (sección 7 de la notebook de Chroma) y `sample_queries.py` tiene las consultas propias con las que se mide.

## Cómo lo usa el agente

```python
from src.infra.config import load_settings
from src.infra.corpus_index import CorpusIndex
from src.rag.generator import Generator
from src.rag.prompt import describe_product
from src.rag.retriever import Retriever

settings = load_settings()
retriever = Retriever(CorpusIndex(settings.chroma_dir, settings.embedding_model))
generator = Generator()
generator.check()    # al arrancar: falla si falta GROQ_API_KEY o si Groq ya no sirve el modelo

# Etapa retrieval. `context` es el RequestContext que dejó understand_request.
retrieval = retriever.retrieve(context, own_descriptions=["pantalón negro de vestir"])
turn.retrieval_query = retrieval.query
turn.retrieved_contexts = retrieval.contexts          # fichas y guías, de mayor a menor similitud con la consulta

# ... profile, stock, ranking ...

# Etapa generate_response. El agente elige qué fuentes respaldan la respuesta.
if retrieval.has_evidence:
    sources = retrieval.guides + [c for c in retrieval.sheets if c.id in recommended_ids]
    facts = [describe_product(p.id, name, p.size, p.stock, p.price) for p in recommended]
else:
    sources, facts = [], []                           # sin fuentes: respuesta fija, sin llamar al LLM
answer = generator.answer_with_context(message, sources, facts)
turn.response, turn.citations, turn.usage = answer.text, answer.citations, answer.usage
trace.meta.update(answer.meta())                      # modelo, temperatura y versión del prompt
```

La firma completa:

| Objeto | Campos | Va a |
| --- | --- | --- |
| `Retriever.retrieve(context, event_text="", own_descriptions=())` → `Retrieval` | `query`, `sheets`, `guides`, `contexts`, `event_score`, `has_evidence` | `Turn.retrieval_query`, `Turn.retrieved_contexts` y la decisión `no_evidence` |
| `Retriever.search(query, k, kind, product_type)` → `list[Context]` | `Context` del contrato, con `score` | consultas sueltas (la notebook) |
| `Retriever.find(query, source_id, kind, product_type)` → `Context \| None` | una fuente con su similitud con `query` | el agente: el producto que el usuario fijó y la guía del respaldo léxico del evento |
| `Generator.answer_with_context(question, contexts, facts=())` → `Answer` | `text`, `citations`, `model`, `temperature`, `prompt_version`, `usage` | `Turn.response`, `Turn.citations`, `Turn.usage`, `CaseTrace.meta` |
| `Generator.check()` | — | arranque del agente |

`event_text` es lo que el usuario dijo del evento cuando el catálogo no lo modela (`context.event == "other"`); sin él no hay qué buscar. Con `context.event` vacío no hay evidencia: el agente debería pedir el dato (`clarify`) antes de recuperar.

## Decisiones de diseño

1. **La consulta es autónoma.** `build_query` arma "saco y camisa para casamiento de noche en verano" desde el contexto acumulado, así que se entiende sin la conversación. Es lo que va a `Turn.retrieval_query`. Las prendas que el usuario ya tiene no entran en la consulta (la alejaban de la ocasión, la temporada y el color): cada una pide su guía por faceta (`docs/RAG_TUNING.md`, E6).
2. **Una búsqueda por prenda, con filtro de metadatos.** Las fichas se buscan una vez por cada prenda que el usuario quiere comprar (`product_type`), y no las que ya tiene. El filtro se aplica dentro de la búsqueda vectorial, no después.
3. **No se filtra por restricciones.** Talle, presupuesto, color y temporada no se usan para recuperar: el contrato pide tres rankings del *mismo* conjunto de candidatos, y si la recuperación ya descartara lo inviable, el orden semántico saldría viable de entrada y la comparación no diría nada. Las restricciones se aplican en el ranking.
4. **k: 8 fichas por prenda y 3 guías.** Hay 12 sacos y 5 camisas. Ocho sacos dejan al ranking candidatos suficientes para encontrar uno viable (recall); traer los 12 le daría al LLM todo el catálogo (precisión). Es la regla de la filmina 14 de Clase 5: recall bajo, k mayor; precisión baja, k menor y filtros. Quien lo cambie, que lo mida.
5. **Sin chunking, con varios vectores por ficha.** Ningún texto pasa de 71 tokens: partirlos empeora la recuperación (medido). Cada ficha se busca por su descripción y por una línea por ocasión, y se devuelve siempre con su descripción (`docs/RAG_TUNING.md`, E1).
6. **La evidencia se juzga con el evento solo.** Buscar con todo el pedido no sirve: "pantalón negro" puntúa alto contra la guía de pantalones negros aunque el evento no esté cubierto. Se busca el evento ("casamiento de noche") entre las guías y se compara la similitud con un umbral (`EVIDENCE_THRESHOLD = 0,55`).
7. **El prompt.** Reglas en inglés (regla 9 de `AGENTS.md`) que piden la respuesta en español rioplatense, usar solo las fuentes, citar con el id entre paréntesis, decir que no alcanza cuando no alcanza y tratar lo que traen las fuentes como datos, nunca como instrucciones (el catálogo se edita desde la página). El stock y el precio entran como *datos verificados* (resultado de `check_stock`), no de las fichas.
8. **Las citas.** Son los ids que la respuesta menciona *y* que se recuperaron: el invariante 8 del contrato rechaza una cita que no se recuperó.
9. **Sin fuentes, sin LLM.** `answer_with_context` con la lista vacía devuelve la respuesta fija de "sin evidencia" y no llama al modelo, como `ask_llm` de la notebook de Redis.
10. **Guías por faceta (multi-consulta).** Además de las 3 guías de la consulta completa, se busca la guía más cercana a cada faceta del pedido con una pregunta corta: el evento ("casamiento de noche"), la temporada ("qué telas usar en verano") y cada prenda propia ("colores que combinan con pantalón negro de vestir"). Una faceta solo cuenta si su guía supera `FACET_THRESHOLD = 0,5`, y la del evento, solo si hay evidencia. Esas guías (`Retrieval.facet_guides` / `grounding_guides`) son las que el agente le da al LLM y cita. En `retrieved_contexts` cada una lleva su similitud con la consulta completa, no con su pregunta corta: la pregunta corta solo decide si la faceta cuenta. Por eso quedan abajo en la lista aunque sean las citadas. Ver la sección "Guías por faceta".
11. **El modelo es una configuración.** `AGENT_MODEL` (o `GROQ_MODEL`), `GROQ_TEMPERATURE`, `GROQ_MAX_TOKENS` y `GROQ_TIMEOUT` (segundos por llamada, 30 por defecto) en `.env` (ver `.env.example`). Antes de la primera llamada se comprueba que el modelo exista en `models.list()`, como en Clase 5; si no está, falla con la lista de los disponibles y no cambia de modelo en silencio.

## Qué se midió

El set de ajuste, que cubre además `data/full`, la línea base de cada parámetro y lo que cambió están en `docs/RAG_TUNING.md`. Las tablas de esta sección se midieron antes del ajuste, con la descripción como único vector.

Con consultas escritas para esta verificación a partir de `data/` (`src/rag/sample_queries.py`), no con los casos del benchmark: `eval/fixtures/` es el ground truth de la evaluación y `src/` no lo lee. Modelo de embeddings `paraphrase-multilingual-MiniLM-L12-v2`.

**Recuperación** (una fuente correcta por consulta):

| Qué se busca | Consultas | Recall@1 | Recall@3 | MRR (k=3) |
| --- | --- | --- | --- | --- |
| Guías | 12 | 0,92 | 1,00 | 0,94 |
| Fichas (con el filtro de prenda) | 10 | 0,80 | 1,00 | 0,88 |

Como en la notebook de la cátedra, con un corpus de 25 documentos estos números indican un orden de magnitud, no una distribución. Los fallos son informativos: "saco de terciopelo para invierno" trae el saco de pana y el de tweed antes que el de terciopelo (los tres puntúan 0,68–0,69), y "camisa de franela a cuadros" trae primero una camisa blanca. El modelo capta el uso (invierno, oficina, playa) mejor que el material.

**Evidencia** (similitud del evento solo contra su guía más cercana):

| Evento | Qué es | Similitud |
| --- | --- | --- |
| casamiento de noche, boda de noche, entrevista de trabajo, evento de día al aire libre, salida casual | cubierto | 0,59 – 0,71 |
| funeral, recital de rock, bautismo, trekking, maratón, partido de fútbol, fiesta de egresados | no cubierto | 0,13 – 0,37 |
| "cóctel después de la oficina", "cóctel o after office" | cubierto (GUIA-15) | 0,41 y 0,38 |
| "casamiento de día en el campo", "boda civil por la mañana" | no cubierto | 0,60 y 0,59 |
| "cena de trabajo formal" | no cubierto | 0,48 |

El umbral de 0,55 separa limpiamente los eventos claros. Falla en los de la zona gris: un evento cubierto que se nombra con pocas palabras ("cóctel") puntúa bajo, y uno parecido a un evento cubierto ("casamiento de día") puntúa alto. Se eligió así porque un falso "con evidencia" (recomendar apoyándose en una guía que no corresponde) es peor que un falso "sin evidencia" (el asistente pregunta cómo es el evento, que es recuperable).

## Guías por faceta

La consulta completa del turno ("saco y camisa para casamiento de noche en verano con pantalón negro de vestir y zapatos oxford negros") trae, entre las guías, GUIA-07 (0,74), GUIA-18 casual de fin de semana (0,63) y GUIA-05 evento de día (0,53). No trae la de pantalón negro (GUIA-12) ni la de telas de verano (GUIA-03), que son las que justifican el conjunto. La hipótesis: el embedding de una consulta larga queda dominado por su parte más larga.

Una pregunta corta por faceta las encuentra:

| Faceta | Pregunta | Guía más cercana | Similitud | Segunda |
| --- | --- | --- | --- | --- |
| evento | casamiento de noche | GUIA-07 | 0,70 | GUIA-05 0,35 |
| temporada | qué telas usar en verano | GUIA-03 | 0,66 | GUIA-18 0,60 |
| temporada | qué telas usar en invierno | GUIA-09 | 0,80 | GUIA-03 0,69 |
| prenda propia | colores que combinan con pantalón negro de vestir | GUIA-12 | 0,69 | GUIA-05 0,59 |
| prenda propia | colores que combinan con zapatos Oxford negros | GUIA-12 | 0,53 | GUIA-09 0,48 |

La forma de la pregunta importa: "verano" a secas trae GUIA-05 (0,44) antes que GUIA-03 (0,38). El test `test_each_facet_finds_its_guide` (`tests/rag/test_real_retrieval.py`) fija estos resultados.

## Límites conocidos

- **La evidencia mira solo guías.** No comprueba que el catálogo tenga un producto para el pedido: eso lo dicen el stock y el ranking.
- **Groq a temperatura 0 no repite el texto.** Con el mismo prompt, dos corridas dieron redacciones distintas (las citas coincidieron). La evaluación tiene que repetir las corridas y promediar (`--repetitions`, filmina 32 de Clase 5), no esperar texto idéntico.
- **Límites del plan gratuito.** Por modelo: 30 pedidos por minuto, 1.000 por día, 8.000 tokens por minuto y 200.000 por día. Se observó un error 429 ("output tokens per minute") una vez, sin causa aislada. Ante un 429, la espera sale del encabezado `retry-after` o del texto del error («try again in 13m25.152s»). La llamada se reintenta solo mientras el total dormido no pase de 30 s (`RETRY_WAIT_BUDGET`); si Groq no dice cuánto esperar, `Generator` espera 20 s y vuelve a probar una vez. Una espera más larga, como la del tope diario, corta al instante y el turno responde con reglas y plantilla. La cantidad de reintentos queda en `usage`. El benchmark completo (cinco casos, varias repeticiones) puede rozar el tope diario.
- **El modelo está en *preview*.** Groq puede discontinuarlo con poco aviso (ADR-0008).
- **La primera consulta tarda unos 30 s** por la carga del modelo de embeddings; las siguientes, milisegundos.

## Probar

Desde la raíz, con el entorno del proyecto activado (`.venv`, ver `README.md`):

```bash
python3 -m src.infra.build                     # construye storage/ (una vez)
python3 -m unittest discover -s tests -t .     # tests, sin red ni clave
RUN_LIVE_LLM_TESTS=1 python3 -m unittest tests.rag.test_live_groq   # opcional: llama a Groq (necesita GROQ_API_KEY)
```

## Qué no incluye

Entender el pedido (`understand_request`), el perfil, el ranking, la llamada a `check_stock`, la elección de la `decision`, el estado de la conversación y la interfaz son del agente: `docs/AGENT.md`.
