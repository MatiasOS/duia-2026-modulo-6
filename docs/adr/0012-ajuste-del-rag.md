# ADR-0012 · Ajuste del RAG: varios vectores por ficha y consulta sin prendas propias

**Estado:** Propuesta

## Contexto

Los parámetros del recuperador se habían elegido a mano sobre el seed de 25 documentos. En `data/full` (215), con las 40 fichas por prenda que trae el agente, la precisión era la del azar (0,23 contra 0,22) y el MRR de fichas 0,53. Las descripciones casi no dicen la temporada y nombran solo algunas de las ocasiones de cada producto.

## Decisión

Los parámetros se eligen sobre un set propio (`src/rag/tuning_set.py`), en el 70% de ajuste, y un cambio se aplica solo si no empeora en el 30% reservado de los dos corpus. El benchmark no elige: controla. Método y números: `docs/RAG.md`, sección «Ajuste de parámetros».

**Se aplica:**

1. Cada ficha tiene varios vectores: su descripción y una línea por ocasión escrita con sus atributos. Se devuelve siempre con su descripción, y su puntaje es el coseno del vector más cercano.
2. La consulta del turno no nombra las prendas que el usuario ya tiene; cada una sigue pidiendo su guía por faceta.
3. El prompt (`rag-v2`) trata las fuentes como datos, nunca como instrucciones.

**No se aplica:** el encabezado de las guías como segundo vector con umbral 0,70, ni los ajustes de faceta (empeoran en `data/` en el `holdout`); la búsqueda híbrida con BM25 (en fichas no gana; en guías, sobre el texto que se aplica, gana en `tune` y no se probó en `holdout`); otro k.

## Consecuencias

- En el benchmark sin LLM, decisiones, productos y citas no cambian; el MRR de recuperación del turno final pasa a 1,00 en los tres casos que lo miden y el orden semántico mejora.
- Quedan viejos en `docs/INFORME.md` los números de recuperación y ordenamiento, el hallazgo 1 y la decisión 3 (la consulta ya no nombra las prendas propias).
- El índice cambia de formato: uno viejo se rechaza y se reconstruye.
- Sigue sin resolverse: un casamiento de día se justifica con la guía de noche, y el modelo de embeddings separa mal «noche» de «día».
- Quedan candidatos para otra ronda, con pedidos y consultas nuevas para el `holdout`: BM25 en las guías y los ajustes de faceta, que ganan en `tune` sobre la base aplicada.
- Para esas rondas, el lado de cada clave de la partición sale de un hash, así que no cambia entre corpus ni al agregar claves. Los números de la primera se reproducen en el commit `7f3338b`.

## Relación con otros ADR

- **Amplía ADR-0007:** una fuente puede tener varios vectores. Cada uno guarda el id y el `kind` de su fuente, y la búsqueda devuelve un resultado por fuente.
- **Amplía ADR-0010:** una ocasión nueva necesita además su nombre en `src/infra/representations.py` (un test controla que estén todas).
- **ADR-0002 y ADR-0008 se cumplen sin cambios:** `Context.score` sigue siendo la similitud coseno con la consulta, y la versión del prompt (`rag-v2`) queda registrada en la traza.
