"""AuthNeuro — Streamlit entry point (Surgeon's Console)."""

import importlib.util
from pathlib import Path

import streamlit as st

st.set_page_config(
    page_title="AuthNeuro — Prior Authorization",
    page_icon="🧠",
    layout="wide",
    initial_sidebar_state="expanded",
)

_console_path = Path(__file__).parent / "pages" / "surgeon_console.py"
_spec = importlib.util.spec_from_file_location("surgeon_console", _console_path)
_module = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(_module)
_module.main()
