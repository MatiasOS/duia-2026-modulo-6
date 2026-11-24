"""Entry point of the Streamlit app: the chat (/) and the admin page (/admin).

    streamlit run src/ui/main.py        (python run.py does it)
"""
import streamlit as st

pages = [
    st.Page("app.py", title="Chat", icon="🤵", default=True),
    st.Page("pages/admin.py", title="Administración", icon="🛠️", url_path="admin"),
]
st.navigation(pages).run()
