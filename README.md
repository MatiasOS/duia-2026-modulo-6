# Asistente conversacional para elegir un vestuario

TP grupal · Diplomatura en IA · Módulo 6 (Agentes, LLMs y RAG) · **Tema 2**.

Una persona busca un conjunto para una fiesta. El asistente registra el evento, el talle, el presupuesto y las prendas que ya tiene. Busca productos y guías de estilo con RAG y verifica talle, stock y precio en una base SQLite. Si nada es viable, nombra la restricción que bloquea y pregunta qué cambio aceptaría el usuario. La recomendación es verificable: cada producto lleva su ID, talle, stock y precio, separado de las prendas propias, y cita sus fuentes.

Informe del trabajo: [`docs/INFORME.md`](docs/INFORME.md). Esta rama unifica las dos implementaciones del chatbot (Claude y Codex): [`docs/COMPARACION.md`](docs/COMPARACION.md).

## Equipo

| Integrante | Parte | Dónde |
| --- | --- | --- |
| **Matías** | Evaluación: contrato, benchmark, métricas, juez LLM | `eval/`, `docs/CONTRACT.md`, ADR 0001–0006 y 0011 |
| **Jesús** | Datos y RAG: base de stock, índice Chroma, retriever, generador | `src/infra/`, `src/rag/`, ADR 0007–0008 |
| **Agustín** | Chatbot: agente LangGraph, API, página Streamlit, arranque único | `src/agent/`, `src/api/`, `src/ui/`, `run.py`, ADR 0009 |

El informe, el README y las decisiones abiertas son de los tres.

## Inicio rápido (desde una copia limpia)

Requisitos: **Python 3.11** y conexión a internet la primera vez (se descargan las dependencias y el modelo de embeddings). La clave de Groq es opcional: sin ella el asistente corre en modo offline, con reglas y plantillas, y aprueba el mismo benchmark.

```bash
git clone https://github.com/MatiasOS/duia-2026-modulo-6.git
cd duia-2026-modulo-6
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python run.py
```

Si ya tenés el repositorio original, entrá a `duia-2026-modulo-6` y actualizá `main` con `git switch main` y `git pull`. Si ya instalaste las dependencias, activá el entorno con `source .venv/bin/activate` y ejecutá `python run.py`. En PowerShell, creá el entorno con `py -3.11 -m venv .venv` y activalo con `.venv\Scripts\Activate.ps1`.

Abrí <http://localhost:8501> cuando veas `Page ready`. El comando de arranque:

1. Construye la base de stock (`storage/full/outfit.db`) y el índice RAG (`storage/full/chroma/`) si no existen o quedaron incompletos, por ejemplo tras un build cortado. Para reconstruirlos: `python run.py --rebuild`.
2. Levanta la **API con el agente y el RAG** en <http://localhost:8000>.
3. Cuando la API está lista (modelo de embeddings cargado), levanta la **página** en <http://localhost:8501>.

**Dos catálogos.** `python run.py` arranca con el **catálogo de instalación**: 200 prendas (50 sacos, 50 camisas, 50 pantalones y 50 pares de zapatos), de muchos colores (incluidos sacos negros y smokings), de día y de noche, con ocasiones (casamiento de noche o de día, cóctel, oficina…) y una foto cada una. Vive en `data/full/` y se genera con `python -m src.infra.demo_catalog`. Las fotos son de Pexels, de uso libre (pexels.com/license). El benchmark sigue usando el **set chico** de `data/` (17 prendas), porque sus esperados están escritos prenda por prenda. Para levantar la página con ese set: `python run.py --seed`. Cada catálogo tiene su carpeta generada: `storage/full/` y `storage/`.

`Ctrl+C` detiene los dos procesos. Opciones: `--offline` (no usa el LLM aunque haya clave), `--api-port`, `--ui-port`, `--api-only` y `--host`.

**Solo en esta máquina.** La API y la página escuchan en `127.0.0.1`: desde otra máquina de la red no responden. Para mostrar la demo a otras máquinas de la red: `python run.py --host 0.0.0.0`. Sin `ADMIN_PASSWORD`, `run.py` no arranca con una dirección que no sea la de esta máquina, porque cualquiera en la red podría cambiar el catálogo y los prompts desde el panel de administración. Las conversaciones (`/sessions`) no piden contraseña porque la página del chat las lista: con `--host 0.0.0.0`, cualquiera en la red puede leerlas o borrarlas.

### Servicios y configuración

| Servicio | ¿Requerido? | Configuración |
| --- | --- | --- |
| SQLite (stock) y Chroma (índice RAG) | sí, son locales | `STORAGE_DIR`, `EMBEDDING_MODEL` |
| Hugging Face (descarga del modelo de embeddings) | solo la primera vez | queda en la caché local |
| Groq (LLM del agente) | no: sin clave corre offline | `GROQ_API_KEY`, `AGENT_MODEL` (por defecto `qwen/qwen3.8-27b`), `AGENT_LLM=auto\|on\|off` |
| Juez LLM de la evaluación (compatible con OpenAI) | solo para correr el juez | `JUDGE_API_KEY`, `JUDGE_MODEL` (por defecto `gpt-6-luna`), `JUDGE_BASE_URL` (vacío es OpenAI) |

Para usar Groq, copiá el ejemplo con `cp .env.example .env` y completá `GROQ_API_KEY` en ese archivo. Luego ejecutá `python run.py`. Para el juez, completá `JUDGE_API_KEY` en el mismo archivo. Git ignora `.env`.

## Cómo probarlo

En la página, el panel izquierdo tiene **entradas preparadas** que corren la conversación completa con el perfil que corresponde. También se puede escribir en el chat. Debajo de cada respuesta, la sección **«¿Cómo llegó a esta respuesta?»** muestra el contexto entendido, las fuentes recuperadas con su score, las llamadas a `check_stock`, los tres rankings con el puntaje de cada candidato y las etapas cronometradas.

Los siguientes resultados por SKU son reproducibles con `python run.py --seed`. Con el catálogo de instalación pueden variar.

**Caso exitoso** (perfil `U-2041`, tres mensajes):

1. `Tengo un casamiento a la noche en enero. Busco un saco que combine con mi pantalón negro de vestir.` → pide el talle y el presupuesto.
2. `Talle 50. Hasta $280.000, y si alcanza una camisa M.` → recomienda SAC-0388 (talle 50, $198.500) + CAM-1102 (M, $54.900): total $253.400. Explica que SAC-0417, el más parecido, está agotado en talle 50, y cita GUIA-07, GUIA-03 y GUIA-12.
3. `Estos son los zapatos (Oxford negros, formales).` → mantiene la recomendación y suma los zapatos a las prendas propias.

**Caso problemático** (usuario nuevo, un mensaje):

- `Casamiento de noche en verano. Necesito un saco para mi pantalón negro. Uso talle 56 y tengo $120.000 como máximo.` → no hay combinación viable. Responde que bloquea el presupuesto, que sin ese límite hay opciones desde $134.000 (SAC-0233, SAC-0388), y pregunta qué cambio acepta. Si se le contesta `puedo subir hasta 140 mil`, recomienda SAC-0233.

Hay más entradas en la página: cambio de preferencia (color verde y $230.000), **otra opción y color descartado** («Mostrame otra opción», «Que no sea verde»), **camisa «si alcanza»** que no entra en el presupuesto, evidencia insuficiente (una «gala de disfraces espacial en la playa») y dato faltante.

**Cliente que conversa.** El selector de la izquierda simula qué cliente de la tienda está hablando, como si hubiera iniciado sesión. `U-2041` y `U-3187` tienen historial de compras (colores habituales y rango de precios), que pesa en el orden de las recomendaciones. «Cliente nuevo» no tiene historial y se ordena por lo más vendido.

**Comprar una sola prenda o armar un conjunto.** Podés pedir cualquiera de las cuatro categorías, sola o combinada. Por ejemplo, «Para un casamiento de noche en enero, busco solo pantalón talle 44, hasta $180.000». Para armar el conjunto completo, pedí saco, camisa, pantalón y zapatos. Si faltan talles, el chat los pregunta por categoría y acepta respuestas breves.

**Mantener una prenda y variar otra.** Con una recomendación visible, usá **Mantener esta prenda** o escribí «Me quedo con SAC-1003» usando un SKU que el chat haya mostrado. También podés elegir una combinación completa con «Elijo la opción 2». Después podés pedir «¿Qué camisas tenés blancas?», «Otro pantalón» u «Otros zapatos». El chat conserva las prendas elegidas, varía la categoría pedida y ofrece hasta el máximo configurado si hay stock y presupuesto. Para reemplazar una prenda fijada, pedí otra opción de esa categoría.

**Talles y respuestas cortas.** Si mencionás un casamiento sin horario, el chat pregunta si es de día o de noche antes de recomendar. Los sacos, pantalones y zapatos van por número y las camisas por letra (XS, S, M, L, XL, XXL). Si el asistente pregunta el talle de camisa, alcanza con contestar «m», «talle m» o «mediana». Si un talle no tiene stock, ofrece los talles disponibles; si te pasás del presupuesto, muestra las combinaciones más económicas.

**Las conversaciones se guardan** en `storage/full/conversations.db` con el catálogo de instalación y en `storage/conversations.db` con `--seed` y aparecen en la lista «Conversaciones» del panel izquierdo: un clic retoma cualquiera. Una conversación se guarda con su primer mensaje: desde ahí la dirección de la página lleva el id (`?chat=…`), y si recargás la página o reiniciás `run.py`, la conversación sigue donde estaba. «Nueva conversación» abre otra y deja la anterior en la lista. Abrir la página, cambiar de cliente o tocar «Nueva conversación» sin escribir nada no guarda una conversación vacía. Si la misma conversación está abierta en dos pestañas y escribís en la que quedó atrás, el mensaje no se envía: la página avisa, muestra los turnos que faltaban y deja el mensaje listo para «Reenviar».

Otras formas de acceso:

- **API**: en <http://localhost:8000>, `POST /sessions` crea la conversación y `POST /sessions/{id}/messages` envía cada mensaje. Con `expected_turns` (cuántos turnos tenía a la vista quien escribe), la API responde 409 sin correr el turno si la conversación ya tiene otra cantidad; sin ese campo, el mensaje se agrega al final. `GET /scenarios` devuelve las entradas preparadas. La documentación interactiva (Swagger UI) está en <http://localhost:8000/docs>; Swagger UI carga sus archivos desde un CDN, así que sin conexión a internet se ve en blanco.
- **Terminal, sin servidor**: `python -m src.demo` corre todas las entradas preparadas, `python -m src.demo success problem` corre algunas y `python -m src.demo --chat` abre un chat interactivo.

Para repetir la prueba de selección en Chrome, con la app abierta y Playwright instalado en el entorno de pruebas:

```bash
python tests/e2e/browser_garment_options.py --chrome
```

## Administración (`/admin`)

En <http://localhost:8501/admin> hay un panel con seis pestañas:

| Pestaña | Qué permite |
| --- | --- |
| Catálogo | Ver y editar todos los productos en una tabla, agregar o borrar filas. Al guardar se valida, se respalda el catálogo anterior en `storage/backups/` y se reconstruyen la base de stock y el índice RAG |
| Imágenes | Subir una imagen por producto (PNG, JPG o WebP) o usar una URL pública. El chat muestra la imagen de lo que recomienda |
| Guías de estilo | Editar las guías que usa el RAG como evidencia |
| Importar / exportar | Importar un CSV (agregar o actualizar por ID, o reemplazar todo) y descargar el catálogo actual |
| Configuración | **Cantidad de opciones por recomendación** (de 1 a 6, 3 por defecto); modelo, **temperatura**, tokens y modo del LLM; nombre, descripción y bienvenida del asistente; los prompts; las respuestas fijas; umbrales del RAG; pesos del ranking |
| Reglas | Vocabulario del lector por reglas: colores, talles, meses y eventos |

Cada sección arranca con los valores del código, se puede cambiar y tiene «Restaurar valores por defecto». Los cambios se guardan en `storage/full/admin_settings.json` y se aplican sin reiniciar. Los colores nuevos del catálogo se suman solos al vocabulario: un saco «terracota» cargado desde el admin se entiende en el chat sin tocar las reglas. La clave de Groq no se configura acá: queda en `.env`. El modo «on» del modelo de lenguaje se comprueba al guardar: sin `GROQ_API_KEY` o con un modelo que Groq no sirve, el guardado se rechaza con el motivo y no se escribe nada; si al arrancar el «on» guardado no se puede usar, el asistente arranca offline y las páginas dicen por qué. Con `ADMIN_PASSWORD` en `.env`, el panel pide contraseña (admite tildes y ñ).

## Cargar productos, guías o perfiles nuevos

Para la instalación, usá **Administración → Catálogo** o editá los JSON de `data/full/`. El conjunto en `data/` corresponde al benchmark y el panel no lo modifica: sobre `data/` (con `python run.py --seed` o una API levantada sin `DATA_DIR`) avisa arriba y rechaza todo guardado del catálogo, las imágenes y las guías (la configuración y las reglas sí se guardan). Para validar los datos de instalación y reconstruir:

```bash
DATA_DIR=data/full python -m src.infra.validate  # revisa los datos (errores bloquean el build, avisos no)
python run.py --rebuild           # reconstruye la base de stock y el índice RAG, y levanta todo
```

El formato de cada campo, cómo escribir una guía que el RAG encuentre y cómo sumar un evento nuevo están en [`docs/DATOS_NUEVOS.md`](docs/DATOS_NUEVOS.md).

## Cómo repetir la validación

```bash
python -m unittest discover -s eval/tests -t .     # la evaluación se prueba a sí misma (stdlib)
python -m unittest discover -s tests -t .          # tests del agente, el RAG y la infraestructura
ruff check .                                       # código comentado, imports sin uso y errores probables (pip install -r requirements-dev.txt)
DATA_DIR=data STORAGE_DIR=storage python -m src.infra.build
DATA_DIR=data STORAGE_DIR=storage AGENT_LLM=off python eval/run_benchmark.py --assistant src.agent:OutfitAssistant --repetitions 3 --run-id final-offline
```

El benchmark corre los 5 casos que pide el enunciado: típico, dato faltante, evidencia insuficiente, restricción incumplida y cambio de preferencia. Por cada caso registra en `eval/results/<run_id>/` la entrada, el resultado esperado, la salida observada y la fracción de repeticiones en que aprueba cada check. El exit code es 0 solo si todos los casos aprueban en todas las repeticiones.

Las corridas del informe:

- [`final-offline`](eval/results/final-offline/report.md): 3 repeticiones sin LLM, 5/5 casos con cada check en 3/3. Sin LLM el agente es determinista, así que funciona como regresión.
- [`final-groq`](eval/results/final-groq/report.md): 8 repeticiones con `qwen/qwen3.8-27b`, 5/5 casos con cada check en 8/8. Con 8 de 8 sin fallas, la tasa de falla por caso que no se puede descartar con 95% de confianza es del 31%. En 5 de los 72 turnos falló la llamada al LLM y leyeron las reglas.

En los dos casos con una opción viable, el orden semántico ubica primero un saco sin stock en talle 50 en todas las repeticiones, y el híbrido ubica primero uno viable (`docs/INFORME.md`, sección 6).

**Ajustes del panel de administración.** Lo que se guarda desde el panel vive en `admin_settings.json`, dentro del storage, y git lo ignora: una corrida que lo usa no se puede repetir desde el commit. Por eso, si el asistente corre con secciones del panel cuyos valores difieren de los del código, el benchmark no corre, las nombra y termina con exit code 2. Una sección guardada sin cambios no cuenta. Para correr igual, pasá `--allow-admin-overrides`: el reporte marca la corrida. Por la misma razón, el commit que anota el reporte lleva `-dirty` si había cambios sin commitear en `src/`, `eval/`, `data/` o `run.py`.

Para repetir la evaluación con Groq, configurá `GROQ_API_KEY` en `.env` y ejecutá el comando de abajo. Usa unos 140.000 tokens, que entran una vez por día en el plan gratuito (200.000 por día). Con 8.000 tokens por minuto, casi todos los turnos esperan reintentos por 429 (65 de 72 en `final-groq`), así que tarda unos 17 minutos: 72 turnos de 14 s en promedio.

```bash
DATA_DIR=data STORAGE_DIR=storage AGENT_LLM=on python eval/run_benchmark.py --assistant src.agent:OutfitAssistant --repetitions 8 --run-id final-groq
```

Para evaluar el asistente de referencia sin agente, ejecutá `python eval/run_benchmark.py`.

**Juez LLM** (necesita `JUDGE_API_KEY`; el modelo juez tiene que ser de otra familia que el del agente). `--run-id` juzga todas las repeticiones de la corrida (`--repetition N` deja una sola) y también calcula las métricas de RAGAS y DeepEval. Las suma a `judge.md`, con el acuerdo entre backends y el costo de cada uno. Las 8 repeticiones de `final-groq` costaron USD 0,22 con `gpt-6-luna`. Una métrica que falla queda `n/a` con su motivo, la corrida sigue y `run_judge` sale con 1 (ADR-0011):

```bash
python -m eval.judge.run_judge --check                 # muestra AGENT_MODEL y JUDGE_MODEL, verifica sus familias y dice si hay JUDGE_API_KEY
python -m eval.judge.run_judge --calibrate             # acuerdo con eval/judge/calibration.json
python -m eval.judge.run_judge --run-id final-groq     # juzga la corrida -> eval/results/final-groq/judge.md
```

Después, registrar al menos una evaluación revisada a mano en `eval/judge/manual_review.md`.

## Estructura

```text
run.py                   arranque único: storage + API (agente + RAG) + página
src/agent/               el chatbot: grafo LangGraph de 6 etapas, lectura del pedido, ranking, respuestas
src/api/                 API FastAPI, conversaciones persistentes (SQLite) y entradas preparadas
src/ui/                  Streamlit: main.py (navegación), app.py (chat), pages/admin.py (/admin)
src/demo.py              entradas preparadas en la terminal
src/rag/                 retriever (incluye guías por faceta), evidencia, prompt, generador Groq
src/infra/               base de stock SQLite (check_stock), índice Chroma, validador de datos y build
data/                    seed sintético: catálogo, guías, perfiles, popularidad
eval/                    contrato, harness, benchmark, métricas, juez LLM, RAGAS y DeepEval (run_judge.py)
tests/                   tests de src/ (agent/, rag/, infra/)
docs/INFORME.md          informe breve: problema, decisiones, diagrama, resultados, hallazgos, limitaciones
docs/AGENT.md            cómo funciona el agente y cómo cambiarlo
docs/DATOS_NUEVOS.md     cómo cargar productos, guías, perfiles y eventos
docs/COMPARACION.md      Claude vs. Codex y qué tomó la versión unificada
docs/RAG.md, INFRA.md    el RAG y el almacenamiento
docs/CONTRACT.md         contrato agente ↔ evaluación
docs/TRAZABILIDAD.md     requisito del enunciado → verificación → evidencia → estado
docs/MCP_Y_SKILLS.md     MCP y skills de Claude Code para este stack, y cómo instalarlos
docs/adr/                decisiones de arquitectura
CLAUDE.md                reglas que carga cada sesión de Claude Code (importa AGENTS.md)
docs/workflow.md         reglas del flujo con Claude Code
docs/claude-code.md      guía del flujo con Claude Code: diagrama, comandos, setup
docs/agents/             cómo los skills usan GitHub Issues, labels y docs de dominio
.claude/                 settings (plugins, permisos) y skills de principios de ingeniería
scripts/                 bootstrap de las labels de GitHub
```

Para contribuir: `AGENTS.md` (reglas) y `CONTRIBUTING.md` (flujo).
Si trabajás con Claude Code: `docs/claude-code.md` (skills, plugins, comandos).

## Estado

- [x] Contrato, seed, 5 casos de benchmark, métricas y mocks (evaluación)
- [x] Base de stock SQLite e índice Chroma (ADR-0007)
- [x] RAG: retriever con guías por faceta, evidencia y generador Groq (ADR-0008)
- [x] **Agente LangGraph** que cumple el contrato: 5/5 casos en el benchmark (ADR-0009)
- [x] **API + página Streamlit + arranque único** (`python run.py`), con conversaciones persistentes
- [x] Color descartado, «otra opción», camisa opcional y relajación de pares de restricciones (de la versión Codex)
- [x] Validador de datos antes del build
- [x] Juez LLM con un cliente compatible con OpenAI (`gpt-6-luna` por defecto), con `JUDGE_MODEL` separado de `AGENT_MODEL` (`eval/judge/run_judge.py`)
- [x] RAGAS y DeepEval junto al juez, con acuerdo entre backends y costo por backend (ADR-0011)
- [x] Versiones fijadas (`requirements.txt`, Python 3.11) y README reproducible
- [x] Corridas finales (#48): `final-offline` (3 repeticiones) y `final-groq` (8 repeticiones); el juez, RAGAS y DeepEval sobre las 8, y la revisión del juez hecha por dos modelos de Anthropic, Claude Fable 5.2 y Claude Opus 5.5 (`eval/judge/manual_review.md`)
- [x] Etiquetas de calibración del juez revisadas por esos dos modelos (`eval/judge/calibration.json`)
- [ ] Revisión manual del juez por una persona: al menos una evaluación, que es lo que pide el enunciado, y las etiquetas de calibración
- [x] Informe con diagrama, resultados, hallazgos y limitaciones (`docs/INFORME.md`)
- [ ] Revisión humana de las relevancias de estilo de `cases.json`
- [ ] Acuerdo del equipo sobre los ADR propuestos
