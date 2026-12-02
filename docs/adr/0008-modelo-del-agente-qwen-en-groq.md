# ADR-0008 · Modelo del agente: Qwen3.8-27B en Groq, configurable

**Estado:** Aceptada

## Contexto

El agente necesita un LLM para entender el pedido y generar la respuesta (`AGENTS.md`). La cátedra usa Groq con `openai/gpt-oss-120b` (Clase 2, filmina 27, y las notebooks de Clase 5). `docs/TRAZABILIDAD.md` dejaba el modelo del agente "sin elegir".

La evaluación usa un juez LLM, y la rúbrica (`eval/judge/rubric.md`) exige que sea **distinto del modelo del agente**: un juez favorece las salidas de su propia familia de modelos (autopreferencia, Clase 5, filmina 32). Las notebooks de Clase 5 usan `openai/gpt-oss-120b` como juez. Si el agente usara ese modelo, el juez tendría que cambiar.

El catálogo de Groq cambia seguido. Según su documentación, leída el 2026-11-22, y `models.list()` con una clave del plan gratuito el mismo día:

| Modelo | Situación |
| --- | --- |
| `openai/gpt-oss-120b`, `openai/gpt-oss-20b` | Producción. Misma familia: no sirven como agente si el juez pertenece a la familia GPT OSS. |
| `qwen/qwen3.8-27b` | **Preview** ("solo para evaluación, puede discontinuarse con poco aviso"). Familia distinta. En `models.list()`. |
| `llama-3.3-70b-versatile`, `llama-3.1-8b-instant` | Baja el 16/08/26. |
| `qwen/qwen3-32b`, Llama 4, Kimi K2 | Dados de baja. |
| `minimaxai/minimax-m2.7`, `meta-models/muse-spark-open` | Preview y por contrato, no en el plan gratuito. |

## Decisión

**El agente usa `qwen/qwen3.8-27b` en Groq, con temperatura 0**, a través de `langchain-groq` (`ChatGroq`), como en las notebooks de Clase 2. Cuando se tomó esta decisión, el juez se configuraba por defecto como `openai/gpt-oss-20b`, de otra familia; ADR-0011 pasa el default a `gpt-6-luna` (con `reasoning_effort` `none`) en un cliente compatible con OpenAI.

**El modelo es una configuración, no una constante:** `AGENT_MODEL` en `.env` (`src/rag/config.py`); `GROQ_MODEL`, el nombre original, se sigue leyendo si `AGENT_MODEL` no está. Cambiarlo es una línea. Para que el cambio no pase inadvertido:

- Antes de la primera llamada se comprueba que el modelo exista en `models.list()` (el chequeo de Clase 5). Si no está, falla con la lista de los disponibles. **No hay modelo de reserva automático.**
- El modelo, la temperatura y la versión del prompt se registran en `CaseTrace.meta`.
- Ante un 429 se reintenta esperando; la cantidad de reintentos queda en `Turn.usage`.

La clave, `GROQ_API_KEY`, vive en `.env` fuera del repo (regla 8 de `AGENTS.md`).

## Consecuencias

- La evaluación no cambia: el juez de Clase 5 ya es de otra familia que el agente.
- **Riesgo: el modelo está en *preview*.** Groq puede discontinuarlo con poco aviso; su antecesor, `qwen3.6-27b`, tiene baja el 14/09/26. Si la cátedra reproduce la entrega y el modelo ya no está, el agente falla de forma explícita y la reproducción requiere cambiar `AGENT_MODEL`.
- **Plan de salida:** pasar a `openai/gpt-oss-120b` (producción, el de la cátedra). En ese caso el juez tendría que ser de otra familia, y las corridas finales (`eval/results/final-offline/` y `eval/results/final-groq/`) deberían repetirse con el nuevo par. Por eso el modelo queda registrado en cada traza.
- ~~Agente y juez usan cuotas distintas del plan gratuito (30 pedidos por minuto, 8.000 tokens por minuto y 200.000 por día, por modelo), así que no se pisan.~~ Reemplazada por ADR-0011: el juez corre por defecto en OpenAI, fuera de la cuota de Groq.
- A temperatura 0, Groq no repite el texto palabra por palabra (observado en `tests/rag/test_live_groq.py`). La evaluación debe repetir las corridas.
- Qwen3.8-27B (27 mil millones de parámetros) es más chico que `gpt-oss-120b`. En la prueba de humo respondió con las fuentes y rechazó un evento no cubierto, pero unas pocas consultas no son una medición de calidad; la calidad del agente la mide la evaluación.

## Alternativas consideradas

- **`openai/gpt-oss-120b` en el agente** (lo que usa la cátedra): estable y de producción, pero obliga a cambiar el juez a otra familia, y el único candidato de otra familia en Groq es el mismo Qwen en *preview*. Cambiaría el riesgo de lugar y obligaría a coordinar con la evaluación.
- **`openai/gpt-oss-20b` como juez**: cumple "modelo distinto" pero no "familia distinta"; la autopreferencia queda a medias.
- **Otro proveedor comercial**: modelos de otras familias y en producción, pero piden cuenta, clave y gasto; la entrega tiene que reproducirse con el plan gratuito de la cátedra.
- **Llama 3.3 70B / 3.1 8B, Qwen3-32B, Llama 4, Kimi**: dados de baja o con baja anunciada.
