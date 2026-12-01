"""Admin page (``/admin``): catalog, images, guides, CSV import/export, settings and rules.

Like the chat page, it is a client of the API (``/admin/...`` endpoints). Every
save is validated by the API before anything is written; a catalog change
rebuilds the stock base and the RAG index, and the chat uses it at once.
Labels are Spanish (the reader is the store's staff); identifiers stay English.
"""
from __future__ import annotations

import base64
import io
import math
import os
from typing import Any

import pandas as pd
import requests
import streamlit as st

API_URL = os.environ.get("API_URL", "http://localhost:8000").rstrip("/")
TYPES = ["jacket", "shirt", "trousers", "shoes"]
SEASONS = ["summer", "winter", "all"]
OCCASION_LABEL = {
    "night_wedding": "casamiento de noche", "day_wedding": "casamiento de día", "cocktail": "cóctel",
    "office": "oficina", "outdoor": "aire libre", "casual": "casual", "formal": "formal",
}
RULE_EDITORS = ("colors", "months", "sizes")
"""The editors of the Reglas tab, all saved by «Guardar reglas»."""
SECTION_TITLE = {
    "llm": "Modelo de lenguaje", "assistant": "Textos del asistente", "prompts": "Prompts",
    "replies": "Respuestas fijas", "retrieval": "Recuperación (RAG)", "ranking": "Ranking", "recommendations": "Recomendaciones",
    "rules": "Reglas",
}

st.set_page_config(page_title="Administración · Asistente de vestuario", layout="wide",
                   menu_items={"Get Help": None, "Report a bug": None, "About": None})


def api(method: str, path: str, **kwargs):
    headers = {"X-Admin-Password": st.session_state.get("admin_password", "")}
    response = requests.request(method, f"{API_URL}{path}", headers=headers, timeout=300, **kwargs)
    if response.status_code == 401:
        raise PermissionError
    if response.status_code == 400:
        detail = response.json().get("detail", {})
        errors = detail.get("errors", [str(detail)]) if isinstance(detail, dict) else [str(detail)]
        raise ValueError(errors)
    response.raise_for_status()
    return response.json() if "json" in response.headers.get("content-type", "") else response.text


def failure_notice(error: requests.RequestException) -> str:
    """What failed in a request to the API, for the reader.

    Copied from the chat page (``src/ui/app.py``), which this page cannot import, with this page's
    300 s timeout. The detail of an HTTP error is the API's JSON ``detail``; FastAPI's own 500 is
    plain text. A ``ConnectTimeout`` is also a ``ConnectionError``: that request never reached the API.
    """
    if isinstance(error, requests.ConnectionError):
        return f"No responde la API en {API_URL}. Iniciala con `python run.py`."
    if isinstance(error, requests.Timeout):
        return "La API no respondió en 5 minutos."
    if isinstance(error, requests.HTTPError) and error.response is not None:
        reply = error.response
        try:
            detail = str(reply.json()["detail"])
        except (ValueError, KeyError, TypeError):
            detail = reply.text.strip() or reply.reason
        return f"La API respondió {reply.status_code}: {detail}"
    return f"Falló el pedido a la API ({type(error).__name__})."


def fetch(path: str) -> Any | None:
    """GET ``path``; a failure shows a notice and gives ``None``, a refused password reruns to the form."""
    try:
        return api("GET", path)
    except PermissionError:
        st.rerun()
    except requests.RequestException as error:
        st.error(failure_notice(error))
    return None


def run(action, success: str, editors: tuple[str, ...] = ()) -> None:
    """Call the API, then show the result (errors from the validator, one per line).

    The message is kept across the rerun that refreshes every tab with the saved data. A success
    clears the rows added with «Agregar fila» to ``editors``, the tables whose data the action
    saved or reloaded; the other tables keep theirs.
    """
    try:
        with st.spinner("Guardando y aplicando…"):
            result = action()
    except ValueError as e:
        st.error("No se guardó nada. Corregí esto:\n\n" + "\n".join(f"- {x}" for x in e.args[0]))
        return
    except PermissionError:
        st.rerun()
    except requests.RequestException as error:
        st.error(failure_notice(error))
        return
    for key in editors:
        st.session_state.get("blank_rows", {}).pop(key, None)
    st.session_state.flash = (success, (result or {}).get("warnings", []))
    st.rerun()


def image_url(path: str) -> str:
    return f"{API_URL}{path}" if str(path).startswith("/images/") else str(path or "")


def stock_text(stock: dict) -> str:
    return ";".join(f"{size}:{units}" for size, units in stock.items())


def pending_edits(key: str) -> bool:
    """True when the editor ``key`` holds edits that were not saved.

    An ``st.data_editor`` is identified by its data, so new data (a catalog change made from another
    tab, or a row added with «Agregar fila») turns it into a new widget and its edits are lost.
    """
    state = st.session_state.get(key) or {}
    return any(state.get(name) for name in ("edited_rows", "added_rows", "deleted_rows"))


def add_blank_row(key: str) -> None:
    """Count one more blank row for the editor ``key``: the «Agregar fila» callback."""
    blank_rows = st.session_state.setdefault("blank_rows", {})
    blank_rows[key] = blank_rows.get(key, 0) + 1


def editable_table(frame: pd.DataFrame, key: str, **editor_kwargs) -> pd.DataFrame:
    """An editor whose columns sort by clicking their header, with «Agregar fila» above it.

    Streamlit sorts an editor only while it cannot add rows (``num_rows="delete"``), so the button
    adds them: each click puts a blank row at the top of the table, in sight, and the rows come back
    in their original order with the new ones last. New data makes a new editor, which drops the
    unsaved edits, so the button waits while the table has any; it is drawn after the editor
    registers, so a save that replaced the editor enables it at once. A successful save clears the
    blank rows of the tables it saved (``run``).
    """
    slot = st.container()
    blank = st.session_state.get("blank_rows", {}).get(key, 0)
    if blank:
        start = int(frame.index.max()) + 1 if len(frame) else 0
        added = pd.DataFrame([dict.fromkeys(frame.columns)] * blank, index=range(start, start + blank))
        frame = pd.concat([added, frame])
    edited = st.data_editor(frame, num_rows="delete", key=key, **editor_kwargs)
    pending = pending_edits(key)
    slot.button("Agregar fila", key=f"add-row-{key}", disabled=pending, on_click=add_blank_row, args=(key,),
                help="Guardá los cambios de la tabla antes de agregar una fila" if pending else None)
    return edited.sort_index()


def filled(rows: list[dict]) -> list[dict]:
    """``rows`` without the ones left entirely blank, such as a row added and never typed in."""
    def blank(value) -> bool:
        if isinstance(value, (list, tuple)):
            return not value
        return value is None or (isinstance(value, float) and math.isnan(value)) or str(value).strip() == ""

    return [row for row in rows if not all(blank(value) for value in row.values())]


def unsaved_edits_warning() -> None:
    """Warn that an action in the Imágenes and Importar tabs reloads the catalog."""
    if pending_edits("products_editor"):
        st.warning("Hay cambios sin guardar en la tabla de productos (pestaña Catálogo). Guardalos primero: "
                   "subir una imagen, usar una URL o importar recarga el catálogo y los descarta.")


def bounded(label: str, value: int | float, low: int | float, high: int | float | None = None) -> int | float:
    """Move ``value`` into ``[low, high]`` (no upper bound when ``high`` is None) and say so.

    A value from ``.env`` or a hand-edited settings file can fall outside a widget's range, and
    ``st.number_input`` stops the script on it. The limits are the ones ``settings.validate``
    enforces, so only a value the API would refuse moves, and the warning names it. Ints stay ints
    and floats stay floats: Streamlit refuses mixed numeric types.
    """
    shown = max(low, value) if high is None else min(max(low, value), high)
    if shown != value:
        st.warning(f"«{label}»: el valor guardado {value} está fuera del rango que acepta la API; "
                   f"se muestra {shown}. Guardá para corregirlo.")
    return shown


st.title("Administración")
st.caption(f"Catálogo, guías de estilo, imágenes y configuración del asistente. API: {API_URL}")

try:
    info = api("GET", "/admin/settings")
except PermissionError:
    if st.session_state.pop("admin_password", None):
        st.error("Contraseña incorrecta.")
    password = st.text_input("Contraseña de administración (ADMIN_PASSWORD en .env)", type="password")
    if st.button("Entrar") and password:
        st.session_state.admin_password = password.strip()
        st.rerun()
    st.stop()
except requests.RequestException as error:
    st.error(failure_notice(error))
    st.stop()

flash = st.session_state.pop("flash", None)
if flash:
    st.success(flash[0])
    for warning in flash[1]:
        st.warning(warning)

running = info["running"]
st.info(f"El asistente corre con **{running['llm']}** · modelo `{running['agent_model']}` · temperatura "
        f"{running['temperature']} · secciones modificadas: {', '.join(info['changed']) or 'ninguna'}")
if running.get("llm_unavailable"):
    st.warning(running["llm_unavailable"], title="El LLM no está activo: el asistente responde con reglas y plantillas")
if info.get("data_is_seed"):
    st.warning("La API corre sobre el seed del benchmark (`data/`): podés mirar y exportar el catálogo, pero se "
               "rechaza todo guardado del catálogo, las imágenes y las guías (la configuración y las reglas sí se "
               "guardan). El seed se cambia a mano, junto con `eval/fixtures/cases.json`. Para editar el catálogo, "
               "iniciá `python run.py` sin `--seed` o apuntá `DATA_DIR` a otro directorio.")

tabs = st.tabs(["Catálogo", "Imágenes", "Guías de estilo", "Importar / exportar", "Configuración", "Reglas"])
data = fetch("/admin/catalog")
if data is None:
    st.stop()
products = data["products"]

with tabs[0]:
    st.subheader("Productos")
    st.caption("Editá las celdas, agregá filas con «Agregar fila» o borralas (seleccioná la fila y Suprimir). Hacé clic "
               "en un encabezado para ordenar. El stock se escribe como talle:unidades separados por punto y coma, por "
               "ejemplo 48:1;50:3. Al guardar se valida todo, se guarda una copia del catálogo anterior en "
               "storage/backups y se reconstruyen la base y el índice.")
    frame = pd.DataFrame([
        {"preview": image_url(p.get("image", "")), "id": p["id"], "type": p["type"], "name": p["name"],
         "color_name": p["color_name"], "color": p["color"], "price": p["price"], "stock": stock_text(p["stock"]),
         "season": p["season"], "image": p.get("image", ""), "occasions": list(p.get("occasions", [])),
         "description": p["description"]}
        for p in products
    ])
    edited = editable_table(
        frame, "products_editor", hide_index=True, width="stretch",
        column_config={
            "preview": st.column_config.ImageColumn("Imagen", width="small"),
            "id": st.column_config.TextColumn("ID", help="SAC-#### para sacos, CAM-#### para camisas", required=True),
            "type": st.column_config.SelectboxColumn("Tipo", options=TYPES, required=True),
            "name": st.column_config.TextColumn("Nombre", required=True),
            "color_name": st.column_config.TextColumn("Color", help="en minúsculas: azul, verde, gris…"),
            "color": st.column_config.TextColumn("Hex", help="#RRGGBB"),
            "price": st.column_config.NumberColumn("Precio", min_value=1, step=100, format="$%d"),
            "stock": st.column_config.TextColumn("Stock por talle", help="48:1;50:3"),
            "season": st.column_config.SelectboxColumn("Temporada", options=SEASONS),
            "image": st.column_config.TextColumn("URL de imagen", help="https://… o una subida desde Imágenes"),
            "occasions": st.column_config.MultiselectColumn(
                "Ocasiones", help="Los eventos para los que sirve la prenda", options=list(OCCASION_LABEL),
                format_func=lambda key: OCCASION_LABEL.get(key, key), width="medium"),
            "description": st.column_config.TextColumn("Ficha (texto para el RAG)", width="large"),
        },
        disabled=["preview"],
    )
    if st.button("Guardar catálogo y reconstruir", type="primary"):
        rows = filled(edited.drop(columns=["preview"]).fillna("").to_dict("records"))
        for row in rows:
            row["price"] = int(row["price"]) if str(row["price"]).strip() not in ("", "nan") else ""
        run(lambda: api("PUT", "/admin/catalog/products", json={"products": rows}),
            f"Catálogo guardado: {len(rows)} productos. La base y el índice RAG se reconstruyeron.",
            editors=("products_editor",))

with tabs[1]:
    unsaved_edits_warning()
    st.subheader("Imágenes de productos")
    st.caption("Subí un archivo (PNG, JPG o WebP, hasta 5 MB) o pegá la URL pública de una imagen. "
               "El chat muestra la imagen de cada producto que recomienda.")
    if products:
        labels = {p["id"]: f"{p['id']} · {p['name']}" for p in products}
        sku = st.selectbox("Producto", list(labels), format_func=labels.get)
        current = next(p for p in products if p["id"] == sku)
        left, right = st.columns([1, 2])
        with left:
            if current.get("image"):
                st.image(image_url(current["image"]), caption=current["image"], width=220)
            else:
                st.caption("Sin imagen todavía.")
        with right:
            upload = st.file_uploader("Subir archivo", type=["png", "jpg", "jpeg", "webp"])
            if upload is not None and st.button("Subir imagen"):
                content_type = upload.type if upload.type != "image/jpg" else "image/jpeg"
                payload = {"content_type": content_type, "data_base64": base64.b64encode(upload.getvalue()).decode()}
                run(lambda: api("POST", f"/admin/catalog/products/{sku}/image", json=payload), "Imagen subida.",
                    editors=("products_editor",))
            url = st.text_input("…o URL pública", value=current.get("image", "") if
                                str(current.get("image", "")).startswith("http") else "")
            if st.button("Usar esta URL") and url:
                updated = [dict(p, image=url) if p["id"] == sku else p for p in products]
                run(lambda: api("PUT", "/admin/catalog/products", json={"products": updated}), "Imagen actualizada.",
                    editors=("products_editor",))
        with_images = [p for p in products if p.get("image")]
        if with_images:
            st.divider()
            columns = st.columns(6)
            for i, p in enumerate(with_images):
                with columns[i % 6]:
                    st.image(image_url(p["image"]), caption=p["id"], width="stretch")

with tabs[2]:
    st.subheader("Guías de estilo")
    st.caption("Reglas cortas de una o dos oraciones. Son la evidencia del RAG: si el evento del usuario no se "
               "parece a ninguna guía, el asistente responde que no tiene evidencia.")
    guides = pd.DataFrame(data["guides"])
    edited_guides = editable_table(
        guides, "guides_editor", hide_index=True, width="stretch",
        column_config={"id": st.column_config.TextColumn("ID", help="GUIA-##", required=True),
                       "text": st.column_config.TextColumn("Texto", width="large", required=True)},
    )
    if st.button("Guardar guías y reconstruir", type="primary"):
        rows = filled(edited_guides.fillna("").to_dict("records"))
        run(lambda: api("PUT", "/admin/catalog/guides", json={"guides": rows}),
            f"Guías guardadas: {len(rows)}. El índice RAG se reconstruyó.", editors=("guides_editor",))

with tabs[3]:
    unsaved_edits_warning()
    st.subheader("Importar catálogo desde CSV")
    st.caption("Columnas: id, type, name, color, color_name, price, stock, season, description, image (opcional) "
               "y occasions (opcional). Stock como 48:1;50:3; ocasiones separadas por punto y coma, por ejemplo "
               "night_wedding;formal. UTF-8, separado por comas.")
    file = st.file_uploader("Archivo CSV", type=["csv"])
    mode = st.radio("Modo", ["upsert", "replace"], horizontal=True,
                    format_func=lambda m: "Agregar o actualizar por ID" if m == "upsert" else "Reemplazar todo el catálogo")
    if file is not None:
        try:
            text = file.getvalue().decode("utf-8-sig")
        except UnicodeDecodeError:
            st.error("El archivo no está en UTF-8. Guardalo como «CSV UTF-8» y volvé a subirlo.")
        else:
            try:
                st.dataframe(pd.read_csv(io.StringIO(text)), hide_index=True, width="stretch")
            except (pd.errors.ParserError, pd.errors.EmptyDataError) as error:
                st.error(f"No se pudo mostrar la vista previa: {error}")
            if st.button("Importar", type="primary"):
                run(lambda: api("POST", "/admin/catalog/import", json={"csv": text, "mode": mode}),
                    "Importación aplicada. La base y el índice RAG se reconstruyeron.", editors=("products_editor",))
    st.divider()
    st.subheader("Exportar")
    csv_text = fetch("/admin/catalog/export")
    if csv_text is not None:
        st.download_button("Descargar catálogo actual (CSV)", csv_text,
                           file_name="catalog.csv", mime="text/csv")

effective, default_values, changed = info["effective"], info["defaults"], set(info["changed"])


def section_header(section: str) -> None:
    mark = " :orange-badge[modificado]" if section in changed else ""
    st.markdown(f"#### {SECTION_TITLE[section]}{mark}")


def reset_button(section: str) -> None:
    if section in changed and st.button("Restaurar valores por defecto", key=f"reset-{section}"):
        run(lambda: api("DELETE", f"/admin/settings/{section}"), "Valores por defecto restaurados.",
            editors=RULE_EDITORS if section == "rules" else ())


def save(section: str, values: dict) -> None:
    run(lambda: api("PUT", f"/admin/settings/{section}", json=values), "Configuración guardada y aplicada.",
        editors=RULE_EDITORS if section == "rules" else ())


with tabs[4]:
    llm = effective["llm"]
    section_header("llm")
    if info.get("env_mode"):
        st.caption(f"AGENT_LLM={info['env_mode']} está definido en el entorno y manda sobre el modo elegido acá.")
    with st.form("llm"):
        modes = ["auto", "on", "off"]
        mode_value = st.selectbox("Modo", modes, index=modes.index(llm["mode"]), format_func={
            "auto": "auto: usa el LLM si hay GROQ_API_KEY", "on": "on: exige el LLM", "off": "off: reglas y plantillas"}.get)
        model = st.text_input("Modelo del agente (Groq)", llm["model"])
        temperature = st.slider("Temperatura", 0.0, 2.0, bounded("Temperatura", float(llm["temperature"]), 0.0, 2.0), 0.05,
                                help="0 = la respuesta más estable; más alto = más variada")
        max_tokens = st.number_input("Máximo de tokens de salida", 64, None,
                                     bounded("Máximo de tokens de salida", int(llm["max_tokens"]), 64), 64)
        if st.form_submit_button("Guardar"):
            save("llm", {"mode": mode_value, "model": model.strip(), "temperature": temperature,
                         "max_tokens": int(max_tokens)})
    reset_button("llm")

    section_header("assistant")
    a = effective["assistant"]
    with st.form("assistant"):
        name = st.text_input("Nombre", a["name"])
        description = st.text_area("Descripción (se muestra debajo del título del chat)", a["description"])
        welcome = st.text_area("Mensaje de bienvenida", a["welcome"])
        if st.form_submit_button("Guardar"):
            save("assistant", {"name": name, "description": description, "welcome": welcome})
    reset_button("assistant")

    section_header("prompts")
    p = effective["prompts"]
    with st.form("prompts"):
        answer = st.text_area("Prompt de respuesta (RAG): instrucciones para redactar la explicación", p["answer_system"],
                              height=220)
        extraction = st.text_area("Prompt de extracción: cómo leer el pedido. Variables: {colors}, {context}, "
                                  "{last_reply}; otras llaves van dobles ({{ }})", p["extraction"], height=320)
        if st.form_submit_button("Guardar"):
            save("prompts", {"answer_system": answer, "extraction": extraction})
    reset_button("prompts")

    section_header("replies")
    r = effective["replies"]
    with st.form("replies"):
        no_evidence = st.text_area("Sin evidencia ({event} se reemplaza por el evento)", r["no_evidence"])
        wedding_time = st.text_input("Pregunta de día o de noche", r["wedding_time"])
        st.caption("Preguntas por dato faltante (se unen con «y»)")
        questions = {slot: st.text_input(slot, text, key=f"q-{slot}") for slot, text in r["questions"].items()}
        st.caption("Pregunta al final de «no hay combinación», según lo que bloquea")
        change = {c: st.text_input(c, text, key=f"c-{c}") for c, text in r["change_questions"].items()}
        if st.form_submit_button("Guardar"):
            save("replies", {"no_evidence": no_evidence, "wedding_time": wedding_time, "questions": questions,
                             "change_questions": change})
    reset_button("replies")

    section_header("recommendations")
    with st.form("recommendations"):
        count_label = "Cantidad de opciones que muestra el chat en cada recomendación"
        count = st.number_input(count_label, 1, 6,
                                bounded(count_label, int(effective["recommendations"]["count"]), 1, 6),
                                help="La primera es la recomendada; las demás son alternativas verificadas, "
                                     "con un saco distinto cada una mientras haya.")
        if st.form_submit_button("Guardar"):
            save("recommendations", {"count": int(count)})
    reset_button("recommendations")

    section_header("retrieval")
    rt = effective["retrieval"]
    with st.form("retrieval"):
        evidence_label = "Umbral de evidencia (similitud mínima del evento con su guía)"
        evidence = st.slider(evidence_label, -1.0, 1.0,
                             bounded(evidence_label, float(rt["evidence_threshold"]), -1.0, 1.0), 0.01)
        facet_label = "Umbral por faceta (guías de temporada y combinación)"
        facet = st.slider(facet_label, -1.0, 1.0,
                          bounded(facet_label, float(rt["facet_threshold"]), -1.0, 1.0), 0.01)
        sheets = st.number_input("Fichas recuperadas por prenda", 1, None,
                                 bounded("Fichas recuperadas por prenda", int(rt["sheets_per_garment"]), 1))
        guides_k = st.number_input("Guías por consulta", 1, None,
                                   bounded("Guías por consulta", int(rt["guides_per_query"]), 1))
        if st.form_submit_button("Guardar"):
            save("retrieval", {"evidence_threshold": evidence, "facet_threshold": facet,
                               "sheets_per_garment": int(sheets), "guides_per_query": int(guides_k)})
    reset_button("retrieval")

    section_header("ranking")
    rk = effective["ranking"]
    with st.form("ranking"):
        st.caption("Pesos del puntaje híbrido")
        columns = st.columns(2)
        weights = {}
        for column, (key, title) in zip(columns, (("weights_with_history", "Cliente con historial"),
                                                  ("weights_new_user", "Cliente nuevo"))):
            with column:
                st.markdown(f"**{title}**")
                weights[key] = {w: st.number_input(w, 0.0, None, bounded(w, float(rk[key][w]), 0.0), 0.01,
                                           key=f"{key}-{w}")
                                for w in ("context", "profile", "popularity")}
        order = st.text_input("Orden de negociabilidad (de más a menos negociable)", ", ".join(rk["negotiability"]))
        if st.form_submit_button("Guardar"):
            save("ranking", {**weights, "negotiability": [x.strip() for x in order.split(",") if x.strip()]})
    reset_button("ranking")

with tabs[5]:
    section_header("rules")
    st.caption("Vocabulario del lector por reglas (el que funciona sin LLM y valida lo que lee el LLM). Los colores "
               "del catálogo se suman solos.")
    rules = effective["rules"]
    left, right = st.columns(2)
    with left:
        colors = editable_table(pd.DataFrame(sorted(rules["color_words"].items()), columns=["word", "color"]),
                                "colors", hide_index=True,
                                column_config={"word": "Palabra del usuario", "color": "Color del catálogo"})
        months = editable_table(pd.DataFrame(sorted(rules["season_months"].items()), columns=["month", "season"]),
                                "months", hide_index=True,
                                column_config={"month": "Mes",
                                               "season": st.column_config.SelectboxColumn("Temporada", options=["summer", "winter"])})
    with right:
        sizes = editable_table(pd.DataFrame(sorted(rules["size_words"].items()), columns=["word", "size"]),
                               "sizes", hide_index=True,
                               column_config={"word": "Palabra del usuario", "size": "Talle de camisa"})
        events = st.text_area("Palabras de otros eventos (una por línea)", "\n".join(rules["other_event_words"]),
                              height=260)
    if st.button("Guardar reglas", type="primary"):
        def pairs(frame, key, value):
            return {str(r[key]).strip(): str(r[value]).strip() for r in frame.fillna("").to_dict("records")
                    if str(r[key]).strip() and str(r[value]).strip()}
        save("rules", {"color_words": pairs(colors, "word", "color"), "size_words": pairs(sizes, "word", "size"),
                       "season_months": pairs(months, "month", "season"),
                       "other_event_words": [w.strip() for w in events.splitlines() if w.strip()]})
    reset_button("rules")
