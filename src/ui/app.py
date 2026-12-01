"""Streamlit page for the course staff: chat with the assistant and inspect every decision.

    streamlit run src/ui/app.py          (or ``python run.py``, which also starts the API)

The page is a client of the API (``API_URL``, default http://localhost:8000): it
never imports the agent, so what the page shows is exactly what the API returns.
Labels are Spanish (the reader is the user); identifiers stay English.

Opening a saved conversation and running a prepared one happen before the widgets
exist, so they can set the profile selector.
"""
from __future__ import annotations

import os
import time

import pandas as pd
import requests
import streamlit as st

API_URL = os.environ.get("API_URL", "http://localhost:8000").rstrip("/")
API_MESSAGE_MAX_CHARS = 2000
DECISION_LABEL = {
    "recommend": ("Recomendación", "green"),
    "ask_change": ("Pide un cambio", "orange"),
    "clarify": ("Pide un dato", "blue"),
    "no_evidence": ("Sin evidencia", "red"),
}
SLOT_LABEL = {
    "event": "Evento", "season": "Temporada", "sizes": "Talles", "budget": "Presupuesto",
    "color": "Color", "own_garments": "Prendas propias",
}
NEW_USER = "Cliente nuevo (sin compras)"
PROFILE_HELP = (
    "Simula qué cliente de la tienda está conversando, como si hubiera iniciado sesión. "
    "Un cliente con historial (U-2041, U-3187) tiene colores habituales y un rango de precios de compras "
    "anteriores, y eso pesa en el orden de las recomendaciones. Un cliente nuevo no tiene historial: se usa "
    "lo más vendido de la tienda. Cada conversación queda asociada a un cliente; cambiarlo abre una "
    "conversación nueva."
)


def table(labels: list, rows: list) -> list:
    """Rows for st.dataframe from column labels (Spanish, for the reader) and value tuples."""
    return [dict(zip(labels, values)) for values in rows]


def priced(labels: list, rows: list):
    """Rows for st.dataframe whose «Precio» column stays numeric and reads as money.

    Sorting by a header compares the numbers, so «$95.000» goes before «$280.000»; a missing price
    is an empty cell.
    """
    return pd.DataFrame(table(labels, rows)).style.format(money, subset=["Precio"], na_rep="")


def image_url(path) -> str:
    """Uploaded images are served by the API (/images/...); public URLs are used as they are."""
    return f"{API_URL}{path}" if str(path).startswith("/images/") else str(path)


def money(amount) -> str:
    return "$" + f"{int(amount):,}".replace(",", ".") if amount is not None else ""


def api(method: str, path: str, **kwargs):
    response = requests.request(method, f"{API_URL}{path}", timeout=180, **kwargs)
    response.raise_for_status()
    return response.json() if response.content else None


def timed_out(error: requests.RequestException) -> bool:
    """The API took the request but did not answer in time, so the turn may still be running.

    A ``ConnectTimeout`` is also a ``ConnectionError``: that request never reached the API.
    """
    return isinstance(error, requests.Timeout) and not isinstance(error, requests.ConnectionError)


def failure_notice(error: requests.RequestException) -> str:
    """What failed in a request to the API, for the reader.

    The detail of an HTTP error is the API's JSON ``detail``; FastAPI's own 500 is plain text.
    """
    if isinstance(error, requests.ConnectionError):
        return f"No responde la API en {API_URL}."
    if timed_out(error):
        return "La API no respondió en 3 minutos."
    if isinstance(error, requests.HTTPError) and error.response is not None:
        reply = error.response
        try:
            detail = str(reply.json()["detail"])
        except (ValueError, KeyError, TypeError):
            detail = reply.text.strip() or reply.reason
        return f"La API respondió {reply.status_code}: {detail}"
    return f"Falló el pedido a la API ({type(error).__name__})."


@st.cache_data(ttl=10, show_spinner=False)
def server_info() -> dict:
    return api("GET", "/health")


@st.cache_data(show_spinner=False)
def scenarios() -> list:
    return api("GET", "/scenarios")


@st.cache_data(show_spinner=False)
def users() -> list:
    return api("GET", "/users")


def wait_for_api(seconds: int = 120) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            server_info()
            return True
        except requests.RequestException:
            time.sleep(2)
    return False


def start_session(user_id) -> None:
    """Start a conversation for ``user_id`` in this tab only.

    The API stores it with its first message (``stored_session_id``), so a page opened, a
    profile tried or a «Nueva conversación» left without writing leaves no empty session
    behind. ``session_id`` is ``None`` until then, and the address has no ``?chat=``.
    """
    st.session_state.session_id = None
    st.session_state.user_id = user_id
    st.session_state.history = []
    st.query_params.pop("chat", None)


def stored_session_id() -> str:
    """The conversation's id in the API, created with its first message.

    The id goes to the address (``?chat=``), so a reload restores the conversation from then on.
    """
    if st.session_state.session_id is None:
        session = api("POST", "/sessions", json={"user_id": st.session_state.user_id})
        st.session_state.session_id = session["session_id"]
        st.query_params["chat"] = session["session_id"]
    return st.session_state.session_id


def restore_session(session_id: str) -> bool:
    """Bring back a saved conversation (after a reload or a restart of run.py)."""
    try:
        saved = api("GET", f"/sessions/{session_id}")
    except requests.RequestException:
        return False
    st.session_state.session_id = session_id
    st.session_state.user_id = saved["user_id"]
    st.session_state.history = saved["turns"]
    st.session_state.profile = saved["user_id"] or NEW_USER
    st.query_params["chat"] = session_id
    return True


def reload_history(session_id: str) -> bool:
    """Show the turns the API saved for ``session_id``; False if it could not be reached.

    Unlike ``restore_session`` it leaves the profile alone, so it also works once the sidebar's
    selector is drawn: Streamlit refuses to change a widget's key after the widget exists.
    """
    try:
        saved = api("GET", f"/sessions/{session_id}")
    except requests.RequestException:
        return False
    st.session_state.history = saved["turns"]
    return True


def conversations() -> list:
    try:
        return api("GET", "/sessions")
    except requests.RequestException:
        return []


def ago(timestamp: float) -> str:
    minutes = int((time.time() - timestamp) // 60)
    if minutes < 1:
        return "recién"
    if minutes < 60:
        return f"hace {minutes} min"
    if minutes < 60 * 24:
        return f"hace {minutes // 60} h"
    return f"hace {minutes // (60 * 24)} d"


def send(message: str) -> bool:
    """Send ``message`` and show its turn; True when the turn came back.

    On a failure the message and a notice stay in ``failed_send``, tied to this conversation,
    so the page can offer to resend it: ``st.chat_input`` does not give the text back. The
    request says how many turns this tab shows. A 409 means the API refused the message without
    running it, because this tab did not show every turn (another tab, or a turn saved after a
    timeout): the turns are reloaded and the message waits for «Reenviar»; when the reload
    fails, the API's own text is shown. A 404 means the conversation is gone, so a new one
    starts. After a timeout the API may still save the turn, so nothing is resent on its own.
    The first message also stores the conversation; when that fails there is no conversation
    yet, so «Actualizar» has nothing to show. When the message resends one that may have been
    saved and the reload after a 409 shows its turn saved since, it is not offered again; a
    resend that fails without a reload (an error, no connection) keeps that mark. Any other
    message the reload finds is another tab's turn, so this one still waits for «Reenviar».
    """
    try:
        session_id = stored_session_id()
    except requests.RequestException as error:
        remember_failure(message, failure_notice(error), maybe_saved=False)
        return False
    turns_shown = len(st.session_state.history)
    failed = st.session_state.get("failed_send")
    resends_maybe_saved = (failed is not None and failed["maybe_saved"] and failed["session_id"] == session_id
                           and failed["message"] == message)
    try:
        record = api(
            "POST",
            f"/sessions/{session_id}/messages",
            json={"message": message, "expected_turns": turns_shown},
        )
    except requests.RequestException as error:
        status = error.response.status_code if error.response is not None else None
        notice = failure_notice(error)
        reloaded = status == 409 and reload_history(session_id)
        if reloaded and resends_maybe_saved and answered_since(message, failed["turns_before"]):
            st.session_state.pop("failed_send")
            return False
        if reloaded:
            notice = ("La conversación tenía turnos que esta pestaña no mostraba y la recargué. "
                      "Revisala antes de reenviar tu mensaje.")
        elif status == 404:
            start_session(st.session_state.user_id)
            notice = "Esa conversación ya no existe; empecé una nueva."
        elif timed_out(error):
            notice += " El turno puede seguir en curso: tocá «Actualizar» para ver si se guardó antes de reenviarlo."
        still_unknown = resends_maybe_saved and not reloaded and status != 404
        remember_failure(message, notice, maybe_saved=timed_out(error) or still_unknown)
        return False
    st.session_state.pop("failed_send", None)
    st.session_state.history.append(record)
    return True


def remember_failure(message: str, notice: str, maybe_saved: bool) -> None:
    """Keep ``message`` in ``failed_send`` for the conversation shown, to offer it again.

    ``maybe_saved`` says the API may have saved the message's turn after all (a timeout, or a
    resend of one that failed before anyone could tell). ``turns_before`` is how many turns were
    shown then, so «Actualizar» and the next resend look for the message's turn only among the
    ones the API saved afterwards: the same text may be an earlier turn.
    """
    st.session_state.failed_send = {"session_id": st.session_state.session_id, "message": message,
                                    "notice": notice, "maybe_saved": maybe_saved,
                                    "turns_before": len(st.session_state.history)}


def answered_since(message: str, turns_before: int) -> bool:
    """Whether a turn shown after the first ``turns_before`` answered ``message``."""
    return any(saved["turn"]["user_input"] == message for saved in st.session_state.history[turns_before:])


def keep_typed() -> None:
    """Copy the submitted message out of ``st.chat_input`` before the run starts.

    The widget gives the text back only in the run it was submitted, and that run stops before
    reaching the widget when the API does not answer.
    """
    st.session_state.typed = st.session_state.prompt


def keep_profile(default: str) -> None:
    """Hand the profile selector its value on every run, ``default`` the first time.

    A run that stops before the sidebar (the API not answering) leaves the selector undrawn and
    the browser forgets its choice, while the conversation keeps its client; assigning the key
    before the selector is drawn makes the browser show that client again after «Reintentar».
    """
    st.session_state.profile = st.session_state.get("profile", default)


def stop_without_api() -> None:
    """Say the API does not answer, keep the message typed in this run and stop the page.

    The message waits in ``failed_send`` and stays on screen; «Reintentar» reruns the page,
    which offers «Reenviar» once the API answers.
    """
    st.error(f"No responde la API en {API_URL}. Iniciala con `python run.py`.")
    typed = st.session_state.pop("typed", None)
    if typed and "session_id" in st.session_state:
        remember_failure(typed, f"No responde la API en {API_URL}.", maybe_saved=False)
    failed = st.session_state.get("failed_send")
    if failed and failed["session_id"] == st.session_state.get("session_id"):
        st.caption("Tu mensaje no se envió; vas a poder reenviarlo cuando la API responda:")
        st.code(failed["message"], language=None, wrap_lines=True)
    st.button("Reintentar", key="retry")
    st.stop()


def render_failed_send() -> None:
    """The message of this conversation whose turn did not come back, its notice and «Reenviar».

    When the API may have saved the message's turn after all (``maybe_saved``), «Actualizar»
    shows what it saved. Once the turns shown include the message's turn among those saved
    since the failure (after «Actualizar», or the conversation reopened from the sidebar),
    there is nothing left to resend.
    """
    failed = st.session_state.get("failed_send")
    if not failed or failed["session_id"] != st.session_state.session_id:
        return
    if failed["maybe_saved"] and answered_since(failed["message"], failed["turns_before"]):
        st.session_state.pop("failed_send")
        return
    st.error(failed["notice"], title="El mensaje no tuvo respuesta")
    st.code(failed["message"], language=None, wrap_lines=True)
    with st.container(horizontal=True):
        if st.button("Reenviar", key="resend", type="primary"):
            with st.spinner("Pensando…"):
                send(failed["message"])
            st.rerun()
        if failed["maybe_saved"] and st.button("Actualizar", key="refresh"):
            reload_history(failed["session_id"])
            st.rerun()


def render_context(context: dict) -> None:
    rows = []
    for slot, label in SLOT_LABEL.items():
        value = context.get(slot)
        if slot == "budget":
            value = money(value) if value else None
        elif slot == "sizes":
            value = ", ".join(f"{g}: {s}" for g, s in (value or {}).items()) or None
        elif slot == "own_garments":
            value = ", ".join(value or []) or None
        rows.append((label, value if value not in (None, "") else "sin dato"))
    st.table(table(["Dato", "Valor"], rows))


def render_option(title: str, total: int, items: list[dict], tile_width: int):
    """One outfit option as a bordered card: its title and total, then one tile per garment.

    Each item has ``id``, ``size`` and ``price``, and may have a ``name`` and an ``image``. The
    tiles keep ``tile_width`` and sit side by side from the left, wrapping on a narrow screen; a
    garment without an image keeps its tile, with «Sin imagen» in place of the picture. The card
    is returned so the caller can add rows to it.
    """
    card = st.container(border=True)
    with card:
        with st.container(horizontal=True, horizontal_alignment="distribute"):
            st.markdown(f"**{title}**", width="content")
            st.markdown(f"**{money(total)}**", width="content")
        with st.container(horizontal=True, gap="small"):
            for item in items:
                with st.container(width=tile_width):
                    if item.get("image"):
                        st.image(image_url(item["image"]), width="stretch", alt=item.get("name") or item["id"])
                    else:
                        with st.container(border=True, height=tile_width * 4 // 3,
                                          horizontal_alignment="center", vertical_alignment="center"):
                            st.caption("Sin imagen", width="content")
                    st.markdown(item.get("name") or item["id"])
                    st.caption(f"{item['id']} · talle {item['size']}  \n{money(item['price'])}")
    return card


def render_turn(record: dict) -> None:
    turn, details = record["turn"], record["details"]
    label, color = DECISION_LABEL.get(turn["decision"], (turn["decision"], "gray"))
    st.markdown(f":{color}-badge[{label}] :gray[turno {turn['turn_id']} · {turn['total_duration_ms']:.0f} ms]")
    st.markdown(turn["response"])

    rec = turn.get("recommendation")
    if rec and rec["products"]:
        names = details.get("products", {})
        recommended = [{**p, "name": names.get(p["id"], {}).get("name"), "image": names.get(p["id"], {}).get("image")}
                       for p in rec["products"]]
        with render_option("Opción 1 · recomendada", rec["total"], recommended, tile_width=180):
            st.caption(f"Prendas propias: {', '.join(rec['own_garments']) or 'ninguna'}")
            st.dataframe(
                priced(["ID", "Producto", "Talle", "Stock", "Precio"], [
                    (p["id"], p["name"] or "", str(p["size"]), p["stock"], p["price"]) for p in recommended
                ]),
                hide_index=True, width="stretch",
            )
        others = details.get("options", [])[1:]
        if others:
            st.markdown("**Otras opciones**")
            for number, combo in enumerate(others, start=2):
                render_option(f"Opción {number}", sum(p["price"] for p in combo), combo, tile_width=120)
    elif rec and rec.get("blocked_by"):
        st.warning(f"Restricción que bloquea: **{rec['blocked_by']}**")

    with st.expander("¿Cómo llegó a esta respuesta?"):
        tabs = st.tabs(["Contexto", "Fuentes (RAG)", "Stock", "Ranking", "Etapas"])
        with tabs[0]:
            render_context(turn.get("context") or {})
            if turn.get("missing"):
                st.write("Pide:", ", ".join(turn["missing"]))
            if details.get("excluded_colors"):
                st.write("Colores descartados:", ", ".join(details["excluded_colors"]))
            if details.get("optional_shirt"):
                st.write("La camisa es opcional (se deja afuera si no entra en el presupuesto).")
            if details.get("understood_from"):
                st.caption("Quién leyó cada dato en este turno: " + ", ".join(
                    f"{slot} ← {who}" for slot, who in details["understood_from"].items()))
            if details.get("llm_error"):
                st.caption(f"El LLM falló y respondieron las reglas: {details['llm_error']}")
        with tabs[1]:
            if turn.get("retrieval_query"):
                st.write("Consulta:", f"`{turn['retrieval_query']}`")
            if details.get("event_score") is not None:
                threshold = details.get("evidence_threshold")
                threshold_note = "" if threshold is None else f" (umbral {threshold:.2f})".replace(".", ",")
                st.write(f"Similitud del evento con su guía más cercana: **{details['event_score']:.2f}**{threshold_note}")
            if details.get("facet_guides"):
                st.write("Guía por faceta:", details["facet_guides"])
            cited = set(turn.get("citations", []))
            st.dataframe(
                table(["Citada", "ID", "Tipo", "Score", "Texto"], [
                    ("Sí" if c["id"] in cited else "", c["id"], c["kind"], round(c["score"] or 0, 3), c["text"])
                    for c in turn.get("retrieved_contexts", [])
                ]),
                hide_index=True, width="stretch",
            )
        with tabs[2]:
            calls = turn.get("tool_calls", [])
            if calls:
                st.dataframe(
                    priced(["Herramienta", "SKU", "Talle", "Stock", "Precio"], [
                        (c["name"], c["arguments"].get("sku"), str(c["arguments"].get("size")),
                         c["result"].get("stock"), c["result"].get("price"))
                        for c in calls
                    ]),
                    hide_index=True, width="stretch",
                )
            else:
                st.write("En este turno no se consultó el stock.")
        with tabs[3]:
            rankings = turn.get("rankings")
            if rankings:
                st.write("Tres órdenes del mismo conjunto de candidatos:")
                st.dataframe(
                    table(["#", "Semántico", "Contexto", "Híbrido"], [
                        (i + 1, s, c, h)
                        for i, (s, c, h) in enumerate(zip(rankings["semantic"], rankings["context"], rankings["hybrid"]))
                    ]),
                    hide_index=True, width="stretch",
                )
                st.dataframe(
                    table(["ID", "Viable", "Incumple", "Semántico", "Contexto", "Perfil", "Híbrido"], [
                        (c["id"], "Sí" if c["viable"] else "No", ", ".join(c["violations"]), c["semantic_score"],
                         c["context_score"], c["profile_score"], c["hybrid_score"])
                        for c in turn.get("candidates", [])
                    ]),
                    hide_index=True, width="stretch",
                )
            else:
                st.write("En este turno no se rankeó.")
        with tabs[4]:
            st.dataframe(
                table(["Etapa", "Inicio (ms)", "Duración (ms)"], [
                    (s["name"], round(s["start_ms"], 1), round(s["duration_ms"], 1)) for s in turn.get("stages", [])
                ]),
                hide_index=True, width="stretch",
            )
            if turn.get("usage"):
                st.caption("Uso del LLM: " + ", ".join(f"{k}={v}" for k, v in turn["usage"].items()))


st.set_page_config(page_title="Asistente de vestuario", layout="wide",
                   menu_items={"Get Help": None, "Report a bug": None, "About": None})
if not wait_for_api(5):
    with st.spinner(f"Esperando la API en {API_URL} (la primera carga del modelo de embeddings tarda)…"):
        api_answers = wait_for_api(120)
    if not api_answers:
        stop_without_api()

texts = server_info().get("assistant", {})
st.title(texts.get("name", "Asistente de vestuario"))
st.caption(texts.get("description", ""))

info = server_info()
if info.get("rebuilding"):
    st.info("El catálogo se está actualizando: la próxima respuesta puede tardar hasta que termine.")
profiles = {u["id"]: u for u in users()}

options = [NEW_USER] + list(profiles)
if "session_id" not in st.session_state and st.query_params.get("chat"):
    if not restore_session(st.query_params["chat"]):
        st.query_params.pop("chat", None)
        st.warning("No encontré esa conversación guardada; empezá una nueva.")
keep_profile("U-2041" if "U-2041" in profiles else NEW_USER)

to_open = st.session_state.pop("open_session", None)
if to_open is not None and not restore_session(to_open):
    st.warning("No pude abrir esa conversación.")

pending = st.session_state.pop("pending_scenario", None)
if pending is not None:
    st.session_state.profile = pending["user_id"] or NEW_USER
    start_session(pending["user_id"])
    with st.spinner("Corriendo la conversación…"):
        total = len(pending["messages"])
        for number, message in enumerate(pending["messages"], start=1):
            if not send(message):
                st.session_state.failed_send["notice"] = (
                    f"Entrada preparada «{pending['title']}»: se cortó en el mensaje {number} de {total}. "
                    + st.session_state.failed_send["notice"])
                break

def profile_label(option: str) -> str:
    if option == NEW_USER:
        return option
    profile = profiles[option]
    return f"{option} · {profile['purchases']} compras"


with st.sidebar:
    if st.button("Nueva conversación", width="stretch", type="primary"):
        start_session(None if st.session_state.profile == NEW_USER else st.session_state.profile)
        st.rerun()

    choice = st.selectbox("Cliente que conversa", options, key="profile", format_func=profile_label,
                          help=PROFILE_HELP)
    user_id = None if choice == NEW_USER else choice
    if user_id:
        profile = profiles[user_id]
        st.caption(f"Historial: suele comprar {', '.join(profile['colors'])}, entre {money(profile['price_range'][0])} "
                   f"y {money(profile['price_range'][1])}. Pesa en el orden de las recomendaciones.")
    else:
        st.caption("Sin historial: las recomendaciones se ordenan por lo más vendido.")
    if "session_id" not in st.session_state or st.session_state.get("user_id") != user_id:
        start_session(user_id)

    st.subheader(":gray[Conversaciones]")
    saved = conversations()
    if not saved:
        st.caption("Todavía no hay conversaciones guardadas.")
    with st.container(key="conversation-list", gap="small"):
        for item in saved[:30]:
            title = item["title"] if len(item["title"]) <= 48 else item["title"][:47] + "…"
            who = item["user_id"] or "nuevo"
            current = item["session_id"] == st.session_state.get("session_id")
            if st.button(f"{title}\n\n:gray[{who} · {item['turns']} mensajes · {ago(item['updated_at'])}]",
                         key=f"open-{item['session_id']}", width="stretch",
                         type="secondary", disabled=current, help="Conversación abierta" if current else "Retomar"):
                st.session_state.open_session = item["session_id"]
                st.rerun()
    st.caption("Se guardan solas: también podés recargar la página o reiniciar `run.py` sin perderlas.")

    st.subheader(":gray[Entradas preparadas]")
    st.caption("Corre la conversación completa, mensaje por mensaje, con su perfil.")
    with st.container(key="scenario-list", gap="small"):
        for scenario in scenarios():
            if st.button(scenario["title"], key=f"scenario-{scenario['id']}", width="stretch"):
                st.session_state.pending_scenario = scenario
                st.rerun()

    llm = info.get("llm")
    if llm == "groq":
        st.success(f"LLM: Groq · `{info.get('agent_model')}`")
    elif info.get("llm_unavailable"):
        st.warning(info["llm_unavailable"], title="LLM: modo offline, no se pudo usar Groq")
    else:
        st.info("LLM: modo offline (reglas + plantillas). Configurá GROQ_API_KEY para usar el modelo.")
    st.caption(f"Embeddings: `{info.get('embedding_model')}` · API: {API_URL}")

if st.session_state.get("user_id") is not None:
    st.caption(f"Cliente: **{st.session_state.user_id}**")
else:
    st.caption("Cliente: **nuevo, sin historial**")

with st.container(key="chat-history"):
    for index, record in enumerate(st.session_state.history):
        with st.chat_message("user"):
            st.markdown(record["turn"]["user_input"])
        with st.container(key=f"assistant-turn-{index}"):
            render_turn(record)
            if index == len(st.session_state.history) - 1:
                details = record.get("details", {})
                product_options = {item["id"]: item for combo in details.get("options", []) for item in combo}
                locked = set(details.get("locked_products", {}).values())
                remaining = [item for sku, item in product_options.items() if sku not in locked]
                if remaining:
                    choice = st.selectbox("Prenda para mantener en el conjunto", remaining,
                                          format_func=lambda item: f"{item['id']} · {item['name']}",
                                          key=f"keep-product-{index}")
                    if st.button("Mantener esta prenda", key=f"keep-{index}"):
                        send(f"Me quedo con {choice['id']}")
                        st.rerun()

render_failed_send()

if not st.session_state.history:
    st.info(texts.get("welcome") or "Escribí tu pedido o probá una entrada preparada del panel izquierdo.")

st.chat_input("Ej.: Tengo un casamiento a la noche en enero, talle 50, hasta $280.000…",
              key="prompt", on_submit=keep_typed, max_chars=API_MESSAGE_MAX_CHARS)
typed = st.session_state.pop("typed", None)
if typed:
    with st.spinner("Pensando…"):
        send(typed)
    st.rerun()
