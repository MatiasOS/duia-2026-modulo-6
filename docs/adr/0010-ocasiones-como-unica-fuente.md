# ADR-0010 · Las ocasiones del producto como única fuente de aptitud por evento

**Estado:** Aceptada

## Contexto

Que una prenda sirva para un casamiento de noche se guardaba en un booleano propio, `fits_night_wedding`. Estaba en el catálogo, la base de stock, el índice RAG, el validador, el CSV y la página de administración. Después llegó `occasions`, una lista con siete ocasiones (`night_wedding`, `day_wedding`, `cocktail`, `office`, `outdoor`, `casual`, `formal`), y el agente la usó para los eventos `other`.

El casamiento de noche quedó guardado dos veces: en el catálogo de instalación, los dos datos coincidían en las 200 prendas. Además, sumar un evento con el mismo criterio pedía una columna más en cada una de esas capas, y `docs/DATOS_NUEVOS.md` indicaba hacerlo así.

## Decisión

**1. `occasions` es la única fuente.** Un producto sirve para la ocasión X si X está en su lista `occasions`. Un producto sin `occasions` no sirve para ningún evento. No se agregan columnas por ocasión.

**2. Una sola regla para todos los eventos.** El agente traduce el evento a una ocasión y marca `fits_occasion` en la etapa de stock. `night_wedding` es a la vez evento del contrato y ocasión; para `other`, la ocasión se reconoce en las palabras del usuario. El oráculo aplica la misma pertenencia: `other` nunca es una ocasión, así que sigue sin avalarse (ADR-0005).

**3. En la base de stock, la lista va como texto.** `products.occasions` guarda la lista separada por comas. Ningún SQL filtra por ocasión y la base se reconstruye desde `data/`, así que una tabla aparte no aporta nada hoy.

## Consecuencias

- El vocabulario también tiene una sola fuente: `OCCASIONS` en `src/infra/validate.py`. Sumar una ocasión es agregarla ahí, con su patrón en `src/agent/rules.py`, su nombre en `src/infra/representations.py` (ADR-0012; un test controla que estén todos) y su etiqueta en la página de administración (un test controla que la página ofrezca las mismas), y declararla en los productos que sirven. Que el benchmark la evalúe como evento propio sigue siendo un cambio de contrato (`EVENTS`, regla 6 de `AGENTS.md`).
- En `data/catalog.json`, las 8 prendas aptas para casamiento de noche declaran `"occasions": ["night_wedding"]` y nada más. El seed lleva la misma información que antes y los esperados de `eval/fixtures/cases.json` no cambian.
- El contrato no cambia: `EVENTS` sigue siendo `night_wedding` y `other`. ADR-0005 (el oráculo) y ADR-0009 (eventos `other`) se actualizaron para decir de dónde sale la aptitud.
- Una base de stock construida antes de este cambio conserva la columna vieja y, en el seed, tiene `occasions` vacío: el agente no recomendaría nada para un casamiento de noche. Por eso una base es actual solo si las columnas de `products` son las de `SCHEMA` (`src/infra/stock_db.py`): `run.py` la reconstruye y `StockDB` la rechaza con el comando para hacerlo.
- Un CSV con columnas que el catálogo no tiene, como uno exportado antes de este cambio, se importa sin ellas y con un aviso que las nombra.
- Si algún día hace falta filtrar por ocasión en SQL, la lista pasa a una tabla `product_occasions(sku, occasion)` sin tocar `data/`.

## Alternativas consideradas

- **Un booleano por evento** (`fits_night_wedding`, `fits_<evento>`): rechazada. Duplica `occasions` y obliga a tocar seis capas por cada evento nuevo.
- **Tabla normalizada `product_occasions`**: postergada. Es la forma relacional de manual, pero hoy ninguna consulta la usaría.
