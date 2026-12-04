# ADR-0007 · Almacenamiento local: SQLite para el stock, Chroma para el RAG

**Estado:** Aceptada. ADR-0012 (propuesta) amplía la decisión 2: una fuente puede tener varios vectores.

## Contexto

El enunciado pide verificar talle, stock y precio contra una fuente estructurada, y recuperar fichas y guías con RAG o similar. `docs/TRAZABILIDAD.md` dejaba abierta la base de stock ("JSON, SQLite o NoSQL") y `requirements.txt` listaba `chromadb` sin decisión. El contrato (`docs/CONTRACT.md`) fija la herramienta `check_stock(sku, size) -> {"stock", "price"}` y exige que los ids y los `kind` de lo recuperado existan en `data/`.

El enunciado también exige credenciales fuera del repo y un README reproducible desde una copia limpia. El corpus es chico: 17 fichas y 8 guías de unos 100 caracteres.

## Decisión

**1. Stock en SQLite** (módulo `sqlite3` de la stdlib), en `storage/outfit.db`. Dos tablas, `products` y `stock`, generadas desde `data/catalog.json`. El agente abre la base con `mode=ro`: la solo lectura la impone la conexión, no un prompt (lección de `text-to-sql-agent`, Clase 6). Un sku inexistente lanza `UnknownProductError`; no se informa como precio 0.

**2. Índice RAG en Chroma** con `PersistentClient`, en `storage/chroma/`, siguiendo `RAG_Chroma_Colab.ipynb` (Clase 2): distancia coseno fijada al crear la colección (Chroma la conserva al reabrirla), embeddings normalizados y carga con `upsert`. Cada documento conserva su id de fuente y su `kind`. La colección guarda el nombre del modelo de embeddings y se niega a abrirse con otro.

**3. Modelo de embeddings:** `paraphrase-multilingual-MiniLM-L12-v2` (384 dimensiones), el multilingüe de la Clase 2. El corpus y las consultas están en español, y el notebook de Redis mostró que un modelo solo inglés recupera peor.

**4. Todo se reconstruye desde `data/`** con `python3 -m src.infra.build`. Los archivos de `storage/` no se versionan.

## Consecuencias

- No hay cuentas, servidores ni credenciales: la cátedra reproduce todo con `pip install` y un comando.
- La infraestructura solo recupera. Decidir que la evidencia es insuficiente es tarea del agente, por eso cada resultado trae su score de similitud.
- Cambiar el modelo de embeddings obliga a reindexar.
- No se usa ninguna base NoSQL: el enunciado la trata como opcional ("si se usa"). La persistencia del estado de la conversación queda como extensión.

## Alternativas consideradas

- **MongoDB Atlas** (Clase 2, `rag_langchain_mongodb`): rechazada por la fricción de cuentas, clúster, allowlist de IP y credenciales para que la cátedra reproduzca la entrega. El índice vectorial de Atlas, además, se construye de forma asíncrona.
- **Redis y Neo4j** (Clase 2): rechazadas por el mismo costo operativo y porque no aportan nada para 25 documentos.
- **JSON en memoria** (lo que hoy hace `eval/seed.py`): rechazada para el agente. No demuestra una consulta contra una base y no impone solo lectura.
- **FAISS** (`RAG_Colab`): no guarda metadatos ni ids por documento, que el contrato necesita.
