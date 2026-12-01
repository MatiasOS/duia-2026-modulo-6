"""Entry point of the Streamlit app: the chat (/) and the admin page (/admin).

    streamlit run src/ui/main.py        (python run.py does it)

It loads ``theme.css`` once, so the scoped styles reach both pages.
"""
from pathlib import Path

import streamlit as st

st.html(Path(__file__).with_name("theme.css"))
pages = [
    st.Page("app.py", title="Chat", default=True),
    st.Page("pages/admin.py", title="Administración", url_path="admin"),
]
st.navigation(pages).run()
