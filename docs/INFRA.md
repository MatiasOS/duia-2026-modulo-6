# Infraestructura de datos

Base de stock (SQLite) e índice RAG (Chroma). Código en `src/infra/`, tests en `tests/infra/`. La decisión y sus alternativas están en `docs/adr/0007-almacenamiento-local-sqlite-y-chroma.md`.

Todo es local y se reconstruye desde `data/`. No hay servicios externos ni credenciales.

## Preparar y verificar

Python 3.11. Desde la raíz del repo (en Windows con conda, `python` en lugar de `python3`):

```bash
pip install -r requirements.txt            # ver la nota del entorno compartido en requirements.txt
python3 -m src.infra.build                  # crea storage/outfit.db y storage/chroma/
python3 -m unittest discover -s tests -t .  # tests de la infraestructura
```

`python3 -m src.infra.build` es idempotente (reconstruye todo) y acepta `--stock-only` o `--index-only`. La primera vez descarga el modelo de embeddings de Hugging Face (queda en caché). Si cambia algo en `data/`, hay que volver a correrlo: `storage/` deriva de `data/` y no se edita a mano (regla 7 de `AGENTS.md`). `storage/` no se versiona. Las variables opcionales (`STORAGE_DIR`, `EMBEDDING_MODEL`) están en `.env.example`.

**Cada dataset tiene su storage.** Sin `STORAGE_DIR`, la carpeta generada sale de `DATA_DIR`: `data` → `storage/` y `data/full` → `storage/full/`. Así `DATA_DIR=data/full python3 -m src.infra.build` construye `storage/full/` y no pisa el storage del benchmark. Un `STORAGE_DIR` explícito se respeta tal cual. `run.py` toma `DATA_DIR` de la terminal o de `.env` y, si no está en ninguno, usa `data/full`; `--seed` fija `DATA_DIR=data` y `STORAGE_DIR=storage` aunque el entorno diga otra cosa.

**El manifiesto.** Cada build deja `manifest.json` en el storage, con una entrada por parte: la base de stock registra la carpeta de datos y un hash de `catalog.json`; el índice, la carpeta, los hashes de `catalog.json` y `guides.json` y el modelo de embeddings. `--stock-only` e `--index-only` actualizan solo su parte, y el guardado de catálogo del admin también lo actualiza. El hash es del contenido: reindentar un JSON o cambiar sus fines de línea no cuenta como cambio.

El asistente compara el manifiesto con `DATA_DIR` al arrancar y no arranca si el storage es de otro catálogo, si un `data/*.json` cambió sin reconstruir o si la base y el índice salieron de datos distintos. El error (`StorageMismatchError`) nombra las dos carpetas, lo que cambió y el comando para reconstruir. `python run.py` hace la misma comparación y reconstruye solo. Un storage construido antes de que existiera el manifiesto no lo tiene: la primera vez hay que reconstruirlo (`python3 -m src.infra.build`, o dejar que `run.py` lo haga).

## Cómo la usa el agente

```python
from src.infra.config import load_settings
from src.infra.corpus_index import CorpusIndex
from src.infra.stock_db import StockDB

settings = load_settings()

stock = StockDB(settings.stock_db_path)          # solo lectura
stock.check_stock("SAC-0388", 50)                # {"stock": 3, "price": 198500}

index = CorpusIndex(settings.chroma_dir, settings.embedding_model)
index.search("saco azul oscuro liviano para verano", k=5, product_type="jacket")
index.search("¿qué me pongo para un casamiento de noche?", k=3, kind="guide")
```

Cada `SearchHit` trae `id`, `kind` (`sheet` o `guide`), `text` y `score` (similitud coseno, más alto es más cerca). El agente arma con eso los `Context` del trace (`docs/CONTRACT.md`).

## Base de stock (SQLite)

`storage/outfit.db`, generada desde `data/catalog.json`.

| Tabla | Columnas |
| --- | --- |
| `products` | `sku` (clave), `type`, `name`, `color_name`, `color_hex`, `price`, `season`, `image`, `occasions` (lista separada por comas) |
| `stock` | `sku`, `size` (texto), `units`; clave `(sku, size)` |

- `check_stock(sku, size)` devuelve `{"stock": int, "price": int}`. El talle puede ser `50` o `"50"`.
- Producto conocido en un talle que no tiene: `stock` 0 y su precio.
- Sku inexistente: lanza `UnknownProductError`. El contrato no define este caso; se eligió el error para que no se lea como precio 0.
- La base se escribe aparte y se reemplaza al final: un build fallido no deja una base a medias.

## Índice RAG (Chroma)

`storage/chroma/`, colección `corpus`, **25 documentos** (17 fichas de producto y 8 guías).

| Aspecto | Valor |
| --- | --- |
| Qué se indexa | de cada producto (`kind=sheet`), su `description` y una línea por ocasión escrita con sus atributos (`src/infra/representations.py`); de cada guía (`kind=guide`), su `text` |
| Varios vectores | un registro por vector; la búsqueda devuelve cada fuente una vez, con su `description` y el puntaje del vector más cercano; los empates se ordenan por id |
| Id | el de la fuente: `SAC-0388`, `CAM-1102`, `GUIA-07` |
| Metadatos | `kind` siempre; en fichas, además `type`, `season`, `color_name` |
| Chunking | ninguno: ningún texto pasa de 71 tokens (el modelo lee 128) |
| Modelo | `paraphrase-multilingual-MiniLM-L12-v2`, 384 dimensiones, embeddings normalizados |
| Métrica | coseno; `score = 1 − distancia` |
| Filtros | `kind` y `product_type`, aplicados dentro de la búsqueda vectorial |

Dos reglas que vienen del curso (`RAG_Chroma_Colab.ipynb`, filminas Clase 2):

- La métrica (coseno) y el nombre del modelo se fijan cuando `rebuild` crea la colección; Chroma los conserva al reabrirla, y `test_the_index_persists_and_keeps_the_cosine_metric` lo verifica.
- El mismo modelo indexa y consulta. La colección guarda el nombre del modelo y lanza `EmbeddingModelMismatchError` si se abre con otro: hay que reconstruir con `python3 -m src.infra.build --index-only`.
- Si el índice falta o está vacío (por ejemplo, tras un build cortado), leerlo lanza `IndexNotBuiltError`, el asistente no arranca y hay que correr `python3 -m src.infra.build`. Un build que falla al calcular los embeddings deja el índice anterior intacto.
- Un índice armado antes de que una fuente pudiera tener varios vectores se rechaza con `IndexNotBuiltError`; `run.py` lo reconstruye solo.

### Scores observados

Medidos con consultas propias, escritas para esta verificación (no son los casos del benchmark). Son una referencia del orden de magnitud; el umbral de "evidencia insuficiente" está calibrado en `docs/RAG.md`:

| Consulta (guías) | Mejor guía | Score |
| --- | --- | --- |
| "¿qué me pongo para un casamiento de noche?" | `GUIA-07` | 0,67 |
| "qué colores combinan con pantalón negro" | `GUIA-12` | 0,71 |
| "recital de rock" (evento no cubierto) | `GUIA-05` | 0,21 |

Son pocas consultas: indican el orden de magnitud, no una distribución.

## Qué no incluye

La recuperación para el agente, la decisión de evidencia y la generación con el LLM están en `src/rag/` (`docs/RAG.md`). Entender el pedido, el perfil, el ranking y la orquestación son del agente. La persistencia de las conversaciones es de la API (`src/api/sessions.py`): guarda el estado y cada turno en `conversations.db`, junto a la base de stock.

## Límites conocidos

- En Windows los archivos de Chroma quedan abiertos hasta cerrar el índice: usar `CorpusIndex.close()` antes de borrar un directorio de trabajo (los tests lo hacen).
- Los tests con el modelo real (`tests/infra/test_real_embeddings.py`) se saltan si faltan las librerías o si no se puede descargar el modelo.
- `eval/tests/test_code_language.py` revisa `eval/` y `src/`, pero no `tests/`. Los tests de `tests/` también se escriben en inglés (regla 9 de `AGENTS.md`).
