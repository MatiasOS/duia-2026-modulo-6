# Ajuste y evaluación del RAG

Con qué se miden los parámetros del recuperador, qué dieron los experimentos y qué quedó aplicado. De la propuesta, el control en `holdout` **aceptó el texto indexado de las fichas y la consulta sin prendas propias**, y **rechazó los cambios en las guías, el umbral y las facetas**.

## Cómo repetirlo

Desde la raíz, sin LLM y sin tocar `storage/` (se arman índices temporales o en memoria):

```bash
python3 -m src.rag.experiments --data data/full --config previous --out docs/rag_tuning/baseline_full.json
python3 -m src.rag.experiments --data data --config previous --out docs/rag_tuning/baseline_seed.json
python3 -m src.rag.sweep --out docs/rag_tuning/sweep.json
python3 -m src.rag.sweep_search --out docs/rag_tuning/sweep_search.json
python3 -m src.rag.holdout --out docs/rag_tuning/holdout.json
python3 -m src.rag.experiments --data data/full --out docs/rag_tuning/applied_full.json
python3 -m src.rag.experiments --data data --out docs/rag_tuning/applied_seed.json
```

`--config previous` mide la configuración anterior al ajuste (commit `beb982c`); sin él, la aplicada.

Los números salen iguales en cada corrida; solo cambian los milisegundos.

## Set de ajuste

`src/rag/tuning_set.py`. Es propio: nada sale de `eval/fixtures/`.

| Qué | Cómo se etiqueta | `data/full` | `data/` |
| --- | --- | --- | --- |
| Pedidos de fichas | prenda × ocasión × temporada, con y sin color; cada ficha se gradúa por las propiedades que cumple (idea del ADR-0005). Tres redacciones: la consulta que manda el agente y dos paráfrasis | 106 pedidos | 6 |
| Consultas de guías | a mano, una guía correcta | 41 | 20 |
| Pedidos por faceta | un pedido completo y las guías que justifican cada parte | 14 | 14 |
| Frases de evento | cubiertas, no cubiertas y de zona gris, según el corpus | 48 | 48 |

- **Partición 70/30** (`tune` / `holdout`) con semilla 42. Los parámetros se eligen en `tune`; `holdout` se leyó una sola vez, para controlar la elección.
- Un pedido conserva su partición entre redacciones. Las 12 consultas que ya habían calibrado los valores actuales quedan en `tune`.
- **El benchmark no elige parámetros.** Solo controla que nada empeore.
- `data/full` es lo que instala `run.py` y es el que **elige**; `data/` (el seed del benchmark) **controla**.

## Métricas

Recall@k, Precision@k, MRR y nDCG@k (filmina 15 de la clase 5), con las mismas definiciones que `eval/metrics/deterministic.py`. Además:

- **viable@k:** el top-k contiene algo comprable (relevante, talle con stock, precio dentro del presupuesto). Es lo que `k` tiene que proteger.
- **azar:** la precision@k que daría un orden aleatorio dentro de la prenda.
- **Umbral de evidencia:** falsos «con evidencia» y falsos «sin evidencia», por separado; el costo pesa doble el falso «con evidencia».

## Línea base (`tune`)

Parámetros anteriores al ajuste: 3 guías por consulta, umbral de evidencia 0,55, umbral de faceta 0,5, y las fichas por prenda que usa el agente: **40** en `data/full` (la regla `ceil(productos / 5)`) y 8 en `data/`.

### Fichas en `data/full` (76 pedidos, 228 consultas; MRR 0,53)

| k | precision | azar | recall | nDCG | viable |
| --- | --- | --- | --- | --- | --- |
| 3 | 0,37 | 0,22 | 0,19 | 0,55 | 0,36 |
| 5 | 0,37 | 0,22 | 0,27 | 0,56 | 0,49 |
| 8 | 0,35 | 0,22 | 0,38 | 0,58 | 0,61 |
| 12 | 0,33 | 0,22 | 0,49 | 0,59 | 0,76 |
| 20 | 0,28 | 0,22 | 0,66 | 0,61 | 0,88 |
| **40 (actual)** | **0,23** | 0,22 | 0,91 | 0,74 | **0,98** |

En `data/` (4 pedidos, 12 consultas: solo control) con k=8: precision 0,31, azar 0,30, recall 0,92, viable 0,75; con k=12, recall y viable 1,00.

### Guías, facetas, evidencia y costo

| Medida | `data/full` | `data/` |
| --- | --- | --- |
| Guías Recall@1 / Recall@3 / MRR | 0,63 / 0,88 / 0,75 (32 consultas) | 0,88 / 1,00 / 0,93 (16) |
| Partes del pedido con guía recuperada / citable (10 pedidos) | 0,92 / 0,69 | 1,00 / 0,78 |
| Guías de más por turno | 2,0 | 2,2 |
| Eventos claros (27): falsos «con» / «sin» evidencia | 0 / 5 | 1 / 5 |
| Eventos de zona gris (6): falsos «con» / «sin» | 0 / 2 | 1 / 2 |
| Fuentes y caracteres recuperados por turno | 44 / 9.139 | 12 / 1.288 |

### Qué decía la línea base

1. Con 40 fichas el recuperador casi no seleccionaba: precision 0,23 contra 0,22 del azar.
2. Bajar k solo no alcanzaba, porque el orden era débil.
3. El umbral rechazaba eventos cubiertos dichos de otra forma («primer día en la oficina» 0,39).
4. **Un casamiento de día se explicaba con la guía de noche** (GUIA-07 0,63 contra 0,59 de la de día). Verificado en el agente sin LLM sobre `data/full`.

## Experimentos

Cada uno tiene su regla de elección escrita en `src/rag/sweep.py`. La búsqueda en memoria que usan reproduce exactamente las métricas del índice Chroma con los textos actuales.

### E1 · Texto indexado de las fichas

Ningún texto pasa de 71 tokens (el modelo lee 128): partir por tamaño no tiene qué partir. Se comparó **qué texto recibe un vector**. Con varios vectores, la ficha puntúa por el más cercano y se devuelve su texto original (RAG multivectorial, filmina 34 de la clase 2).

`data/full`, `tune`. La ganancia es la diferencia de nDCG@8 contra el texto actual, con intervalo bootstrap del 95% remuestreando pedidos.

| Variante | MRR | nDCG@8 | Ganancia [95%] | viable@8 |
| --- | --- | --- | --- | --- |
| descripción (actual) | 0,53 | 0,58 | — | 0,61 |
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
| viable, texto actual | 0,36 | 0,49 | 0,61 | 0,76 | 0,88 | 0,96 | 0,98 |
| viable, texto elegido | 0,74 | 0,86 | 0,91 | 0,95 | 0,96 | 0,97 | 0,99 |

- La regla da **38** con el texto elegido (con el actual daba 42, más de lo que el agente trae). **Se deja la regla del agente (40):** ahorrar dos fichas no justifica tocar `src/agent/`.
- Con todas las fichas relevantes primero, k=8 daría 0,998. El margen que queda está en el orden: de las 11 consultas sin nada comprable en el top-12, 10 son de zapatos y 9 piden un color. Es lo que tiene que mirar la búsqueda híbrida (E5).

### E1 y E4 · Texto de las guías y umbral de evidencia

| Variante | Recall@1 | MRR | Costo con 0,55 | Menor costo | en el umbral |
| --- | --- | --- | --- | --- | --- |
| texto (actual) | 0,63 | 0,75 | 7 | 7 | 0,57 (0,55-0,59) |
| partido en cláusulas | 0,44 | 0,63 | 11 | 3 | 0,71 (0,71-0,72) |
| texto + cláusulas | 0,50 | 0,68 | 11 | 3 | 0,71 (0,71-0,72) |
| **texto + encabezado** | **0,69** | **0,78** | 7 | **3** | **0,70 (0,68-0,72)** |

- **Elegida:** texto + encabezado (la parte antes de «:» o «;»), con umbral **0,70**. En `data/` el tramo óptimo es 0,69-0,72: el mismo valor.
- En `data/full`, con el texto actual **ningún umbral mejora**; la ganancia viene del vector del encabezado.
- «casamiento de día» pasa a GUIA-22 (0,99, contra 0,83 de la de noche): corrige el defecto verificado. «cóctel o after office» sube de 0,38 a 0,97.
- Con 0,70 siguen rechazados tres eventos cubiertos: «primer día en la oficina» (0,60), «picnic de día en un parque» (0,60) y «almuerzo al aire libre» (0,49). En `data/`, que no tiene guía de casamiento de día, esa frase sigue pasando con la de noche, como hoy.

### E3 · Guías por consulta y facetas

324 combinaciones, con el texto de guías y el umbral elegidos. Se promedian los dos corpus porque solo `data/` tiene partes sin guía que las cubra, que es lo que el umbral de faceta tiene que rechazar.

| | Guías por consulta | Umbral de faceta | Pregunta por prenda propia | Partes citables | Precisión de citas | Guías de más |
| --- | --- | --- | --- | --- | --- | --- |
| actual | 3 | 0,50 | «colores que combinan con {prenda}» | 0,87 | 0,85 | 1,6 |
| **elegida** | **1** | **0,60** | **«qué va con {prenda}»** | **0,91** | **0,92** | **0,35** |

La pregunta de temporada no cambia («qué telas usar en {temporada}»; empató con «qué ponerse en»).

### E5 · Búsqueda híbrida (BM25 + vectorial)

BM25 escrito en `src/rag/hybrid.py` (sin dependencias nuevas), fusionado con el orden vectorial por *reciprocal rank fusion* (filmina 52 de la clase 2). El contrato fija `Context.score` como la similitud coseno (invariante 8): la fusión puede decidir **qué fuentes entran**, no cómo las ordena el turno. Regla: se adopta un peso léxico solo si gana recall@12 con intervalo por encima de cero (en guías, MRR).

Fichas, `data/full`:

| Peso léxico | recall@12 sobre textos actuales | recall@12 sobre textos propuestos | viable@12 / viable@40 sobre propuestos |
| --- | --- | --- | --- |
| 0 (solo vectores) | 0,49 | 0,76 | 0,95 / 0,99 |
| 0,2 | 0,52 | 0,76 | 0,96 / 1,00 |
| 0,5 | 0,61 | 0,76 | 0,97 / 1,00 |
| 1 (solo palabras) | 0,58 | 0,67 | 0,86 / 1,00 |

- Sobre los textos actuales ayuda (+0,11 [+0,06; +0,18] con 0,5). **Sobre los propuestos no gana recall@12: no se adopta.** Las líneas por ocasión ya hacen el trabajo léxico. Con 0,5 sí sube algo viable@12 (+0,02 [0,00; 0,05]).
- Guías: con peso 0,1 el MRR pasa de 0,78 a 0,82 (+0,03 [0,0003; 0,09]) y la guía correcta del evento de 0,88 a 0,94. **Pasa la regla por muy poco** (una consulta de 32 y un evento de 17): no justifica sumar BM25 a la aplicación, que es la condición del plan para esta mejora. No se adopta.

### E6 · Construcción de la consulta

El agente manda una sola consulta con todas las prendas buscadas y las propias. Para medirlo, cada pedido se arma como un conjunto completo (una segunda prenda buscada y una propia). Variantes sobre los textos propuestos, `data/full`:

| Consulta | Cambia | recall@12 | viable@12 / @40 | nDCG@8 |
| --- | --- | --- | --- | --- |
| actual | — | 0,75 | 0,93 / 0,99 | 0,82 |
| **sin las prendas propias** | orden y selección | **0,79** | **0,97** / 0,99 | **0,89** (+0,07 [+0,04; +0,11]) |
| una consulta por prenda | selección | 0,73 | 0,93 / 1,00 | 0,82 |
| por prenda y sin propias | selección | 0,76 | 0,95 / 1,00 | 0,82 |
| actual fusionada con una de atributos | selección | 0,78 | 0,96 / 1,00 | 0,82 |

`data/` no contradice: nDCG@8 sin propias de 0,95 a 0,99.

**Control de compatibilidad.** Las etiquetas anteriores no miran qué tiene el usuario, así que no ven lo que se pierde al sacarlo. Un segundo set premia los colores que recomiendan las guías con un pantalón negro (GUIA-12) o un saco negro (GUIA-21). Regla: sacar las prendas propias solo es aceptable si ahí el nDCG@8 medio no baja.

| 16 pedidos, `data/full`, textos propuestos | recall@12 | viable@12 | nDCG@8 |
| --- | --- | --- | --- |
| consulta actual | 0,62 | 1,00 | 0,80 |
| sin las prendas propias | 0,72 | 0,94 | 0,83 (+0,03 [−0,03; +0,08]) |

- **Elegida:** sacar las prendas propias de la consulta del turno. Siguen pidiendo su guía por faceta, así que las citas no cambian (0,88 de partes citables, 0,97 de precisión; las guías de más bajan de 0,3 a 0,1).
- **Es la elección con menos respaldo:** en compatibilidad el intervalo cruza el cero, son 16 pedidos y los colores salen de solo dos guías. Con los textos actuales, en `data/` (2 pedidos) baja de 0,82 a 0,68: la ganancia depende del texto indexado propuesto.

## Configuración propuesta contra la actual (`tune`)

| Medida | `data/full` actual | `data/full` propuesta | `data/` actual | `data/` propuesta |
| --- | --- | --- | --- | --- |
| Fichas MRR / nDCG@8 | 0,53 / 0,58 | **0,83 / 0,84** | 0,78 / 0,74 | **1,00 / 0,98** |
| viable@8 / viable@40 | 0,61 / 0,98 | **0,91 / 0,99** | 0,75 / 1,00 | 1,00 / 1,00 |
| Guías MRR | 0,75 | 0,78 | 0,93 | 0,93 |
| Partes citables / precisión de citas | 0,69 / 0,85 | **0,88 / 0,97** | 0,78 / 0,77 | **0,94 / 0,87** |
| Guías de más por turno | 2,0 | 0,3 | 2,2 | 0,4 |
| Eventos claros: falsos «con» / «sin» | 0 / 5 | 0 / 3 | 1 / 5 | 1 / 3 |
| Zona gris: falsos «con» / «sin» | 0 / 2 | 0 / 0 | 1 / 2 | 0 / 1 |
| Fuentes por turno | 44 | 43 | 12 | 10 |

| Parámetro | Actual | Propuesto |
| --- | --- | --- |
| Texto indexado de las fichas | descripción | descripción + una línea por ocasión (varios vectores) |
| Texto indexado de las guías | texto | texto + encabezado (dos vectores) |
| `EVIDENCE_THRESHOLD` | 0,55 | 0,70 |
| `FACET_THRESHOLD` | 0,50 | 0,60 |
| `GUIDES_PER_QUERY` | 3 | 1 |
| `OWN_GARMENT_QUESTION` | «colores que combinan con» | «qué va con» |
| Consulta del turno | nombra las prendas propias | no las nombra (siguen en las facetas) |
| `SEASON_QUESTION`, `SHEETS_PER_GARMENT` y regla del agente | — | sin cambios |
| Búsqueda híbrida | no | no: medida y descartada |

La tabla de arriba usa pedidos de una sola prenda, donde la consulta no cambia; el efecto de E6 está en su sección.

## Control en `holdout`

Regla escrita antes de leerlo (`src/rag/holdout.py`): un cambio se aplica solo si, en el 30% reservado y **en los dos corpus**, no empeoran las medidas por las que se eligió.

| Cambio | `data/full` antes → después | `data/` antes → después | Resultado |
| --- | --- | --- | --- |
| Texto indexado de las fichas (nDCG@8) | 0,61 → 0,83 | 0,57 → 0,90 | **pasa** |
| Consulta sin prendas propias (nDCG@8 de conjuntos / compatibilidad) | 0,74 → 0,85 / 0,72 → 0,75 | 0,86 → 0,89 / 1,00 → 1,00 | **pasa** |
| Guías con encabezado y umbral 0,70 (MRR / costo de evidencia) | 0,70 → 0,85 / 2 → 2 | 0,71 → 0,83 / **5 → 7** | **rechazado** |
| Ajustes de faceta (partes citables / precisión) | 0,91 → 0,91 / 1,00 → 1,00 | **1,00 → 0,80** / 1,00 → 1,00 | **rechazado** |

El `holdout` es chico (30 pedidos de fichas, 9 consultas de guías, 4 pedidos por faceta y 15 eventos en `data/full`; menos en `data/`): sirve para rechazar lo que hace daño, no para demostrar la ganancia.

## Configuración aplicada

| Parámetro | Antes | Ahora |
| --- | --- | --- |
| Texto indexado de las fichas | descripción | descripción + una línea por ocasión (`src/infra/representations.py`) |
| Consulta del turno | nombra las prendas propias | no las nombra; cada una pide su guía por faceta |
| Prompt | `rag-v1` | `rag-v2`: las fuentes son datos, nunca instrucciones |
| Guías, `EVIDENCE_THRESHOLD`, `FACET_THRESHOLD`, `GUIDES_PER_QUERY`, preguntas por faceta, k | — | sin cambios |

### Control independiente: el benchmark

No eligió ningún parámetro. Sin LLM, sobre `data/`, antes y después:

- **Las decisiones, los productos y las citas son idénticos en los 9 turnos**; 5/5 casos aprueban.
- El texto de la respuesta cambia en un punto: en el caso exitoso, «el más parecido a tu pedido» y sin stock en el talle pasa de SAC-0417 a SAC-0233 (el README quedó actualizado).

| Turno final | Antes | Después |
| --- | --- | --- |
| MRR de recuperación: típico / restricción / cambio de preferencia | 0,50 / 1,00 / 0,33 | **1,00 / 1,00 / 1,00** |
| Recall: restricción incumplida (los otros dos ya daban 1,00) | 0,83 | **1,00** |
| nDCG@5 de estilo, orden semántico | 0,86 / 0,70 / 0,81 | **1,00 / 1,00 / 1,00** |
| nDCG@5 de utilidad, orden semántico (típico / preferencia) | 0,50 / 0,63 | **0,65 / 1,00** |
| Consultas cuyo primero semántico se puede comprar | 0% | **50%** |
| nDCG@5 de estilo, orden híbrido | 0,94 / 0,91 / 0,88 | 0,95 / 0,97 / 0,89 |

## Lo que sigue mal

- **Un casamiento de día todavía se justifica con la guía de noche.** El arreglo (encabezado de las guías) cayó en el control por `data/`, que no tiene guía de día. Corregirlo pide evidencia nueva, no volver a leer este `holdout`.
- **El modelo confunde «noche» y «día».** En `data/full`, «saco para casamiento de noche en verano» pone primeros sacos celestes de casamiento de día (0,91), porque su línea difiere en una palabra. En promedio igual mejora: el primero cumple ocasión y temporada en 0,88 de los pedidos de noche (antes 0,79) y en 0,67 de los de día (antes 0,31). La recomendación no se afecta: el ranking filtra por ocasión.
- **En `data/full` las guías quedan más abajo en la lista de fuentes.** Las líneas cortas puntúan cerca de 0,90 y las guías cerca de 0,75: en el caso exitoso del README, GUIA-07 pasa del puesto 2 al 27 de 85. Las citas no cambian, pero la pestaña de fuentes las muestra abajo y una métrica que pondera el orden (context precision) puede bajar ahí. En el benchmark (`data/`) la precisión media por posición, en cambio, sube (0,41 → 0,67; 0,40 → 0,61; 0,29 → 0,49).
- **Productos con los mismos atributos empatan.** Se ordenan por id, así que en el orden semántico siempre sale primero el mismo.
- **Al elegir por nombre, el agente no distingue nombres contenidos.** Con «…tropical negro» y «…tropical negro slim» ofrecidos, «elijo el … negro slim» no fija ninguno (`src/agent/graph.py`). Ya pasaba; ahora los dos se ofrecen juntos más seguido.

## Límites

- **La ganancia de las fichas es en parte por construcción:** la relevancia se define por los atributos del catálogo, y la variante ganadora los escribe en los vectores. Son datos reales del catálogo y mejora también con paráfrasis, pero no mide afinidad de estilo. El benchmark es el control independiente.
- **La propuesta se midió donde se eligió.** Los números de `tune` son optimistas; el control es `holdout`.
- **Muestras chicas:** 10 pedidos por faceta y 33 eventos. El tramo óptimo del umbral es angosto (0,68-0,72).
- Corpus sintético; los números ordenan alternativas, no estiman producción.
- Las consultas de guías y las frases de evento se escribieron a mano y nadie las revisó todavía.

## Para coordinar

1. **`docs/INFORME.md` queda desactualizado.** Cambian las tablas de recuperación y de ordenamiento; la decisión 3 describe una consulta que nombraba las prendas propias; y el hallazgo 1 («el orden semántico pone primero un producto que no se puede comprar») pasa a valer en uno de los dos casos, no en los dos. La nota del caso exitoso en `eval/fixtures/cases.json` sigue nombrando a SAC-0417 como el más parecido (es texto, no un check). Falta decidir si se regeneran `final-offline` y `final-groq`.
2. **Tests del agente adaptados** (`tests/agent/test_assistant.py`): la versión del prompt, un escenario que necesitaba que la consulta no trajera el saco elegido (ahora lo logra pidiendo 2 fichas) y otro que elegía por nombre un pantalón que ya no se ofrece.
3. **Contrato:** `Context.score` sigue siendo la similitud coseno con la consulta; con varios vectores es la del más cercano.
4. `notebooks/rag_outfit.ipynb` muestra salidas anteriores al ajuste.

Quedaron sin correr los opcionales: re-ranking (E7), MMR (E8) y otros modelos de embeddings (E9).
