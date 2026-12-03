# MCP y skills de Claude Code

Herramientas de Claude Code que el repo declara para su stack: servidores MCP de documentación, skills oficiales, un navegador para probar la página y un servidor de lenguaje para Python. La configuración está en `.claude/settings.json`, `pyrightconfig.json`, `requirements-dev.txt` y `tools/claude-marketplace/`. Es tooling de desarrollo: no cambia `requirements.txt` ni el comportamiento del asistente.

## El stack

| Capa | Tecnología (versión fijada) | Dónde |
| --- | --- | --- |
| Runtime | Python 3.11 (`.python-version`), venv + pip, `requirements.txt` | raíz |
| Agente | langchain 1.5.2, langchain-core 1.8.4, LangGraph 1.2.24, pydantic 2.14.4 | `src/agent/` |
| LLM | Groq: groq 1.7.0, langchain-groq 1.2.1 · agente `qwen/qwen3.8-27b`; juez `gpt-6-luna` vía cliente compatible con OpenAI (openai 3.61.0, ADR-0011) | `src/rag/generator.py`, `eval/judge/` |
| RAG | chromadb 1.5.9, sentence-transformers 5.7.0 (`paraphrase-multilingual-MiniLM-L12-v2`) | `src/infra/corpus_index.py`, `src/rag/` |
| Datos | SQLite (stdlib): base de stock y conversaciones | `src/infra/stock_db.py`, `src/api/sessions.py` |
| Servicio | FastAPI 0.165.0 + uvicorn 0.54.0 (:8000), Streamlit 1.67.0 (:8501), requests, python-dotenv | `src/api/`, `src/ui/`, `run.py` |
| Evaluación | unittest y métricas propias (stdlib); ragas 0.4.4 y deepeval 4.3.4 (ADR-0011) | `eval/` |
| e2e | Playwright (se instala aparte) | `tests/e2e/` |
| Notebook | Jupyter / Google Colab | `notebooks/` |

## Qué se agregó

| Plugin | Qué trae | Para qué sirve acá |
| --- | --- | --- |
| `langchain-skills@langchain-skills` (0.4.4, oficial de LangChain) | MCP `langchain-docs` (docs.langchain.com/mcp) y `langchain-reference` (API reference); 6 skills | Docs actuales de LangGraph y LangChain para `src/agent/`. La skill útil es `langchain-build-agent`; las otras apuntan a LangSmith, Deep Agents o Harbor |
| `context7@claude-plugins-official` | MCP remoto de documentación versionada | FastAPI, Streamlit, Chroma, Groq, sentence-transformers y Pydantic, que no tienen MCP de docs oficial |
| `playwright@claude-plugins-official` | MCP de Microsoft para manejar un navegador | Probar la página en :8501 y la API en :8000, como `tests/e2e/` |
| `pyright-venv@duia-local` (propio, en `tools/claude-marketplace/`) | Servidor de lenguaje Pyright, ejecutado desde `.venv/bin/pyright-langserver` | Ir a la definición, ver referencias y detectar imports rotos en Python. Reemplaza al oficial `pyright-lsp`, que busca `pyright` en el PATH y obliga a instalarlo global: Claude Code en VS Code no tiene `.venv/bin` en su PATH |
| `deepeval@claude-plugins-official` (1.0.0, oficial de Confident AI) | Skills `deepeval`, `deepeval-tracing` y `deepeval-otel` | las métricas de DeepEval de `eval/` |

Además, Streamlit 1.67 trae su propia skill, `developing-with-streamlit`, escrita por el equipo de Streamlit. `streamlit skills` la enlaza en `.claude/skills/` y `.agents/skills/`. Los enlaces apuntan a `.venv`, así que git los ignora y cada clon los crea.

## Preparar un clon

En Windows, cloná con los symlinks activados: activá el Modo de desarrollador y cloná con `git clone -c core.symlinks=true …`. Si no, `CLAUDE.md` queda como un archivo de texto que solo dice `AGENTS.md`, y Claude Code no carga las reglas del proyecto.

Desde la raíz del repo, con el venv ya creado (`requirements.txt` explica cómo):

```bash
# 1. Plugins (una vez por clon). .claude/settings.json los declara, pero declararlos no los descarga.
#    Los marketplaces se registran a nivel usuario, así .claude/settings.json no cambia.
#    Los dos primeros son los del flujo de trabajo (AGENTS.md, sección Workflow).
claude plugin install superpowers@claude-plugins-official --scope project
claude plugin install mattpocock-skills@claude-plugins-official --scope project
claude plugin marketplace add langchain-ai/langchain-skills
claude plugin marketplace add ./tools/claude-marketplace
claude plugin install langchain-skills@langchain-skills --scope project
claude plugin install context7@claude-plugins-official --scope project
claude plugin install playwright@claude-plugins-official --scope project
claude plugin install pyright-venv@duia-local --scope project
claude plugin install deepeval@claude-plugins-official --scope project

# 2. Pyright dentro del venv (trae su propio Node), sin instalar nada global
.venv/bin/pip install -r requirements-dev.txt

# 3. La skill de Streamlit
.venv/bin/streamlit skills --yes
```

Después abrí Claude Code en la raíz y confiá en la carpeta. Para comprobarlo:

```bash
claude plugin list   # los 7 plugins de arriba, habilitados
claude mcp list      # langchain-docs, langchain-reference y playwright conectados; context7, después de autenticarte
.venv/bin/pyright    # sin errores; solo avisa por playwright si no lo instalaste
```

`pyrightconfig.json` apunta Pyright a `.venv` y deja `typeCheckingMode` en `off`. Así marca los imports rotos sin llenar la sesión de diagnósticos de tipos. Si el equipo quiere tipado más estricto, se sube a `basic` en un cambio aparte.

## Cuidados

- **Las skills de LangChain no conocen este repo.** El paquete está en desarrollo temprano, y la mayoría de sus skills empujan hacia LangSmith, Deep Agents o Harbor, que este repo no usa. Ante cualquier diferencia mandan ADR-0009 (orquestación con LangGraph) y ADR-0004 (métricas deterministas propias).
- **DeepEval es obligatorio y corre sin login** (ADR-0011); la telemetría se apaga desde el código. Sus skills ofrecen `deepeval login` y reportes en Confident AI: no subas corridas ni traces a Confident AI.
- **Context7 pide autenticarse una vez.** Hasta que lo hagas, `claude mcp list` lo muestra como *Needs authentication*. En una sesión interactiva: `/mcp`, `plugin:context7:context7`, *Authenticate* (OAuth con una cuenta gratuita de Context7). El token queda en tu máquina; nunca va al repo.
- **Abrí Claude Code en la raíz del repo.** `pyright-venv` ejecuta `${CLAUDE_PROJECT_DIR}/.venv/bin/pyright-langserver`: sin el venv en la raíz, o sin `requirements-dev.txt` instalado, el servidor de lenguaje no arranca (`claude --debug` muestra `LSP server pyright failed to start`). El resto de Claude Code funciona igual.
- **Playwright necesita Node** (lo corre con `npx`) y la app levantada con `python run.py`. El MCP solo maneja el navegador: los checks reproducibles siguen en `tests/e2e/`.

## Lo que quedó afuera

| Candidato | Por qué no |
| --- | --- |
| `chroma-mcp` | El índice se arma con embeddings propios (`embedding_function=None`). Una consulta por texto desde el MCP usaría el modelo por defecto de Chroma, que también tiene 384 dimensiones: daría vecinos equivocados sin ningún error. Además abriría `storage/*/chroma` con otra versión de chromadb |
| MCP de SQLite | El servidor de referencia está archivado. Para inspeccionar la base alcanza con `sqlite3` |
| MCP de GitHub | El flujo del equipo ya usa `gh` |
| MCP de Groq | No hay un servidor oficial de documentación. Los de terceros piden la API key. La documentación llega por Context7 y por `https://console.groq.com/llms.txt` |
| Skills de FastAPI y de Ragas | Solo hay versiones comunitarias, sin revisar |
| MLflow, Logfire, LangSmith, Hugging Face MCP | Son herramientas que el proyecto no usa: sumarlas sería sumar stack |
