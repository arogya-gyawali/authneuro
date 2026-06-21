"""AuthNeuro — unified entry point.

Hosts both the AuthNeuro Dashboard and the Surgeon's Console as pages in a
single Streamlit app/port. Run with: streamlit run app.py
"""

import streamlit as st

st.set_page_config(page_title="AuthNeuro", page_icon="🧠", layout="wide")

pg = st.navigation(
    [
        st.Page("pages/dashboard.py", title="AuthNeuro Dashboard", icon="🧠", default=True),
        st.Page("pages/surgeon_console.py", title="Surgeon's Console", icon="🩺"),
    ],
    position="top",
)
pg.run()
