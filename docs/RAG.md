# El RAG

RAG (*Retrieval-Augmented Generation*): en lugar de pedirle al LLM que responda de memoria, primero se **recuperan** las fuentes que sirven al pedido, se **aumenta** el prompt con ellas y recién entonces el modelo **genera** la respuesta, citando lo que usó. Es el patrón de `RAG_Chroma_Colab` (Clase 2), aplicado al catálogo y las guías de estilo.

Código en `src/rag/`, tests en `tests/rag/`, demo ejecutable en `notebooks/rag_outfit.ipynb` (sus salidas guardadas son anteriores al ajuste). Se apoya en el índice de `docs/INFRA.md`. La decisión del modelo está en `docs/adr/0008-modelo-del-agente-qwen-en-groq.md` y la del ajuste, en `docs/adr/0012-ajuste-del-rag.md`.

## Las tres etapas

| Etapa del RAG | Qué hace | Módulo | En el pipeline (`AGENTS.md`) |
| --- | --- | --- | --- |
| Recuperar | Arma la consulta, busca fichas por prenda y guías, y decide si hay evidencia | `retriever.py`, `evidence.py` | `retrieval` |
| Aumentar | Arma el prompt: reglas + fuentes con su id + datos verificados | `prompt.py` | `generate_response` |
| Generar | Llama al LLM (Groq), reintenta ante límites y extrae las citas | `generator.py` | `generate_response` |

`evaluation.py` tiene las métricas de ranking y `sample_queries.py`, las consultas de control. Los parámetros se ajustan con `tuning_set.py`, `experiments.py`, `sweep.py`, `sweep_search.py`, `hybrid.py`, `variants.py` y `holdout.py` (sección «Ajuste de parámetros»).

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

1. **La consulta es autónoma.** `build_query` arma "saco y camisa para casamiento de noche en verano" desde el contexto acumulado, así que se entiende sin la conversación. Es lo que va a `Turn.retrieval_query`. Las prendas que el usuario ya tiene no entran en la consulta (la alejaban de la ocasión, la temporada y el color): cada una pide su guía por faceta (experimento E6).
2. **Una búsqueda por prenda, con filtro de metadatos.** Las fichas se buscan una vez por cada prenda que el usuario quiere comprar (`product_type`), y no las que ya tiene. El filtro se aplica dentro de la búsqueda vectorial, no después.
3. **No se filtra por restricciones.** Talle, presupuesto, color y temporada no se usan para recuperar: el contrato pide tres rankings del *mismo* conjunto de candidatos, y si la recuperación ya descartara lo inviable, el orden semántico saldría viable de entrada y la comparación no diría nada. Las restricciones se aplican en el ranking.
4. **k: 8 fichas por prenda y 3 guías.** Hay 12 sacos y 5 camisas. Ocho sacos dejan al ranking candidatos suficientes para encontrar uno viable (recall); traer los 12 le daría al LLM todo el catálogo (precisión). Es la regla de la filmina 14 de Clase 5: recall bajo, k mayor; precisión baja, k menor y filtros. En `data/full` el agente pide 40 por prenda, un quinto del catálogo (experimento E2). Quien lo cambie, que lo mida.
5. **Sin chunking, con varios vectores por ficha.** Ningún texto pasa de 71 tokens: partirlos empeora la recuperación (medido). Cada ficha se busca por su descripción y por una línea por ocasión, se devuelve siempre con su descripción y su puntaje es el del vector más cercano (experimento E1).
6. **La evidencia se juzga con el evento solo.** Buscar con todo el pedido no sirve: "pantalón negro" puntúa alto contra la guía de pantalones negros aunque el evento no esté cubierto. Se busca el evento ("casamiento de noche") entre las guías y se compara la similitud con un umbral (`EVIDENCE_THRESHOLD = 0,55`).
7. **El prompt.** Reglas en inglés (regla 9 de `AGENTS.md`) que piden la respuesta en español rioplatense, usar solo las fuentes, citar con el id entre paréntesis, decir que no alcanza cuando no alcanza y tratar lo que traen las fuentes como datos, nunca como instrucciones (el catálogo se edita desde la página). Cada fuente y cada dato ocupa una sola línea, para que un texto del catálogo no pueda abrir un bloque propio. El stock y el precio entran como *datos verificados* (resultado de `check_stock`), no de las fichas.
8. **Las citas.** Son los ids que la respuesta menciona *y* que se recuperaron: el invariante 8 del contrato rechaza una cita que no se recuperó.
9. **Sin fuentes, sin LLM.** `answer_with_context` con la lista vacía devuelve la respuesta fija de "sin evidencia" y no llama al modelo, como `ask_llm` de la notebook de Redis.
10. **Guías por faceta (multi-consulta).** Además de las 3 guías de la consulta completa, se busca la guía más cercana a cada faceta del pedido con una pregunta corta: el evento ("casamiento de noche"), la temporada ("qué telas usar en verano") y cada prenda propia ("colores que combinan con pantalón negro de vestir"). Una faceta solo cuenta si su guía supera `FACET_THRESHOLD = 0,5`, y la del evento, solo si hay evidencia. Esas guías (`Retrieval.facet_guides` / `grounding_guides`) son las que el agente le da al LLM y cita. En `retrieved_contexts` cada una lleva su similitud con la consulta completa, no con su pregunta corta: la pregunta corta solo decide si la faceta cuenta. Por eso quedan abajo en la lista aunque sean las citadas. Ver la sección "Guías por faceta".
11. **El modelo es una configuración.** `AGENT_MODEL` (o `GROQ_MODEL`), `GROQ_TEMPERATURE`, `GROQ_MAX_TOKENS` y `GROQ_TIMEOUT` (segundos por llamada, 30 por defecto) en `.env` (ver `.env.example`). Antes de la primera llamada se comprueba que el modelo exista en `models.list()`, como en Clase 5; si no está, falla con la lista de los disponibles y no cambia de modelo en silencio.

## Qué se midió

Con datos y consultas propios, no con los casos del benchmark: `eval/fixtures/` es el ground truth de la evaluación y `src/` no lo lee. Modelo de embeddings `paraphrase-multilingual-MiniLM-L12-v2`.

### Antes y después del ajuste (set de ajuste, `tune`)

Armada con `docs/rag_tuning/baseline_*.json` y `applied_*.json`. `data/full` es lo que instala `run.py`; `data/`, el seed del benchmark.

| Medida | `data/full` antes | `data/full` aplicada | `data/` antes | `data/` aplicada |
| --- | --- | --- | --- | --- |
| Fichas MRR | 0,53 | **0,83** | 0,78 | **1,00** |
| Fichas precision@8 / nDCG@8 | 0,35 / 0,58 | **0,58 / 0,84** | 0,31 / 0,74 | **0,36 / 0,98** |
| viable@8 / viable@40 | 0,61 / 0,98 | **0,91 / 0,99** | 0,75 / 1,00 | **1,00** / 1,00 |
| Guías MRR | 0,75 | 0,75 | 0,93 | 0,93 |
| Partes citables / precisión de citas | 0,69 / 0,85 | 0,69 / 0,85 | 0,78 / 0,77 | 0,78 / 0,77 |
| Guías de más por turno | 2,0 | 2,2 | 2,2 | 2,4 |
| Eventos claros: falsos «con» / «sin» evidencia | 0 / 5 | 0 / 5 | 1 / 5 | 1 / 5 |
| Zona gris: falsos «con» / «sin» | 0 / 2 | 0 / 2 | 1 / 2 | 1 / 2 |
| Fuentes por turno | 44,4 | 44,6 | 12,0 | 12,2 |

La mejora está en las fichas. Las guías, las citas y la evidencia quedan como antes, con un poco más de guías de más.

### Consultas de control (`data/`, `src/rag/sample_queries.py`)

**Recuperación** (una fuente correcta por consulta; dan lo mismo antes y después del ajuste):

| Qué se busca | Consultas | Recall@1 | Recall@3 | MRR (k=3) |
| --- | --- | --- | --- | --- |
| Guías | 12 | 0,92 | 1,00 | 0,94 |
| Fichas (con el filtro de prenda) | 10 | 0,80 | 1,00 | 0,88 |

Como en la notebook de la cátedra, con un corpus de 25 documentos estos números indican un orden de magnitud, no una distribución. Los fallos son informativos: "saco de terciopelo para invierno" trae el saco de pana y el de tweed antes que el de terciopelo (los tres puntúan 0,68–0,69), y "camisa de franela a cuadros" trae primero una camisa blanca. El modelo capta el uso (invierno, oficina, playa) mejor que el material.

**Evidencia** (similitud del evento solo contra su guía más cercana):

| Evento | Qué es | Similitud |
| --- | --- | --- |
| casamiento de noche, boda de noche, entrevista de trabajo, evento de día al aire libre, salida casual | cubierto | 0,59 – 0,70 |
| funeral, recital de rock, bautismo, trekking, maratón, partido de fútbol, fiesta de egresados | no cubierto | 0,13 – 0,37 |
| "cóctel después de la oficina", "cóctel o after office" | cubierto (GUIA-15) | 0,41 y 0,38 |
| "casamiento de día en el campo", "boda civil por la mañana" | no cubierto | 0,60 y 0,59 |
| "cena de trabajo formal" | no cubierto | 0,47 |

El umbral de 0,55 separa limpiamente los eventos claros. Falla en los de la zona gris: un evento cubierto que se nombra con pocas palabras ("cóctel") puntúa bajo, y uno parecido a un evento cubierto ("casamiento de día") puntúa alto. Se eligió así porque un falso "con evidencia" (recomendar apoyándose en una guía que no corresponde) es peor que un falso "sin evidencia" (el asistente pregunta cómo es el evento, que es recuperable).

## Guías por faceta

La consulta completa del turno ("saco y camisa para casamiento de noche en verano") trae, entre las guías, GUIA-07 (0,80), GUIA-18 casual de fin de semana (0,71) y GUIA-05 evento de día (0,56). No trae la de telas de verano (GUIA-03) ni la de pantalón negro (GUIA-12), que son las que justifican el conjunto: el evento domina la consulta, y la prenda propia no está en ella.

Una pregunta corta por faceta las encuentra:

| Faceta | Pregunta | Guía más cercana | Similitud | Segunda |
| --- | --- | --- | --- | --- |
| evento | casamiento de noche | GUIA-07 | 0,70 | GUIA-05 0,35 |
| temporada | qué telas usar en verano | GUIA-03 | 0,66 | GUIA-18 0,60 |
| temporada | qué telas usar en invierno | GUIA-09 | 0,80 | GUIA-03 0,69 |
| prenda propia | colores que combinan con pantalón negro de vestir | GUIA-12 | 0,69 | GUIA-05 0,59 |
| prenda propia | colores que combinan con zapatos Oxford negros | GUIA-12 | 0,53 | GUIA-09 0,48 |

La forma de la pregunta importa: "verano" a secas trae GUIA-05 (0,44) antes que GUIA-03 (0,38). El test `test_each_facet_finds_its_guide` (`tests/rag/test_real_retrieval.py`) fija estos resultados.

## Ajuste de parámetros

Los parámetros se eligen sobre un set propio y se controlan en una parte reservada. De la propuesta, el control en `holdout` **aceptó el texto indexado de las fichas y la consulta sin prendas propias**, y **rechazó los cambios en las guías, el umbral y las facetas**.

| Id | Qué se probó | Base sobre la que se midió | Resultado en `tune` | Decisión |
| --- | --- | --- | --- | --- |
| E1 | Texto indexado de las fichas | — | una línea por ocasión: nDCG@8 de 0,58 a 0,84 | **aplicado** |
| E2 | Fichas por prenda (k) | fichas propuestas (las aplicadas) | la regla permite 38 de 40 | sin cambios |
| E1 y E4 | Texto de las guías y umbral de evidencia | — | encabezado y 0,70: costo de 7 a 3 | rechazado en `holdout` |
| E3 | Guías por consulta y facetas | guías propuestas; repetido sobre la aplicada | en las dos gana 1 guía y umbral 0,60 | rechazado en `holdout`; candidata |
| E5 | Híbrida BM25 + vectorial | fichas aplicadas; guías aplicadas y propuestas | en fichas no gana; en guías sí, sobre la aplicada | no se adopta; candidata en guías |
| E6 | Consulta sin las prendas propias | fichas propuestas (las aplicadas) | nDCG@8 de conjuntos de 0,82 a 0,89 | **aplicado** |

| Parámetro | Antes | Propuesto | Quedó |
| --- | --- | --- | --- |
| Texto indexado de las fichas | descripción | descripción + una línea por ocasión (`src/infra/representations.py`) | propuesto |
| Texto indexado de las guías | texto | texto + encabezado (dos vectores) | antes |
| `EVIDENCE_THRESHOLD` | 0,55 | 0,70 | antes |
| `FACET_THRESHOLD` | 0,50 | 0,60 | antes |
| `GUIDES_PER_QUERY` | 3 | 1 | antes |
| `OWN_GARMENT_QUESTION` | «colores que combinan con» | «qué va con» | antes |
| Consulta del turno | nombra las prendas propias | no las nombra; cada una pide su guía por faceta | propuesto |
| `SEASON_QUESTION`, `SHEETS_PER_GARMENT` y la regla del agente | — | sin cambios | — |
| Búsqueda híbrida | no | no | no |
| Prompt | `rag-v1` | `rag-v2`: las fuentes son datos, nunca instrucciones | propuesto |

### Cómo repetirlo

Los JSON de `docs/rag_tuning/` son de la primera ronda y **se reproducen en el commit `7f3338b`**. Después de ese commit la partición pasó a asignarse por hash y el bootstrap a remuestrear celdas: con el código actual los mismos comandos miden otra partición, que no tiene un `holdout` sin leer.

Desde la raíz, sin LLM y sin tocar `storage/` (se arman índices temporales o en memoria):

```bash
git switch --detach 7f3338b
python3 -m src.rag.experiments --data data/full --config previous --out docs/rag_tuning/baseline_full.json
python3 -m src.rag.experiments --data data --config previous --out docs/rag_tuning/baseline_seed.json
python3 -m src.rag.sweep --out docs/rag_tuning/sweep.json
python3 -m src.rag.sweep_search --out docs/rag_tuning/sweep_search.json
python3 -m src.rag.holdout --out docs/rag_tuning/holdout.json
python3 -m src.rag.experiments --data data/full --out docs/rag_tuning/applied_full.json
python3 -m src.rag.experiments --data data --out docs/rag_tuning/applied_seed.json
```

`--config previous` mide la configuración anterior al ajuste (commit `beb982c`); sin él, la aplicada. Los números salen iguales en cada corrida; solo cambian los milisegundos.

### Set de ajuste

`src/rag/tuning_set.py`. Es propio: nada sale de `eval/fixtures/`.

| Qué | Cómo se etiqueta | `data/full` | `data/` |
| --- | --- | --- | --- |
| Pedidos de fichas | prenda × ocasión × temporada, con y sin color; cada ficha se gradúa por las propiedades que cumple (idea del ADR-0005). Tres redacciones: la consulta que manda el agente y dos paráfrasis | 106 pedidos | 6 |
| Consultas de guías | a mano, una guía correcta | 41 | 20 |
| Pedidos por faceta | un pedido completo y las guías que justifican cada parte | 14 | 14 |
| Frases de evento | cubiertas, no cubiertas y de zona gris, según el corpus | 48 | 48 |

- **Partición 70/30** (`tune` / `holdout`) con semilla 42. Los parámetros se eligen en `tune`; `holdout` se leyó una sola vez, para controlar la elección.
- En la primera ronda se barajó cada lista de claves. Desde la segunda, el lado de cada clave sale de un hash de la semilla y la clave (`split_keys`): es el mismo en los dos corpus y no cambia al agregar claves. La proporción queda cerca del 30%, y en un corpus chico puede alejarse: las 3 combinaciones de fichas de `data/` caen todas en `tune`.
- Una ronda nueva necesita ítems nuevos para el `holdout`: los actuales ya se leyeron.
- Un pedido conserva su partición entre redacciones. Las 12 consultas que ya habían calibrado los valores anteriores quedan en `tune`.
- **El benchmark no elige parámetros.** Solo controla que nada empeore.
- `data/full` **elige**; `data/` **controla**.

### Métricas

Recall@k, Precision@k, MRR y nDCG@k (filmina 15 de la clase 5), con las mismas definiciones que `eval/metrics/deterministic.py`. En los experimentos, precision@k se calcula sobre `min(k, candidatos)`: donde hay menos candidatos que k, divide por los que hay. Además:

- **viable@k:** el top-k contiene algo comprable (relevante, talle con stock, precio dentro del presupuesto). Es lo que `k` tiene que proteger.
- **azar:** la precision@k que daría un orden aleatorio dentro de la prenda.
- **Umbral de evidencia:** falsos «con evidencia» y falsos «sin evidencia», por separado; el costo pesa doble el falso «con evidencia».

### Línea base (`tune`)

Parámetros anteriores al ajuste: 3 guías por consulta, umbral de evidencia 0,55, umbral de faceta 0,5, y las fichas por prenda que usa el agente: **40** en `data/full` (la regla `ceil(productos / 5)`) y 8 en `data/`. Fichas en `data/full` (76 pedidos, 228 consultas):

| k | precision | azar | recall | nDCG | viable |
| --- | --- | --- | --- | --- | --- |
| 3 | 0,37 | 0,22 | 0,19 | 0,55 | 0,36 |
| 5 | 0,37 | 0,22 | 0,27 | 0,56 | 0,49 |
| 8 | 0,35 | 0,22 | 0,38 | 0,58 | 0,61 |
| 12 | 0,33 | 0,22 | 0,49 | 0,59 | 0,76 |
| 20 | 0,28 | 0,22 | 0,66 | 0,61 | 0,88 |
| **40 (el del agente)** | **0,23** | 0,22 | 0,91 | 0,74 | **0,98** |

En `data/` (4 pedidos, 12 consultas: solo control) con k=8: precision 0,31, azar 0,30, recall 0,92, viable 0,75; con k=12, recall y viable 1,00.

1. Con 40 fichas el recuperador casi no seleccionaba: precision 0,23 contra 0,22 del azar.
2. Bajar k solo no alcanzaba, porque el orden era débil.
3. El umbral rechazaba eventos cubiertos dichos de otra forma («primer día en la oficina» 0,39).
4. **Un casamiento de día se explicaba con la guía de noche** (GUIA-07, 0,63). Verificado en el agente sin LLM sobre `data/full`.

### E1 · Texto indexado de las fichas

Ningún texto pasa de 71 tokens (el modelo lee 128): partir por tamaño no tiene qué partir. Se comparó **qué texto recibe un vector**. Con varios vectores, la ficha puntúa por el más cercano y se devuelve su texto original (RAG multivectorial, filmina 34 de la clase 2). Cada experimento tiene su regla de elección escrita en `src/rag/sweep.py`.

`data/full`, `tune`. La ganancia es la diferencia de nDCG@8 contra el texto anterior, con intervalo bootstrap del 95% remuestreando pedidos (el código actual remuestrea celdas de prenda, ocasión y temporada, que es la unidad de la partición).

| Variante | MRR | nDCG@8 | Ganancia [95%] | viable@8 |
| --- | --- | --- | --- | --- |
| descripción (antes) | 0,53 | 0,58 | — | 0,61 |
| partida en oraciones | 0,48 | 0,50 | −0,07 [−0,12; −0,02] | 0,55 |
| descripción + atributos, dos vectores | 0,63 | 0,70 | +0,12 [+0,07; +0,18] | 0,88 |
| descripción con los atributos al final | 0,72 | 0,72 | +0,15 [+0,11; +0,19] | 0,83 |
| atributos y después la descripción | 0,75 | 0,77 | +0,19 [+0,14; +0,24] | 0,87 |
| **descripción + una línea por ocasión** | **0,83** | **0,84** | **+0,27 [+0,21; +0,32]** | **0,91** |

- **Elegida:** descripción + una línea por ocasión («Saco negro para casamiento de noche, verano e invierno»).
- **Partir empeora**: confirma que acá no hay que hacer chunking.
- Gana en las tres redacciones (nDCG@8 0,87 / 0,83 / 0,82 contra 0,58 / 0,58 / 0,57), así que no depende de cómo arma la consulta el agente.
- `data/` coincide: nDCG@8 de 0,74 a 0,98.

### E2 · Fichas por prenda

Regla: el menor k que conserva el 98% de la viabilidad máxima.

| k | 3 | 5 | 8 | 12 | 20 | 32 | 40 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| viable, texto anterior | 0,36 | 0,49 | 0,61 | 0,76 | 0,88 | 0,96 | 0,98 |
| viable, texto elegido | 0,74 | 0,86 | 0,91 | 0,95 | 0,96 | 0,97 | 0,99 |

La regla da **38** con el texto elegido (con el anterior daba 42, más de lo que el agente trae). **Se deja la regla del agente (40):** ahorrar dos fichas no justifica tocar `src/agent/`.

### E1 y E4 · Texto de las guías y umbral de evidencia

| Variante | Recall@1 | MRR | Costo con 0,55 | Menor costo | en el umbral |
| --- | --- | --- | --- | --- | --- |
| texto (antes) | 0,63 | 0,75 | 7 | 7 | 0,57 (0,55-0,59) |
| partido en cláusulas | 0,44 | 0,63 | 11 | 3 | 0,71 (0,71-0,72) |
| texto + cláusulas | 0,50 | 0,68 | 11 | 3 | 0,71 (0,71-0,72) |
| **texto + encabezado** | **0,69** | **0,78** | 7 | **3** | **0,70 (0,68-0,72)** |

- **Propuesta:** texto + encabezado (la parte antes de «:» o «;»), con umbral **0,70**. En `data/` el tramo óptimo es 0,69-0,72: el mismo valor. El `holdout` la rechazó.
- En `data/full`, con el texto anterior **ningún umbral mejora**; la ganancia viene del vector del encabezado.
- Con la propuesta, «casamiento de día» pasaba a GUIA-22 (0,99) y «cóctel o after office» subía de 0,38 a 0,97.
- Con 0,70 seguían rechazados tres eventos cubiertos: «primer día en la oficina» (0,60), «picnic de día en un parque» (0,60) y «almuerzo al aire libre» (0,49).

### E3 · Guías por consulta y facetas

324 combinaciones, con el texto de guías y el umbral propuestos. Se promedian los dos corpus porque solo `data/` tiene partes sin guía que las cubra, que es lo que el umbral de faceta tiene que rechazar.

| | Guías por consulta | Umbral de faceta | Pregunta por prenda propia | Partes citables | Precisión de citas | Guías de más |
| --- | --- | --- | --- | --- | --- | --- |
| antes | 3 | 0,50 | «colores que combinan con {prenda}» | 0,87 | 0,85 | 1,6 |
| **propuesta** | **1** | **0,60** | **«qué va con {prenda}»** | **0,91** | **0,92** | **0,35** |

La pregunta de temporada no cambia («qué telas usar en {temporada}»; empató con «qué ponerse en»).

**Sobre la base aplicada** (texto de guías y umbral anteriores, consulta sin prendas propias; `applied_facets` en `sweep.json`) gana la misma combinación:

| `tune` | Partes citables | Precisión de citas | Guías de más |
| --- | --- | --- | --- |
| aplicado, los dos corpus | 0,74 | 0,81 | 2,3 |
| 1 guía, umbral 0,60, «qué va con {prenda}» | 0,78 | 0,88 | 0,55 |
| en `data/full` | 0,69 → 0,73 | 0,85 → 0,88 | 2,2 → 0,6 |
| en `data/` | 0,78 → 0,83 | 0,77 → 0,87 | 2,4 → 0,5 |

No se aplica: sobre esta base no se probó en `holdout`, y el de esta ronda ya se leyó.

### E5 · Búsqueda híbrida (BM25 + vectorial)

BM25 escrito en `src/rag/hybrid.py` (sin dependencias nuevas), fusionado con el orden vectorial por *reciprocal rank fusion* (filmina 52 de la clase 2). El contrato fija `Context.score` como la similitud coseno (invariante 8): la fusión puede decidir **qué fuentes entran**, no cómo las ordena el turno. Regla: se adopta un peso léxico solo si gana recall@12 con intervalo por encima de cero (en guías, MRR).

Fichas, `data/full`:

| Peso léxico | recall@12 sobre textos anteriores | recall@12 sobre textos propuestos | viable@12 / viable@40 sobre propuestos |
| --- | --- | --- | --- |
| 0 (solo vectores) | 0,49 | 0,76 | 0,95 / 0,99 |
| 0,2 | 0,52 | 0,76 | 0,96 / 1,00 |
| 0,5 | 0,61 | 0,76 | 0,97 / 1,00 |
| 1 (solo palabras) | 0,58 | 0,67 | 0,86 / 1,00 |

- Sobre los textos anteriores ayuda (+0,11 [+0,06; +0,18] con 0,5). **Sobre los propuestos, que son los aplicados, no gana recall@12: no se adopta.** Las líneas por ocasión ya hacen el trabajo léxico. Con 0,5 sí sube algo viable@12 (+0,02 [0,00; 0,05]).
- Guías, sobre el texto que se aplica: con peso 0,2 el MRR pasa de 0,75 a 0,82 (+0,075 [+0,016; +0,153]) y la guía correcta del evento de 0,71 a 0,88, con el mismo costo de evidencia (7). En `data/` no empeora (+0,03 [0,00; 0,09]). Sobre el texto propuesto, que se rechazó, la ganancia era marginal (peso 0,1: +0,03 [0,0003; 0,09]).
- **En guías no se adopta en esta ronda:** no entró en lo que se controló en `holdout`.

### E6 · Construcción de la consulta

Antes del ajuste, el agente mandaba una sola consulta con todas las prendas buscadas y las propias. Para medirlo, cada pedido se arma como un conjunto completo (una segunda prenda buscada y una propia). Variantes sobre los textos propuestos (el de las fichas es el aplicado), `data/full`:

| Consulta | Cambia | recall@12 | viable@12 / @40 | nDCG@8 |
| --- | --- | --- | --- | --- |
| con las prendas propias (antes) | — | 0,75 | 0,93 / 0,99 | 0,82 |
| **sin las prendas propias** | orden y selección | **0,79** | **0,97** / 0,99 | **0,89** (+0,07 [+0,04; +0,11]) |
| una consulta por prenda | selección | 0,73 | 0,93 / 1,00 | 0,82 |
| por prenda y sin propias | selección | 0,76 | 0,95 / 1,00 | 0,82 |
| la de antes fusionada con una de atributos | selección | 0,78 | 0,96 / 1,00 | 0,82 |

`data/` no contradice: nDCG@8 sin propias de 0,95 a 0,99.

**Control de compatibilidad.** Las etiquetas anteriores no miran qué tiene el usuario, así que no ven lo que se pierde al sacarlo. Un segundo set premia los colores que recomiendan las guías con un pantalón negro (GUIA-12) o un saco negro (GUIA-21). Regla: sacar las prendas propias solo es aceptable si ahí el nDCG@8 medio no baja.

| 16 pedidos, `data/full`, textos propuestos | recall@12 | viable@12 | nDCG@8 |
| --- | --- | --- | --- |
| con las prendas propias | 0,62 | 1,00 | 0,80 |
| sin las prendas propias | 0,72 | 0,94 | 0,83 (+0,03 [−0,03; +0,08]) |

- **Elegida:** sacar las prendas propias de la consulta del turno. Siguen pidiendo su guía por faceta, así que las partes citables y la precisión de citas no cambian. Las guías de más por turno suben un poco en lo aplicado: de 2,0 a 2,2 en `data/full` y de 2,2 a 2,4 en `data/`.
- **Es la elección con menos respaldo:** en compatibilidad el intervalo cruza el cero, son 16 pedidos y los colores salen de solo dos guías. Con los textos anteriores, en `data/` (2 pedidos) baja de 0,82 a 0,68: la ganancia depende del texto indexado propuesto.

### Control en `holdout`

Regla escrita antes de leerlo (`src/rag/holdout.py`): un cambio se aplica solo si, en el 30% reservado y **en los dos corpus**, no empeoran las medidas por las que se eligió.

| Cambio | `data/full` antes → después | `data/` antes → después | Resultado |
| --- | --- | --- | --- |
| Texto indexado de las fichas (nDCG@8) | 0,61 → 0,83 | 0,57 → 0,90 | **pasa** |
| Consulta sin prendas propias (nDCG@8 de conjuntos / compatibilidad) | 0,74 → 0,85 / 0,72 → 0,75 | 0,86 → 0,89 / 1,00 → 1,00 | **pasa** |
| Guías con encabezado y umbral 0,70 (MRR / costo de evidencia) | 0,70 → 0,85 / 2 → 2 | 0,71 → 0,83 / **5 → 7** | **rechazado** |
| Ajustes de faceta (partes citables / precisión) | 0,91 → 0,91 / 1,00 → 1,00 | **1,00 → 0,80** / 1,00 → 1,00 | **rechazado** |

El `holdout` es chico (30 pedidos de fichas, 9 consultas de guías, 4 pedidos por faceta y 15 eventos en `data/full`; menos en `data/`): sirve para rechazar lo que hace daño, no para demostrar la ganancia.

### Control independiente: el benchmark

No eligió ningún parámetro. Se corre sin LLM (`AGENT_LLM=off`) en `beb982c` (antes) y con el ajuste (después), y las métricas salen de `eval/results/<run_id>/report.md`:

```bash
python3 eval/run_benchmark.py --assistant src.agent:OutfitAssistant
```

- **Las decisiones, los productos y las citas son idénticos en los 9 turnos**; 5/5 casos aprueban.
- El texto de la respuesta cambia en la línea «El más parecido a tu pedido», que nombra uno sin stock en el talle: en el caso exitoso pasa de SAC-0417 a SAC-0233 (el README quedó actualizado), y en los dos turnos del saco verde desaparece, porque el más parecido es ahora el recomendado.

| Turno final | Antes | Después |
| --- | --- | --- |
| MRR de recuperación: típico / restricción / cambio de preferencia | 0,50 / 1,00 / 0,33 | **1,00 / 1,00 / 1,00** |
| Recall: restricción incumplida (los otros dos ya daban 1,00) | 0,83 | **1,00** |
| nDCG@5 de estilo, orden semántico | 0,86 / 0,70 / 0,81 | **1,00 / 1,00 / 1,00** |
| nDCG@5 de utilidad, orden semántico (típico / preferencia) | 0,50 / 0,63 | **0,65 / 1,00** |
| Consultas cuyo primero semántico se puede comprar | 0% | **50%** |
| nDCG@5 de estilo, orden híbrido | 0,94 / 0,91 / 0,88 | 0,95 / 0,97 / 0,89 |

### Candidatos para otra ronda

Piden pedidos y consultas nuevas para el `holdout`, no volver a leer el de esta.

- **BM25 en las guías** (E5): gana en `tune` sobre la base aplicada.
- **Una guía por consulta, umbral de faceta 0,60 y «qué va con»** (E3): gana en `tune` sobre la base aplicada.
- Sin correr: re-ranking (E7), MMR (E8) y otros modelos de embeddings (E9).

## Límites conocidos

- **La evidencia mira solo guías.** No comprueba que el catálogo tenga un producto para el pedido: eso lo dicen el stock y el ranking.
- **Un casamiento de día se justifica con la guía de noche.** El arreglo (encabezado de las guías) cayó en el control por `data/`, que no tiene guía de día. Corregirlo pide evidencia nueva.
- **El modelo confunde «noche» y «día».** En `data/full`, «saco para casamiento de noche en verano» pone primeros sacos celestes de casamiento de día (0,91), porque su línea difiere en una palabra. En promedio igual mejora: el primero cumple ocasión y temporada en 0,88 de los pedidos de noche (antes 0,79) y en 0,67 de los de día (antes 0,31; medición puntual, sin comando). La recomendación no se afecta: el ranking filtra por ocasión.
- **En `data/full` las guías quedan más abajo en la lista de fuentes.** Las líneas cortas puntúan cerca de 0,90 y las guías cerca de 0,75: en el caso exitoso del README, GUIA-07 pasa del puesto 2 al 27 de 85 (medición puntual). Las citas no cambian, pero la pestaña de fuentes las muestra abajo y una métrica que pondera el orden (context precision) puede bajar ahí.
- **Productos con los mismos atributos empatan.** Se ordenan por id, así que en el orden semántico siempre sale primero el mismo.
- **La ganancia de las fichas es en parte por construcción:** la relevancia se define por los atributos del catálogo, y la variante ganadora los escribe en los vectores. Son datos reales del catálogo y mejora también con paráfrasis, pero no mide afinidad de estilo. El benchmark es el control independiente.
- **El set de ajuste es chico y sintético.** La propuesta se midió donde se eligió, así que los números de `tune` son optimistas; las consultas de guías y las frases de evento se escribieron a mano y nadie las revisó. En la primera ronda, además, una combinación quedó en lados distintos de la partición en cada corpus (camisa, casamiento de noche, verano: 2 de los 30 pedidos del `holdout` de `data/full`), y los intervalos remuestreaban pedidos en lugar de combinaciones, así que quedan angostos. Ninguna de las dos cosas se corrigió volviendo a leer ese `holdout`.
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

Para repetir las mediciones del ajuste, ver «Cómo repetirlo».

## Qué no incluye

Entender el pedido (`understand_request`), el perfil, el ranking, la llamada a `check_stock`, la elección de la `decision`, el estado de la conversación y la interfaz son del agente: `docs/AGENT.md`.
