"""AuthNeuro — Surgeon's Console (clinical intake + diagnostic synthesis layout)."""

import base64
import hashlib
import html
import os
import re
import tempfile
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

import requests
import streamlit as st
import streamlit.components.v1 as components

BASE_URL = os.environ.get("API_BASE_URL", "http://127.0.0.1:8001")
HEALTH_URL = f"{BASE_URL}/health"
AUTHORIZE_URL = f"{BASE_URL}/api/v1/authorize"
METRICS_EXTRACT_URL = f"{BASE_URL}/api/v1/metrics/extract"
DICTATE_URL = f"{BASE_URL}/api/v1/dictate"
OBSERVABILITY_URL = f"{BASE_URL}/api/v1/observability"
STATS_TMP_DIR = Path(tempfile.gettempdir()) / "authneuro_freesurfer"
STATS_TMP_DIR.mkdir(parents=True, exist_ok=True)
ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
LOADING_VIDEO = ASSETS_DIR / "pipeline_loading.mp4"

# Clinical dark palette
SLATE = "#1E293B"
SLATE_DEEP = "#0F172A"
SLATE_PANEL = "#334155"
EMERALD = "#10B981"
AMBER = "#F59E0B"
TEXT = "#F8FAFC"
TEXT_LABEL = "#E2E8F0"
MUTED = "#CBD5E1"
BORDER = "#475569"
INPUT_BG = "#334155"

CARRIER_CHOICES: list[tuple[str, str]] = [
    ("Aetna", "aetna"),
    ("Cigna", "cigna"),
    ("UnitedHealthcare", "united"),
    ("Blue Cross Blue Shield", "bcbs"),
    ("Humana", "humana"),
]
CARRIER_DISPLAY = [label for label, _ in CARRIER_CHOICES]

TARGET_STRUCTURE_OPTIONS = [
    "left hippocampus",
    "right hippocampus",
    "left amygdala",
    "right amygdala",
]

FREESURFER_UPLOAD_KEY = "freesurfer_stats_upload"

IMAGING_UPLOAD_TYPES = ["stats"]

IMAGING_UPLOAD_LABEL = "FreeSurfer morphometry report (.stats)"

IMAGING_UPLOAD_HELP = (
    "Post–recon-all morphometry export, typically aseg.stats from the subject stats directory."
)

STATS_FORMAT_GUIDE = """
**Required file:** FreeSurfer `.stats` morphometry report (generated after `recon-all`).

| Report | Usual location | Measures used in the LMN |
|--------|----------------|-------------------------|
| **`aseg.stats`** | `stats/aseg.stats` | Hippocampal volume, atrophy |
| **`lh.aparc.stats`** | `stats/lh.aparc.stats` | Regional cortical thickness |

**Demo filenames:** `MRN-10482_aseg.stats`, `sub-101_aseg.stats` (patient ID + report type).

AuthNeuro extracts these values for the imaging section of your Letter of Medical Necessity.

**Not accepted:** raw MRI, DICOM, or NIfTI without a companion `.stats` report.
"""

VALUE_PROPOSITION = (
    "Quantitative neuroimaging from FreeSurfer is rarely available in a form payers accept at the bedside. "
    "AuthNeuro reads your morphometry report, extracts hippocampal and cortical measures, and combines them "
    "with your clinical indication to draft a Letter of Medical Necessity for prior authorization."
)

PIPELINE_LABELS = {
    "redis_exact": "Prior draft recalled",
    "langcache_semantic": "Similar case on file",
    "claude_live": "New draft generated",
    "placeholder": "Template draft",
}

STATE_LABELS = {
    "PROCESSING": "Reviewing imaging and clinical documentation…",
    "SUCCESS": "Finalizing letter draft…",
    "FAILED": "Unable to complete — please try again",
}


def lmn_pdf_url(case_id: str) -> str:
    return f"{BASE_URL}/api/v1/cases/{case_id}/lmn.pdf"


def job_state_url(job_id: str) -> str:
    return f"{BASE_URL}/api/v1/jobs/{job_id}/state"


def _init_session() -> None:
    defaults = {
        "clinical_indication": "",
        "last_response": None,
        "last_payload": None,
        "case_history": [],
        "letter_draft": "",
        "pipeline_running": False,
        "pending_payload": None,
        "dictation_reset": 0,
        "preview_metrics": None,
        "freesurfer_stats_path": None,
        "metrics_source": None,
        "imaging_upload_reset": 0,
        "confirm_letter_metrics": False,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def inject_css() -> None:
    st.markdown(
        f"""
        <style>
        :root {{
            --text-color: {TEXT};
            --text-label: {TEXT_LABEL};
            --muted: {MUTED};
        }}

        .stApp, .stApp [data-testid="stAppViewContainer"] {{
            background-color: {SLATE_DEEP};
            color: {TEXT};
        }}

        [data-testid="stSidebar"], [data-testid="stSidebarContent"] {{
            background-color: {SLATE};
            border-right: 1px solid {BORDER};
            color: {TEXT};
        }}

        [data-testid="stHeader"] {{
            background-color: {SLATE_DEEP};
        }}

        /* Global readable text */
        .stApp p, .stApp li, .stApp span, .stApp label,
        [data-testid="stMarkdownContainer"] p,
        [data-testid="stMarkdownContainer"] li,
        [data-testid="stWidgetLabel"] p,
        [data-testid="stWidgetLabel"] label,
        label[data-testid="stWidgetLabel"] {{
            color: {TEXT_LABEL} !important;
        }}

        [data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {{
            color: {MUTED} !important;
        }}

        [data-testid="stSidebar"] h1, [data-testid="stSidebar"] h2,
        [data-testid="stSidebar"] h3, [data-testid="stSidebar"] p,
        [data-testid="stSidebar"] label, [data-testid="stSidebar"] span {{
            color: {TEXT_LABEL} !important;
        }}

        /* Text inputs & text areas */
        div[data-baseweb="input"] > div,
        div[data-baseweb="textarea"] > div,
        div[data-baseweb="select"] > div {{
            background-color: {INPUT_BG} !important;
            border-color: {BORDER} !important;
        }}

        div[data-baseweb="input"] input,
        div[data-baseweb="textarea"] textarea {{
            color: {TEXT} !important;
            -webkit-text-fill-color: {TEXT} !important;
            caret-color: {EMERALD} !important;
        }}

        div[data-baseweb="input"] input::placeholder,
        div[data-baseweb="textarea"] textarea::placeholder {{
            color: {MUTED} !important;
            opacity: 1 !important;
        }}

        /* Selectbox */
        div[data-baseweb="select"] span {{
            color: {TEXT} !important;
        }}

        /* Tabs */
        [data-testid="stTabs"] button {{
            color: {MUTED} !important;
        }}
        [data-testid="stTabs"] button[aria-selected="true"] {{
            color: {TEXT} !important;
            border-bottom-color: {EMERALD} !important;
        }}

        /* File uploader */
        [data-testid="stFileUploader"] section {{
            background: {INPUT_BG} !important;
            border: 1px dashed {BORDER} !important;
        }}
        [data-testid="stFileUploader"] small,
        [data-testid="stFileUploader"] span,
        [data-testid="stFileUploader"] p {{
            color: {MUTED} !important;
        }}

        /* Checkbox */
        [data-testid="stCheckbox"] label span {{
            color: {TEXT_LABEL} !important;
        }}

        /* Secondary buttons */
        button[kind="secondary"] {{
            color: {TEXT} !important;
            border-color: {BORDER} !important;
            background: {SLATE_PANEL} !important;
        }}

        /* Spinner */
        [data-testid="stSpinner"] {{
            color: {TEXT} !important;
        }}

        /* Top navigation (st.navigation) */
        header[data-testid="stHeader"] a,
        header[data-testid="stHeader"] span,
        [data-testid="stToolbar"] {{
            color: {TEXT_LABEL} !important;
        }}

        /* Audio input */
        [data-testid="stAudioInput"] label,
        [data-testid="stAudioInput"] p,
        [data-testid="stAudioInput"] span {{
            color: {TEXT_LABEL} !important;
        }}

        /* Disabled fields remain readable */
        input:disabled, textarea:disabled {{
            color: {MUTED} !important;
            -webkit-text-fill-color: {MUTED} !important;
            opacity: 1 !important;
        }}

        .block-container {{
            padding-top: 1.5rem;
            max-width: 1400px;
        }}
        [data-testid="stMetric"] {{
            background: {SLATE};
            border: 1px solid {BORDER};
            border-radius: 12px;
            padding: 0.85rem 1rem;
        }}
        [data-testid="stMetricLabel"] {{
            color: {MUTED} !important;
            font-size: 0.72rem !important;
            text-transform: uppercase;
            letter-spacing: 0.05em;
        }}
        [data-testid="stMetricValue"] {{
            color: {TEXT} !important;
            font-weight: 700 !important;
        }}
        div[data-testid="stAlert"] {{
            border-radius: 10px;
        }}

        @keyframes an-gradient-shift {{
            0% {{ background-position: 0% 50%; }}
            50% {{ background-position: 100% 50%; }}
            100% {{ background-position: 0% 50%; }}
        }}
        @keyframes an-fade-in-up {{
            from {{ opacity: 0; transform: translateY(14px); }}
            to {{ opacity: 1; transform: translateY(0); }}
        }}
        @keyframes an-pulse-dot {{
            0%, 100% {{ transform: scale(1); opacity: 1; box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.55); }}
            50% {{ transform: scale(1.15); opacity: 0.85; box-shadow: 0 0 0 8px rgba(16, 185, 129, 0); }}
        }}
        @keyframes an-shimmer {{
            0% {{ background-position: -200% center; }}
            100% {{ background-position: 200% center; }}
        }}
        @keyframes an-float {{
            0%, 100% {{ transform: translateY(0); }}
            50% {{ transform: translateY(-4px); }}
        }}
        @keyframes an-ring-spin {{
            from {{ transform: rotate(0deg); }}
            to {{ transform: rotate(360deg); }}
        }}

        .an-header {{
            position: relative;
            overflow: hidden;
            background: linear-gradient(135deg, #0f172a 0%, #1e293b 40%, #134e4a 100%);
            background-size: 200% 200%;
            border: 1px solid rgba(16, 185, 129, 0.25);
            border-radius: 16px;
            padding: 1.15rem 1.5rem;
            margin-bottom: 1.25rem;
            display: flex;
            align-items: center;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 0.85rem;
            box-shadow: 0 8px 32px rgba(0, 0, 0, 0.35);
            animation: an-fade-in-up 0.6s ease-out, an-gradient-shift 12s ease infinite;
        }}
        .an-header::before {{
            content: "";
            position: absolute;
            inset: 0;
            background: radial-gradient(circle at 20% 50%, rgba(16, 185, 129, 0.12) 0%, transparent 50%),
                        radial-gradient(circle at 80% 20%, rgba(6, 182, 212, 0.08) 0%, transparent 40%);
            pointer-events: none;
        }}
        .an-header-brand {{
            display: flex;
            align-items: center;
            gap: 1rem;
            position: relative;
            z-index: 1;
        }}
        .an-logo-wrap {{
            width: 48px;
            height: 48px;
            border-radius: 14px;
            background: rgba(15, 23, 42, 0.6);
            border: 1px solid rgba(16, 185, 129, 0.35);
            display: flex;
            align-items: center;
            justify-content: center;
            animation: an-float 4s ease-in-out infinite;
        }}
        .an-logo-wrap svg {{
            width: 28px;
            height: 28px;
        }}
        .an-header h1 {{
            margin: 0;
            font-size: 1.4rem;
            font-weight: 800;
            color: {TEXT};
            letter-spacing: -0.02em;
        }}
        .an-header p {{
            margin: 0.2rem 0 0;
            color: {MUTED};
            font-size: 0.88rem;
            max-width: 36rem;
        }}
        .an-status-pill {{
            display: inline-flex;
            align-items: center;
            gap: 0.5rem;
            padding: 0.4rem 0.95rem;
            border-radius: 999px;
            font-size: 0.8rem;
            font-weight: 700;
            border: 1px solid {BORDER};
            background: rgba(15, 23, 42, 0.75);
            color: {TEXT};
            position: relative;
            z-index: 1;
            backdrop-filter: blur(8px);
        }}
        .an-status-dot {{
            width: 9px;
            height: 9px;
            border-radius: 50%;
            flex-shrink: 0;
        }}
        .an-status-dot.ready {{
            background: {EMERALD};
            animation: an-pulse-dot 2s ease-in-out infinite;
        }}
        .an-status-dot.limited {{
            background: {AMBER};
            animation: an-pulse-dot 2.5s ease-in-out infinite;
        }}
        .an-status-dot.offline {{
            background: #ef4444;
        }}
        .an-intake-wrap {{
            max-width: 640px;
            margin: 0 auto 1.25rem;
            background: {SLATE};
            border: 1px solid {BORDER};
            border-radius: 16px;
            padding: 1.5rem 1.6rem 1.35rem;
            animation: an-fade-in-up 0.7s ease-out 0.15s both;
            box-shadow: 0 12px 40px rgba(0, 0, 0, 0.25);
        }}
        .an-hero {{
            text-align: center;
            margin-bottom: 1.35rem;
        }}
        .an-hero h2 {{
            margin: 0;
            font-size: 1.25rem;
            font-weight: 800;
            color: {TEXT};
        }}
        .an-hero p {{
            margin: 0.4rem 0 0;
            color: {MUTED};
            font-size: 0.92rem;
            line-height: 1.5;
        }}
        .an-steps {{
            display: flex;
            justify-content: center;
            gap: 0.5rem;
            flex-wrap: wrap;
            margin-top: 0.85rem;
        }}
        .an-step {{
            background: {SLATE_PANEL};
            border: 1px solid {BORDER};
            border-radius: 999px;
            padding: 0.28rem 0.75rem;
            font-size: 0.72rem;
            font-weight: 600;
            color: {MUTED};
            animation: an-fade-in-up 0.5s ease-out both;
        }}
        .an-step:nth-child(1) {{ animation-delay: 0.2s; }}
        .an-step:nth-child(2) {{ animation-delay: 0.35s; }}
        .an-step:nth-child(3) {{ animation-delay: 0.5s; }}
        .an-section {{
            background: {SLATE};
            border: 1px solid {BORDER};
            border-radius: 14px;
            padding: 1.2rem 1.4rem;
            margin-bottom: 1.1rem;
            animation: an-fade-in-up 0.55s ease-out both;
        }}
        .an-section-title {{
            margin: 0 0 0.85rem;
            font-size: 0.78rem;
            font-weight: 700;
            letter-spacing: 0.08em;
            text-transform: uppercase;
            color: {TEXT_LABEL};
        }}
        .an-threshold-ok {{
            background: rgba(16, 185, 129, 0.12);
            border: 1px solid {EMERALD};
            color: {EMERALD};
            border-radius: 12px;
            padding: 0.9rem 1.1rem;
            font-weight: 700;
            margin-bottom: 1rem;
        }}
        .an-threshold-warn {{
            background: rgba(245, 158, 11, 0.12);
            border: 1px solid {AMBER};
            color: {AMBER};
            border-radius: 12px;
            padding: 0.9rem 1.1rem;
            font-weight: 700;
            margin-bottom: 1rem;
        }}
        div[data-testid="stVerticalBlock"]:has(.an-primary-run) button[kind="primary"] {{
            min-height: 3.75rem !important;
            font-size: 1.12rem !important;
            font-weight: 800 !important;
            letter-spacing: 0.02em;
            border-radius: 14px !important;
            background: linear-gradient(
                110deg,
                #059669 0%,
                #10B981 25%,
                #34d399 50%,
                #10B981 75%,
                #059669 100%
            ) !important;
            background-size: 200% auto !important;
            animation: an-shimmer 4s linear infinite !important;
            border: 2px solid #34d399 !important;
            box-shadow: 0 8px 28px rgba(16, 185, 129, 0.35) !important;
            transition: transform 0.15s ease, box-shadow 0.15s ease !important;
        }}
        div[data-testid="stVerticalBlock"]:has(.an-primary-run) button[kind="primary"]:hover {{
            transform: translateY(-2px) !important;
            box-shadow: 0 12px 32px rgba(16, 185, 129, 0.45) !important;
        }}
        div[data-testid="stVerticalBlock"]:has(.an-primary-run) button[kind="primary"]:disabled {{
            opacity: 0.55 !important;
            transform: none !important;
            box-shadow: none !important;
        }}
        .an-loading-panel {{
            max-width: 960px;
            margin: 0 auto 2.5rem;
            padding: 0 1rem 1.5rem;
            text-align: center;
            animation: an-fade-in-up 0.5s ease-out;
        }}
        .an-loading-ring {{
            width: 56px;
            height: 56px;
            margin: 0 auto 1rem;
            border: 3px solid {BORDER};
            border-top-color: {EMERALD};
            border-radius: 50%;
            animation: an-ring-spin 1s linear infinite;
        }}
        .an-loading-cinematic {{
            width: 100%;
            max-width: 720px;
            margin: 0.75rem auto 0;
            aspect-ratio: 16 / 9;
            border-radius: 14px;
            border: 1px solid rgba(16, 185, 129, 0.3);
            background: linear-gradient(135deg, #0f172a, #1e293b, #134e4a);
            background-size: 200% 200%;
            animation: an-gradient-shift 8s ease infinite;
            position: relative;
            overflow: hidden;
            box-shadow: 0 12px 40px rgba(0, 0, 0, 0.35);
        }}
        .an-loading-cinematic::after {{
            content: "";
            position: absolute;
            inset: 0;
            background: linear-gradient(
                105deg,
                transparent 40%,
                rgba(16, 185, 129, 0.15) 50%,
                transparent 60%
            );
            animation: an-shimmer 2.5s linear infinite;
        }}
        .an-loading-cinematic span {{
            position: absolute;
            inset: 0;
            display: flex;
            align-items: center;
            justify-content: center;
            color: {MUTED};
            font-size: 0.9rem;
            font-weight: 600;
            letter-spacing: 0.04em;
            z-index: 1;
        }}
        .an-loading-video-wrap {{
            width: 100%;
            max-width: 720px;
            margin: 0.75rem auto 0;
            border-radius: 14px;
            overflow: hidden;
            border: 1px solid rgba(16, 185, 129, 0.3);
            box-shadow: 0 12px 40px rgba(0, 0, 0, 0.35);
            line-height: 0;
        }}
        .an-loading-video-wrap video {{
            width: 100%;
            height: auto;
            display: block;
            pointer-events: none;
        }}
        .an-loading-title {{
            color: {TEXT};
            font-size: 1.15rem;
            font-weight: 700;
            margin: 0.5rem 0 0.25rem;
        }}
        .an-loading-sub {{
            color: {MUTED};
            font-size: 0.9rem;
            margin-bottom: 0.75rem;
        }}
        .an-loading-status {{
            color: {EMERALD};
            font-size: 0.88rem;
            font-weight: 600;
            margin: 0.75rem auto 0;
            min-height: 1.5rem;
        }}
        .an-empty-landing {{
            max-width: 880px;
            margin: 2rem auto 1.5rem;
            padding: 2rem 2.25rem;
            border-radius: 16px;
            border: 1px dashed {BORDER};
            background: linear-gradient(145deg, rgba(30, 41, 59, 0.9), rgba(15, 23, 42, 0.95));
            text-align: center;
            animation: an-fade-in-up 0.55s ease-out;
        }}
        .an-empty-landing h2 {{
            color: {TEXT};
            font-size: 1.35rem;
            margin: 0 0 0.5rem;
        }}
        .an-empty-landing p {{
            color: {MUTED};
            margin: 0;
            font-size: 0.95rem;
        }}
        .an-metrics-preview-wrap {{
            max-width: 960px;
            margin: 0 auto 1.25rem;
            padding: 1.25rem 1.5rem;
            border-radius: 14px;
            border: 1px solid rgba(16, 185, 129, 0.25);
            background: rgba(30, 41, 59, 0.55);
            animation: an-fade-in-up 0.45s ease-out;
        }}
        .an-value-prop {{
            max-width: 960px;
            margin: 0 auto 1.25rem;
            padding: 1.35rem 1.6rem;
            border-radius: 14px;
            border: 1px solid rgba(16, 185, 129, 0.3);
            background: linear-gradient(135deg, rgba(16, 185, 129, 0.1), rgba(15, 23, 42, 0.85));
            animation: an-fade-in-up 0.5s ease-out;
        }}
        .an-value-prop h2 {{
            margin: 0 0 0.5rem;
            font-size: 1.05rem;
            font-weight: 800;
            color: {TEXT};
            letter-spacing: -0.01em;
        }}
        .an-value-prop p {{
            margin: 0;
            color: {MUTED};
            font-size: 0.92rem;
            line-height: 1.55;
        }}
        .an-value-prop-steps {{
            display: flex;
            flex-wrap: wrap;
            gap: 0.45rem;
            margin-top: 0.85rem;
        }}
        .an-framework-badge {{
            display: inline-flex;
            align-items: center;
            gap: 0.35rem;
            font-size: 0.68rem;
            font-weight: 700;
            letter-spacing: 0.06em;
            text-transform: uppercase;
            color: {EMERALD};
            background: rgba(16, 185, 129, 0.12);
            border: 1px solid rgba(16, 185, 129, 0.35);
            border-radius: 999px;
            padding: 0.28rem 0.65rem;
            margin-bottom: 0.65rem;
        }}
        .an-letter-confirm {{
            margin: 1rem 0 0.85rem;
            padding: 1rem 1.15rem;
            border-radius: 12px;
            border: 1px solid rgba(16, 185, 129, 0.35);
            background: rgba(16, 185, 129, 0.08);
        }}
        .an-letter-confirm h4 {{
            margin: 0 0 0.45rem;
            font-size: 0.82rem;
            font-weight: 800;
            letter-spacing: 0.04em;
            text-transform: uppercase;
            color: {TEXT};
        }}
        .an-letter-confirm p {{
            margin: 0 0 0.65rem;
            font-size: 0.88rem;
            color: {MUTED};
            line-height: 1.45;
        }}
        .an-letter-confirm ul {{
            margin: 0;
            padding-left: 1.15rem;
            color: {TEXT_LABEL};
            font-size: 0.9rem;
            line-height: 1.55;
        }}
        .an-metrics-context {{
            margin: 0 0 0.75rem;
            font-size: 0.88rem;
            color: {MUTED};
            line-height: 1.45;
        }}
        .an-metrics-context strong {{
            color: {TEXT_LABEL};
        }}
        .an-threshold-placeholder {{
            border: 1px dashed {BORDER};
            border-radius: 10px;
            padding: 0.85rem 1rem;
            color: {MUTED};
            font-size: 0.88rem;
            text-align: center;
            margin-bottom: 1rem;
        }}
        .an-metric-skeleton .stMetric label {{
            color: {MUTED} !important;
        }}
        .an-upload-hero {{
            max-width: 720px;
            margin: 1.5rem auto 2rem;
            padding: 1.75rem 2rem 1.25rem;
            border-radius: 16px;
            border: 2px dashed rgba(16, 185, 129, 0.45);
            background: linear-gradient(160deg, rgba(16, 185, 129, 0.08), rgba(15, 23, 42, 0.9));
            text-align: center;
            animation: an-fade-in-up 0.5s ease-out;
        }}
        .an-upload-hero h3 {{
            color: {TEXT};
            margin: 0 0 0.35rem;
            font-size: 1.2rem;
        }}
        .an-upload-hero p {{
            color: {MUTED};
            margin: 0 0 1rem;
            font-size: 0.92rem;
            line-height: 1.5;
        }}
        .an-step-rail {{
            display: flex;
            flex-wrap: wrap;
            gap: 0.5rem;
            margin: 0 0 1rem;
            justify-content: center;
        }}
        .an-step-pill {{
            font-size: 0.72rem;
            font-weight: 700;
            letter-spacing: 0.04em;
            text-transform: uppercase;
            padding: 0.35rem 0.65rem;
            border-radius: 999px;
            border: 1px solid {BORDER};
            color: {MUTED};
        }}
        .an-step-pill.active {{
            border-color: {EMERALD};
            color: {EMERALD};
            background: rgba(16, 185, 129, 0.12);
        }}
        .an-step-pill.done {{
            border-color: {EMERALD};
            color: {TEXT};
            background: rgba(16, 185, 129, 0.2);
        }}
        [data-testid="stSidebar"] .an-sidebar-step {{
            font-size: 0.8rem;
            color: {MUTED};
            margin-bottom: 0.75rem;
            line-height: 1.45;
        }}
        .an-tel-card {{
            background: {SLATE};
            border: 1px solid {BORDER};
            border-radius: 12px;
            padding: 1rem 1.15rem;
            margin-bottom: 0.85rem;
            height: 100%;
        }}
        .an-tel-card h5 {{
            margin: 0 0 0.35rem;
            font-size: 0.72rem;
            font-weight: 700;
            letter-spacing: 0.07em;
            text-transform: uppercase;
            color: {MUTED};
        }}
        .an-tel-card .value {{
            font-size: 1.45rem;
            font-weight: 800;
            color: {TEXT};
            line-height: 1.2;
        }}
        .an-tel-card .sub {{
            margin-top: 0.45rem;
            font-size: 0.82rem;
            color: {MUTED};
            line-height: 1.45;
        }}
        .an-cache-hit {{
            background: rgba(16, 185, 129, 0.18);
            border: 2px solid {EMERALD};
            border-radius: 12px;
            padding: 1rem 1.15rem;
            color: {EMERALD};
            font-weight: 800;
            font-size: 1rem;
            margin-top: 0.35rem;
        }}
        .an-cache-hit .note {{
            margin-top: 0.5rem;
            font-weight: 500;
            font-size: 0.84rem;
            color: #6ee7b7;
            line-height: 1.45;
        }}
        .an-cache-neutral {{
            background: {SLATE_PANEL};
            border: 1px solid {BORDER};
            border-radius: 12px;
            padding: 1rem 1.15rem;
            color: {TEXT_LABEL};
            font-weight: 700;
            margin-top: 0.35rem;
        }}
        .an-log-row {{
            display: flex;
            justify-content: space-between;
            gap: 1rem;
            padding: 0.55rem 0;
            border-bottom: 1px solid {BORDER};
            font-size: 0.9rem;
        }}
        .an-log-row:last-child {{ border-bottom: none; }}
        .an-log-label {{ color: {TEXT_LABEL}; font-weight: 600; }}
        .an-log-status {{ color: {EMERALD}; font-weight: 700; text-align: right; }}
        .an-log-status-warn {{ color: {AMBER}; font-weight: 700; text-align: right; }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def check_backend_health() -> str:
    try:
        resp = requests.get(HEALTH_URL, timeout=3)
        if not resp.ok:
            return "unreachable"
        payload = resp.json()
        if payload.get("status") == "ok" and payload.get("redis") == "connected":
            return "ok"
        return "redis_down"
    except requests.exceptions.RequestException:
        return "unreachable"


def safe_error_detail(response: requests.Response) -> str:
    try:
        return response.json().get("detail", "Unknown error")
    except ValueError:
        return "Unknown error"


def _canonical_stats_filename(filename: str) -> str:
    """Strip repeated temp-dir UUID prefixes so re-saves cannot grow the name without bound."""
    name = Path(filename).name
    while True:
        match = re.match(r"^[a-f0-9]{32}_(.+)$", name, re.IGNORECASE)
        if not match:
            break
        name = match.group(1)
    return name or "upload.stats"


def _normalize_stats_display_name(filename: str, subject_id: str = "") -> str:
    """
    Prefer clinical filenames like MRN-10482_aseg.stats for UI and charting.
    """
    base = _canonical_stats_filename(filename)
    if re.fullmatch(r"[\w.-]+_aseg\.stats", base, re.IGNORECASE):
        return base

    subject = (subject_id or "").strip()
    lowered = base.lower()
    if lowered in {"aseg.stats", "aseg"} or lowered.startswith("aseg"):
        return f"{subject}_aseg.stats" if subject else "aseg.stats"
    if lowered.startswith("aseg_") and subject:
        return f"{subject}_aseg.stats"
    return base


def save_freesurfer_upload(uploaded_file) -> str | None:
    if uploaded_file is None:
        return None
    safe_name = _canonical_stats_filename(uploaded_file.name)
    dest = STATS_TMP_DIR / f"{uuid.uuid4().hex}_{safe_name}"
    dest.write_bytes(uploaded_file.getvalue())
    return str(dest)


def _normalize_structure_slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_")


def _coerce_target_structure() -> None:
    """Keep target structure on a supported option (avoids stale free-text typos)."""
    current = (st.session_state.get("intake_structure") or "left hippocampus").strip().lower()
    if current in TARGET_STRUCTURE_OPTIONS:
        return
    slug = _normalize_structure_slug(current)
    for option in TARGET_STRUCTURE_OPTIONS:
        if _normalize_structure_slug(option) == slug:
            st.session_state["intake_structure"] = option
            return
    st.session_state["intake_structure"] = "left hippocampus"


def _target_structure_slug() -> str:
    _coerce_target_structure()
    return (
        (st.session_state.get("intake_structure") or "left hippocampus")
        .strip()
        .replace(" ", "_")
        .lower()
    )


def _stats_upload_fingerprint(uploaded_file) -> str:
    return hashlib.sha256(uploaded_file.getvalue()).hexdigest()


def _stats_session_ready() -> bool:
    """True when morphometry is loaded — survives file_uploader unmount on reruns."""
    if _get_uploaded_stats_file() is not None:
        return True
    stats_path = st.session_state.get("freesurfer_stats_path")
    if stats_path and Path(stats_path).is_file():
        return True
    return bool(st.session_state.get("preview_metrics"))


def _disk_stats_upload(stats_path: str):
    """Minimal upload-like object for re-parsing a .stats file already on disk."""

    class _DiskUpload:
        name = (
            st.session_state.get("stats_upload_filename")
            or _canonical_stats_filename(stats_path)
        )
        type = "application/octet-stream"

        @staticmethod
        def getvalue() -> bytes:
            return Path(stats_path).read_bytes()

    return _DiskUpload()


def ensure_stats_on_disk(uploaded_file) -> str | None:
    """Persist sidebar upload once per file revision."""
    existing_path = st.session_state.get("freesurfer_stats_path")
    fp = _stats_upload_fingerprint(uploaded_file)
    if st.session_state.get("_stats_fp") == fp and existing_path and Path(existing_path).is_file():
        return existing_path
    if st.session_state.get("_stats_fp") != fp:
        path = save_freesurfer_upload(uploaded_file)
        st.session_state["freesurfer_stats_path"] = path
        st.session_state["_stats_fp"] = fp
        st.session_state["stats_upload_filename"] = _normalize_stats_display_name(
            uploaded_file.name,
            st.session_state.get("intake_subject", ""),
        )
        st.session_state.pop("preview_metrics", None)
        st.session_state.pop("_metrics_fp", None)
        st.session_state["confirm_letter_metrics"] = False
    return st.session_state.get("freesurfer_stats_path")


def fetch_preview_metrics(uploaded_file, *, subject_id: str, target_structure: str) -> dict | None:
    try:
        files = {
            "stats_file": (
                _canonical_stats_filename(uploaded_file.name),
                uploaded_file.getvalue(),
                uploaded_file.type or "application/octet-stream",
            )
        }
        data = {
            "subject_id": subject_id or "PREVIEW",
            "target_structure": target_structure,
        }
        resp = requests.post(METRICS_EXTRACT_URL, files=files, data=data, timeout=45)
    except requests.exceptions.RequestException:
        st.error("Unable to reach the imaging service. Confirm the application server is running.")
        return None
    if not resp.ok:
        st.error(f"Could not read morphometry from this file: {safe_error_detail(resp)}")
        return None
    return resp.json()


def sync_preview_metrics(uploaded_file, *, persist_upload: bool = True) -> None:
    """Call backend clabtoolkit extraction whenever upload or ROI context changes."""
    if persist_upload:
        ensure_stats_on_disk(uploaded_file)
    subject_id = (st.session_state.get("intake_subject") or "").strip() or "PREVIEW"
    target_structure = _target_structure_slug()
    metrics_fp = f"{_stats_upload_fingerprint(uploaded_file)}:{subject_id}:{target_structure}"
    if (
        st.session_state.get("_metrics_fp") == metrics_fp
        and st.session_state.get("preview_metrics") is not None
    ):
        return

    with st.spinner("Extracting structural measures…"):
        metrics = fetch_preview_metrics(
            uploaded_file,
            subject_id=subject_id,
            target_structure=target_structure,
        )
    if metrics:
        prior_fp = st.session_state.get("_metrics_fp")
        st.session_state["preview_metrics"] = metrics
        st.session_state["_metrics_fp"] = metrics_fp
        if prior_fp and prior_fp != metrics_fp:
            st.session_state["confirm_letter_metrics"] = False
    elif st.session_state.get("_metrics_fp") != metrics_fp:
        st.session_state.pop("preview_metrics", None)
        st.session_state["confirm_letter_metrics"] = False


def sync_stats_metrics() -> None:
    """Parse KPIs from the required FreeSurfer .stats upload."""
    uploaded = _get_uploaded_stats_file()
    if uploaded is not None:
        sync_preview_metrics(uploaded)
        st.session_state["metrics_source"] = "freesurfer_stats"
        return

    stats_path = st.session_state.get("freesurfer_stats_path")
    if stats_path and Path(stats_path).is_file():
        subject_id = (st.session_state.get("intake_subject") or "").strip() or "PREVIEW"
        saved_name = st.session_state.get("stats_upload_filename")
        if saved_name:
            st.session_state["stats_upload_filename"] = _normalize_stats_display_name(
                saved_name,
                subject_id if subject_id != "PREVIEW" else "",
            )
        target_structure = _target_structure_slug()
        disk_upload = _disk_stats_upload(stats_path)
        metrics_fp = (
            f"{_stats_upload_fingerprint(disk_upload)}:{subject_id}:{target_structure}"
        )
        if (
            st.session_state.get("_metrics_fp") == metrics_fp
            and st.session_state.get("preview_metrics") is not None
        ):
            st.session_state["metrics_source"] = "freesurfer_stats"
            return
        sync_preview_metrics(disk_upload, persist_upload=False)
        st.session_state["metrics_source"] = "freesurfer_stats"
        return

    st.session_state.pop("preview_metrics", None)
    st.session_state.pop("metrics_source", None)
    st.session_state.pop("_metrics_fp", None)
    st.session_state.pop("freesurfer_stats_path", None)
    st.session_state.pop("stats_upload_filename", None)


def _metrics_source_label() -> str:
    if st.session_state.get("metrics_source") == "freesurfer_stats":
        return "Source: FreeSurfer morphometry report"
    return "Awaiting morphometry report"


def render_diagnostic_framework_badge() -> None:
    label = _metrics_source_label()
    st.markdown(
        f'<span class="an-framework-badge">{html.escape(label)}</span>',
        unsafe_allow_html=True,
    )


def render_value_proposition_banner() -> None:
    st.markdown(
        f"""
        <div class="an-value-prop">
            <h2>Prior authorization for neurosurgical cases</h2>
            <p>{html.escape(VALUE_PROPOSITION)}</p>
            <div class="an-value-prop-steps">
                <span class="an-step-pill active">1 · Imaging report</span>
                <span class="an-step-pill">2 · Patient &amp; payer</span>
                <span class="an-step-pill">3 · Clinical indication</span>
                <span class="an-step-pill">4 · Draft LMN</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def transcribe_audio(filename: str, audio_bytes: bytes, mime: str) -> str | None:
    try:
        files = {"audio": (filename, audio_bytes, mime)}
        resp = requests.post(DICTATE_URL, files=files, timeout=90)
    except requests.exceptions.RequestException:
        st.error("Dictation service is unavailable.")
        return None
    if not resp.ok:
        st.error(f"Transcription failed: {safe_error_detail(resp)}")
        return None
    return (resp.json().get("transcription") or "").strip()


def poll_job_state(job_id: str) -> str | None:
    try:
        resp = requests.get(job_state_url(job_id), timeout=1.5)
        if resp.ok:
            return resp.json().get("state")
    except requests.exceptions.RequestException:
        pass
    return None


def _start_authorize_worker(payload: dict) -> tuple[threading.Thread, dict, str]:
    """POST /authorize on a background thread. Reuses an in-flight worker if Streamlit reran mid-pipeline."""
    job_id = (payload.get("job_id") or "").strip() or uuid.uuid4().hex
    payload["job_id"] = job_id

    worker_state = st.session_state.get("_authorize_worker")
    if (
        isinstance(worker_state, dict)
        and worker_state.get("job_id") == job_id
        and worker_state.get("thread") is not None
    ):
        return worker_state["thread"], worker_state["holder"], job_id

    holder: dict = {}

    def worker() -> None:
        try:
            holder["response"] = requests.post(
                AUTHORIZE_URL,
                json=payload,
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                timeout=180,
            )
        except requests.exceptions.RequestException as exc:
            holder["error"] = exc

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    st.session_state["_authorize_worker"] = {
        "thread": thread,
        "holder": holder,
        "job_id": job_id,
    }
    return thread, holder, job_id


def _set_pipeline_status(status_slot, text: str) -> None:
    status_slot.markdown(
        f'<p class="an-loading-status">{html.escape(text)}</p>',
        unsafe_allow_html=True,
    )


def staged_authorize(payload: dict, status_slot) -> requests.Response | None:
    """Run authorize on a worker thread; poll Redis job state for live status."""
    thread, holder, job_id = _start_authorize_worker(payload)

    last_label = "Drafting letter of medical necessity…"
    _set_pipeline_status(status_slot, last_label)

    while thread.is_alive():
        state = poll_job_state(job_id)
        label = STATE_LABELS.get(state, last_label) if state else last_label
        if label != last_label:
            _set_pipeline_status(status_slot, label)
            last_label = label
        time.sleep(0.35)
    thread.join()

    st.session_state.pop("_authorize_worker", None)

    if "error" in holder:
        return None
    return holder.get("response")


def fetch_case_pdf(case_id: str) -> bytes | None:
    try:
        resp = requests.get(lmn_pdf_url(case_id), timeout=20)
        if resp.ok:
            return resp.content
    except requests.exceptions.RequestException:
        pass
    return None


def render_loading_video(*, frame_height: int = 300) -> None:
    """Chromeless looping video — no player controls (ambient loading only)."""
    if LOADING_VIDEO.is_file():
        try:
            encoded = base64.b64encode(LOADING_VIDEO.read_bytes()).decode("ascii")
            components.html(
                f"""
                <div class="an-loading-video-wrap">
                  <video autoplay loop muted playsinline disablePictureInPicture
                         controlsList="nodownload nofullscreen noremoteplayback">
                    <source src="data:video/mp4;base64,{encoded}" type="video/mp4">
                  </video>
                </div>
                <style>
                  .an-loading-video-wrap {{
                    width: 100%;
                    max-width: 640px;
                    margin: 0 auto;
                    border-radius: 14px;
                    overflow: hidden;
                    line-height: 0;
                    background: #0f172a;
                  }}
                  .an-loading-video-wrap video {{
                    width: 100%;
                    height: {frame_height}px;
                    object-fit: cover;
                    display: block;
                    pointer-events: none;
                  }}
                  video::-webkit-media-controls {{ display: none !important; }}
                  video::-webkit-media-controls-enclosure {{ display: none !important; }}
                </style>
                """,
                height=frame_height + 8,
                scrolling=False,
            )
            return
        except Exception:
            pass
    st.markdown(
        f"""
        <div class="an-loading-cinematic">
            <span>Drafting your letter of medical necessity…</span>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_loading_shell():
    st.markdown('<div class="an-loading-panel">', unsafe_allow_html=True)
    st.markdown('<div class="an-loading-ring"></div>', unsafe_allow_html=True)
    st.markdown(
        '<p class="an-loading-title">Preparing your Letter of Medical Necessity</p>'
        '<p class="an-loading-sub">Structural measures from your morphometry report are being incorporated with your clinical indication.</p>',
        unsafe_allow_html=True,
    )
    render_loading_video(frame_height=300)
    status_slot = st.empty()
    _set_pipeline_status(status_slot, "Starting…")
    st.markdown("</div>", unsafe_allow_html=True)
    return status_slot


def execute_pipeline(payload: dict) -> None:
    status_slot = render_loading_shell()
    response = staged_authorize(payload, status_slot)
    status_slot.empty()

    st.session_state["pipeline_running"] = False
    st.session_state["pending_payload"] = None
    st.session_state.pop("_authorize_worker", None)
    st.session_state["last_payload"] = payload

    if response is None:
        st.error("Unable to connect to AuthNeuro. Please confirm the service is running and try again.")
        st.rerun()
        return
    if response.status_code != 200:
        st.session_state["pipeline_error"] = _pipeline_error_message(response)
        st.rerun()
        return

    st.session_state.pop("pipeline_error", None)
    data = response.json()
    letter = data.get("generated_artifacts") or {}
    st.session_state["last_response"] = data
    st.session_state["letter_draft"] = letter.get("letter_body", "")
    _record_history(data, payload)
    st.rerun()


def _pipeline_error_message(response: requests.Response) -> str:
    detail = safe_error_detail(response)
    if response.status_code == 422:
        lowered = detail.lower()
        if any(
            token in lowered
            for token in ("stats", "morphometry", "freesurfer", "extract", "locate", "could not")
        ):
            return f"Could not read morphometry from the uploaded report. {detail}"
        if "confirm" in lowered:
            return detail
        return "Please complete patient information and attach a valid morphometry report."
    if response.status_code == 502:
        return f"Letter could not be drafted. {detail}"
    if response.status_code == 503:
        return "Service temporarily unavailable. Please try again shortly."
    return f"Request failed ({response.status_code}). Please try again."


def _show_error(response: requests.Response) -> None:
    st.error(_pipeline_error_message(response))


def _stats_source_filename() -> str:
    subject_id = (st.session_state.get("intake_subject") or "").strip()
    loaded = _get_uploaded_stats_file()
    if loaded is not None:
        return _normalize_stats_display_name(loaded.name, subject_id)
    saved = st.session_state.get("stats_upload_filename")
    if saved:
        return _normalize_stats_display_name(str(saved), subject_id)
    stats_path = st.session_state.get("freesurfer_stats_path") or ""
    if stats_path:
        return _normalize_stats_display_name(Path(stats_path).name, subject_id)
    return "aseg.stats"


def render_metrics_context_line(metrics: dict | None) -> None:
    """Clarify which structure row was read from the morphometry report."""
    if not metrics:
        return
    structure = html.escape(_format_structure(metrics.get("target_structure", "")))
    target = html.escape((st.session_state.get("intake_structure") or "left hippocampus").strip())
    source = html.escape(_stats_source_filename())
    st.markdown(
        f'<p class="an-metrics-context">Measures shown for <strong>{structure}</strong> '
        f'(target structure: <em>{target}</em>) · from morphometry report '
        f"<code>{source}</code></p>",
        unsafe_allow_html=True,
    )


def _clinical_imaging_number_conflicts(clinical_text: str, metrics: dict) -> list[str]:
    """Flag dictation imaging numbers that differ from parsed .stats KPIs."""
    warnings: list[str] = []
    thinning = metrics.get("measured_cortical_thinning_mm")
    volume_loss = metrics.get("structural_volume_loss_pct")
    if not clinical_text:
        return warnings

    for match in re.finditer(r"(\d+\.\d+)\s*mm", clinical_text, re.I):
        spoken = float(match.group(1))
        if isinstance(thinning, (int, float)) and abs(spoken - thinning) > 0.05:
            warnings.append(
                f"Your note references **{spoken:.2f} mm** cortical thinning; "
                f"the letter will document **{thinning:.2f} mm** from the morphometry report."
            )
            break

    for match in re.finditer(r"(\d+\.?\d*)\s*%", clinical_text):
        spoken = float(match.group(1))
        if isinstance(volume_loss, (int, float)) and abs(spoken - volume_loss) > 1.0:
            warnings.append(
                f"Your note references **{spoken:.1f}%** volume loss; "
                f"the letter will document **{volume_loss:.1f}%** from the morphometry report."
            )
            break

    return warnings


def render_letter_metrics_confirmation() -> bool:
    """
    Pre-generate panel: show authoritative KPIs and require explicit confirmation.
    Returns True when the user may run the pipeline.
    """
    metrics = st.session_state.get("preview_metrics")
    if not metrics:
        st.error(
            "Structural measures are not available. Attach a valid FreeSurfer morphometry report "
            "and confirm the summary above before drafting the letter."
        )
        return False

    structure = html.escape(_format_structure(metrics.get("target_structure", "")))
    target = html.escape((st.session_state.get("intake_structure") or "left hippocampus").strip())
    thinning = metrics.get("measured_cortical_thinning_mm")
    volume_loss = metrics.get("structural_volume_loss_pct")
    stats_name = html.escape(_stats_source_filename())
    thinning_s = f"{thinning:.2f} mm" if isinstance(thinning, (int, float)) else "—"
    volume_s = f"{volume_loss:.1f}%" if isinstance(volume_loss, (int, float)) else "—"

    st.markdown(
        f"""
        <div class="an-letter-confirm">
            <h4>Imaging values for the letter</h4>
            <p>The Letter of Medical Necessity will document <b>only</b> the measures below for
            <strong>{structure}</strong> (target: <em>{target}</em>) from
            <code>{stats_name}</code>. Values in your clinical note will not override these figures.</p>
            <ul>
                <li><b>Anatomic region:</b> {structure}</li>
                <li><b>Cortical thinning:</b> {thinning_s}</li>
                <li><b>Structural volume loss:</b> {volume_s}</li>
            </ul>
        </div>
        """,
        unsafe_allow_html=True,
    )

    clinical = (st.session_state.get("clinical_indication") or "").strip()
    for warning in _clinical_imaging_number_conflicts(clinical, metrics):
        st.warning(warning)

    st.checkbox(
        "I attest that these imaging values are correct for inclusion in the Letter of Medical Necessity",
        key="confirm_letter_metrics",
    )
    return bool(st.session_state.get("confirm_letter_metrics"))


def _record_history(data: dict, payload: dict) -> None:
    metrics = data.get("extracted_medical_necessity_metrics", {})
    st.session_state["case_history"].append(
        {
            "subject_id": payload["subject_id"],
            "case_id": data.get("case_id", "N/A"),
            "threshold_met": bool(metrics.get("insurance_threshold_met")),
            "timestamp": datetime.now().strftime("%H:%M"),
        }
    )
    st.session_state["case_history"] = st.session_state["case_history"][-5:]


def _carrier_slug(display_name: str) -> str:
    for label, slug in CARRIER_CHOICES:
        if label == display_name:
            return slug
    return CARRIER_CHOICES[0][1]


def render_header(*, stats_ready: bool = False) -> None:
    health = check_backend_health()
    if health == "ok":
        status = "Ready" if stats_ready else "Awaiting report"
        dot_class = "ready" if stats_ready else "limited"
    elif health == "redis_down":
        status = "Limited"
        dot_class = "limited"
    else:
        status = "Offline"
        dot_class = "offline"

    st.markdown(
        f"""
        <div class="an-header">
            <div class="an-header-brand">
                <div class="an-logo-wrap">
                    <svg viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg">
                        <path d="M16 4C10 4 6 9 6 14c0 4 2 7 5 9v5h10v-5c3-2 5-5 5-9 0-5-4-10-10-10z"
                              stroke="#10B981" stroke-width="1.5" fill="rgba(16,185,129,0.15)"/>
                        <path d="M12 14c0-2 1.8-3.5 4-3.5s4 1.5 4 3.5"
                              stroke="#34d399" stroke-width="1.2" stroke-linecap="round"/>
                        <circle cx="13" cy="13" r="1" fill="#10B981"/>
                        <circle cx="19" cy="13" r="1" fill="#10B981"/>
                    </svg>
                </div>
                <div>
                    <h1>AuthNeuro</h1>
                    <p>Letters of Medical Necessity for prior authorization — grounded in structural neuroimaging and your clinical documentation.</p>
                </div>
            </div>
            <span class="an-status-pill">
                <span class="an-status-dot {dot_class}"></span>
                {html.escape(status)}
            </span>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _queue_pipeline(payload: dict) -> None:
    """Start (or resume) a single in-flight authorization job."""
    payload = dict(payload)
    payload["job_id"] = uuid.uuid4().hex
    st.session_state["pending_payload"] = payload
    st.session_state["pipeline_running"] = True
    st.session_state.pop("pipeline_error", None)
    st.session_state.pop("_authorize_worker", None)


def _imaging_upload_widget_key() -> str:
    return f"{FREESURFER_UPLOAD_KEY}_{st.session_state.get('imaging_upload_reset', 0)}"


def _get_uploaded_stats_file():
    return st.session_state.get(_imaging_upload_widget_key())


def _clear_imaging_upload() -> None:
    """Reset the imaging upload widget and clear derived metrics / letter state."""
    st.session_state["imaging_upload_reset"] = st.session_state.get("imaging_upload_reset", 0) + 1
    for key in (
        "preview_metrics",
        "freesurfer_stats_path",
        "stats_upload_filename",
        "_stats_fp",
        "_metrics_fp",
        "metrics_source",
        "confirm_letter_metrics",
        "last_response",
        "last_payload",
        "letter_draft",
        "pending_payload",
        "pipeline_running",
    ):
        st.session_state.pop(key, None)
    st.session_state.pop("_authorize_worker", None)


def _force_reparse_imaging() -> None:
    """Re-run clabtoolkit extraction on the current .stats file (e.g. after ROI change)."""
    st.session_state.pop("_metrics_fp", None)
    st.session_state.pop("preview_metrics", None)
    st.session_state["confirm_letter_metrics"] = False


def render_imaging_action_buttons(*, key_prefix: str = "main") -> str | None:
    """Replace / re-parse controls. Returns replace | reparse | None."""
    loaded = _get_uploaded_stats_file()
    stats_path = st.session_state.get("freesurfer_stats_path")
    if loaded is None and not (stats_path and Path(stats_path).is_file()):
        return None

    c1, c2, c3 = st.columns([2.2, 1, 1.2])
    with c1:
        st.caption(f"**Morphometry report:** `{_stats_source_filename()}`")
    with c2:
        if st.button(
            "Re-extract measures",
            use_container_width=True,
            key=f"{key_prefix}_reparse_imaging",
            help="Recalculate measures after changing the anatomic region.",
        ):
            return "reparse"
    with c3:
        if st.button(
            "Replace report",
            use_container_width=True,
            key=f"{key_prefix}_replace_imaging",
            help="Remove the current file and attach a different morphometry report.",
        ):
            return "replace"
    return None


def render_imaging_uploader(*, location: str = "main") -> object | None:
    """Required FreeSurfer .stats uploader."""
    if location == "main":
        st.markdown(
            """
            <div class="an-upload-hero">
                <div class="an-step-rail">
                    <span class="an-step-pill active">Step 1 · Attach report</span>
                    <span class="an-step-pill">Step 2 · Patient &amp; indication</span>
                    <span class="an-step-pill">Step 3 · Draft LMN</span>
                </div>
                <h3>Attach morphometry report</h3>
                <p>Upload the patient's FreeSurfer <code>.stats</code> export from <code>recon-all</code>
                (e.g. <code>aseg.stats</code>). Structural measures will populate automatically.</p>
            </div>
            """,
            unsafe_allow_html=True,
        )
    return st.file_uploader(
        IMAGING_UPLOAD_LABEL,
        type=IMAGING_UPLOAD_TYPES,
        key=_imaging_upload_widget_key(),
        help=IMAGING_UPLOAD_HELP,
        label_visibility="visible" if location == "sidebar" else "collapsed",
    )


def render_stats_upload_landing() -> None:
    """Gate the workspace until a .stats file is uploaded."""
    render_value_proposition_banner()
    st.info(
        "Attach the patient's FreeSurfer morphometry report (`.stats`) to begin — "
        "typically `aseg.stats` from the subject `stats` folder after `recon-all`."
    )
    render_imaging_uploader(location="main")
    with st.expander("Which morphometry file should I attach?", expanded=True):
        st.markdown(STATS_FORMAT_GUIDE)
    st.markdown("##### Structural neuroimaging summary")
    st.markdown('<div class="an-metrics-preview-wrap">', unsafe_allow_html=True)
    render_diagnostic_framework_badge()
    render_metrics_placeholder_skeleton()
    st.markdown("</div>", unsafe_allow_html=True)


def render_sidebar_extras(*, stats_ready: bool) -> None:
    with st.sidebar:
        st.markdown("### Case workflow")
        if stats_ready:
            st.markdown(
                '<p class="an-sidebar-step">✅ <b>Morphometry attached.</b><br/>'
                "Complete patient information and clinical indication in the main workspace.</p>",
                unsafe_allow_html=True,
            )
            loaded = _get_uploaded_stats_file()
            if loaded is not None:
                st.caption(f"Report: **{_stats_source_filename()}**")
            elif _stats_session_ready():
                st.caption(f"Report: **{_stats_source_filename()}**")
            sidebar_action = render_imaging_action_buttons(key_prefix="sidebar")
            if sidebar_action == "replace":
                _clear_imaging_upload()
                st.rerun()
            if sidebar_action == "reparse":
                _force_reparse_imaging()
                st.rerun()
        else:
            st.markdown(
                '<p class="an-sidebar-step"><b>First step:</b> Attach the patient\'s FreeSurfer '
                "morphometry report (`.stats`) in the <b>main window</b> before continuing.</p>",
                unsafe_allow_html=True,
            )
            st.markdown(
                '<span class="an-step-pill active">① Report</span> '
                '<span class="an-step-pill">② Chart</span> '
                '<span class="an-step-pill">③ LMN</span>',
                unsafe_allow_html=True,
            )

        history = st.session_state.get("case_history", [])
        if history:
            st.markdown("### Recent cases")
            for entry in reversed(history):
                dot = "●" if entry["threshold_met"] else "○"
                st.caption(f"{dot} {entry['subject_id']} · {entry['timestamp']}")

        running = bool(st.session_state.get("pipeline_running"))
        if running:
            st.caption("Letter preparation in progress…")


def _dictation_recording_key() -> str:
    return f"intake_recording_{st.session_state.get('dictation_reset', 0)}"


def _get_active_recording():
    return st.session_state.get(_dictation_recording_key())


def _apply_pending_transcription() -> None:
    """Run transcription before widgets mount so clinical_indication can be updated."""
    if not st.session_state.pop("run_transcription", False):
        return

    recording = _get_active_recording()
    if recording is None:
        st.session_state["_transcription_notice"] = "Record your note first, then select Transcribe."
        return

    with st.spinner("Transcribing clinical note…"):
        transcribed = transcribe_audio(
            "dictation.wav",
            recording.getvalue(),
            recording.type or "audio/wav",
        )
    if transcribed:
        st.session_state["clinical_indication"] = transcribed
        st.session_state["_transcription_notice"] = "Transcription added — please review and edit as needed."
    else:
        st.session_state["_transcription_notice"] = "Transcription unavailable. Please record again or type your note."


def _reset_dictation(*, clear_text: bool = True) -> None:
    st.session_state["dictation_reset"] = st.session_state.get("dictation_reset", 0) + 1
    if clear_text:
        st.session_state["clinical_indication"] = ""


def build_intake_payload(submitted: bool) -> dict | None:
    if not submitted:
        return None

    subject_id = st.session_state.get("intake_subject", "").strip()
    if not subject_id:
        st.warning("Please enter the patient MRN or study identifier.")
        return None

    clinical_indication = st.session_state.get("clinical_indication", "").strip()
    recording = _get_active_recording()

    if recording is not None and not clinical_indication:
        with st.spinner("Transcribing clinical note…"):
            transcribed = transcribe_audio(
                "dictation.wav",
                recording.getvalue(),
                recording.type or "audio/wav",
            )
        if transcribed:
            clinical_indication = transcribed

    if not clinical_indication:
        st.warning("Please provide a clinical indication for this authorization request.")
        return None

    stats_path = st.session_state.get("freesurfer_stats_path")
    if not stats_path:
        st.warning(
            "Attach the patient's FreeSurfer morphometry report before continuing."
        )
        return None

    metrics = st.session_state.get("preview_metrics")
    if not metrics:
        st.error(
            "Structural measures are unavailable. Re-attach a valid morphometry report "
            "and confirm the summary displays before drafting."
        )
        return None

    current_slug = _target_structure_slug()
    metrics_slug = _normalize_structure_slug(metrics.get("target_structure", ""))
    if metrics_slug != current_slug:
        st.error(
            "The anatomic region does not match the displayed measures. "
            "Wait for extraction to finish or click **Re-extract measures**."
        )
        return None

    if not st.session_state.get("confirm_letter_metrics"):
        st.warning(
            "Please attest to the imaging values above before drafting the letter."
        )
        return None

    carrier_display = st.session_state.get("intake_carrier", CARRIER_DISPLAY[0])

    return {
        "subject_id": subject_id,
        "clinical_indication": clinical_indication,
        "insurance_carrier_target": _carrier_slug(carrier_display),
        "target_structure": _target_structure_slug(),
        "freesurfer_stats_path": stats_path,
    }


def render_intake_hero_and_patient_fields() -> None:
    """Patient identifiers — must render before auto metrics resolution."""
    st.markdown('<div class="an-intake-wrap">', unsafe_allow_html=True)
    st.markdown(
        f"""
        <div class="an-hero">
            <h2>Prior authorization request</h2>
            <p>Document the clinical indication below. Structural measures from your attached
            morphometry report will be incorporated into the Letter of Medical Necessity.</p>
            <div class="an-steps">
                <span class="an-step" style="opacity:0.55">1 · Report attached</span>
                <span class="an-step">2 · Patient &amp; payer</span>
                <span class="an-step">3 · Clinical indication</span>
                <span class="an-step">4 · Draft LMN</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    row1, row2 = st.columns(2)
    with row1:
        st.text_input(
            "MRN / Patient identifier",
            placeholder="e.g. MRN-10482",
            key="intake_subject",
        )
    with row2:
        st.selectbox("Payer / Insurance carrier", CARRIER_DISPLAY, key="intake_carrier")

    _coerce_target_structure()
    st.selectbox(
        "Target structure",
        TARGET_STRUCTURE_OPTIONS,
        key="intake_structure",
        help="Anatomic region for morphometric analysis (from the attached report).",
    )


def render_intake_clinical_section() -> str | None:
    """Dictation + generate. Returns action: submit | transcribe | rerecord | clear."""
    st.markdown("##### Clinical indication")
    st.caption(
        "Document seizure history, antiepileptic trials, functional impact, and the rationale for authorization. "
        "Quantitative imaging values are taken from the attached morphometry report."
    )
    st.caption("Record your note, select **Transcribe**, or type directly. Use **Clear note** to start over.")

    recording = st.audio_input(
        "Record clinical note",
        key=_dictation_recording_key(),
        label_visibility="collapsed",
    )
    if recording is not None:
        st.caption("Recording captured — transcribe to populate the note, or record again.")

    t1, t2, t3 = st.columns(3)
    with t1:
        transcribe = st.button("Transcribe", use_container_width=True, key="btn_transcribe")
    with t2:
        rerecord = st.button("Re-record", use_container_width=True, key="btn_rerecord")
    with t3:
        clear_text = st.button("Clear note", use_container_width=True, key="btn_clear_clinical")

    st.text_area(
        "Clinical indication",
        height=110,
        placeholder="e.g. Refractory left temporal lobe epilepsy despite adequate trials of levetiracetam and lamotrigine…",
        key="clinical_indication",
        label_visibility="collapsed",
    )

    notice = st.session_state.pop("_transcription_notice", None)
    if notice:
        st.success(notice)

    can_generate = render_letter_metrics_confirmation()

    st.markdown('<div class="an-primary-run">', unsafe_allow_html=True)
    running = st.session_state.get("pipeline_running", False)
    submitted = st.button(
        "Draft Letter of Medical Necessity",
        type="primary",
        use_container_width=True,
        disabled=running or not can_generate,
        key="primary_run_pipeline",
    )
    st.markdown("</div>", unsafe_allow_html=True)

    if running:
        st.caption("Preparing your letter — typically less than one minute.")
    elif not can_generate:
        st.caption("Attest to the imaging values above to enable drafting.")

    st.markdown("</div>", unsafe_allow_html=True)

    if transcribe:
        return "transcribe"
    if rerecord:
        return "rerecord"
    if clear_text:
        return "clear"
    if submitted:
        return "submit"
    return None


def _format_structure(name: str) -> str:
    if not name:
        return "—"
    return re.sub(r"[_-]+", " ", str(name)).strip().title()


def render_threshold_banner(metrics: dict) -> None:
    threshold_met = bool(metrics.get("insurance_threshold_met"))
    if threshold_met:
        st.markdown(
            '<div class="an-threshold-ok">✅ Structural measures meet typical payer thresholds — '
            "standard medical-necessity language applies.</div>",
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            '<div class="an-threshold-warn">⚠️ Structural measures are below typical payer thresholds — '
            "the letter will emphasize clinical correlation and individual review.</div>",
            unsafe_allow_html=True,
        )


def render_metrics_kpi_row(metrics: dict, *, section_title: str | None = None) -> None:
    if section_title:
        st.markdown(
            f'<p class="an-section-title">{html.escape(section_title)}</p>',
            unsafe_allow_html=True,
        )
    render_threshold_banner(metrics)
    structure = metrics.get("target_structure", "—")
    thinning = metrics.get("measured_cortical_thinning_mm")
    volume_loss = metrics.get("structural_volume_loss_pct")
    c1, c2, c3 = st.columns(3)
    with c1:
        st.metric("Anatomic region", _format_structure(structure))
    with c2:
        st.metric(
            "Cortical thinning",
            f"{thinning:.2f} mm" if isinstance(thinning, (int, float)) else "—",
        )
    with c3:
        st.metric(
            "Volume loss",
            f"{volume_loss:.1f}%" if isinstance(volume_loss, (int, float)) else "—",
        )


def render_metrics_placeholder_skeleton() -> None:
    placeholder = "Attach a morphometry report to preview structural measures"
    st.markdown(
        f'<div class="an-threshold-placeholder">{html.escape(placeholder)}</div>',
        unsafe_allow_html=True,
    )
    st.markdown('<div class="an-metric-skeleton">', unsafe_allow_html=True)
    c1, c2, c3 = st.columns(3)
    with c1:
        st.metric("Anatomic region", "—")
    with c2:
        st.metric("Cortical thinning", "—")
    with c3:
        st.metric("Volume loss", "—")
    st.markdown("</div>", unsafe_allow_html=True)


def render_live_metrics_preview() -> None:
    if not _stats_session_ready():
        return

    action = render_imaging_action_buttons(key_prefix="main")
    if action == "replace":
        _clear_imaging_upload()
        st.rerun()
    if action == "reparse":
        _force_reparse_imaging()
        st.rerun()

    metrics = st.session_state.get("preview_metrics")

    st.markdown('<div class="an-metrics-preview-wrap">', unsafe_allow_html=True)
    render_diagnostic_framework_badge()
    st.markdown("##### Structural neuroimaging summary")

    if not metrics:
        st.warning(
            "Unable to extract measures from this report. "
            "Select **Replace report** or review the file format guide."
        )
        render_metrics_placeholder_skeleton()
        st.markdown("</div>", unsafe_allow_html=True)
        return

    render_metrics_context_line(metrics)
    render_metrics_kpi_row(metrics, section_title=None)
    st.markdown("</div>", unsafe_allow_html=True)


def _display_case_ref(case_id: str) -> str:
    if re.fullmatch(r"AUTH-\d{4}-[A-F0-9]{4}", case_id, re.IGNORECASE):
        return case_id.upper()
    digest = re.sub(r"[^a-f0-9]", "", case_id.lower())[:4].upper() or "0000"
    return f"AUTH-{datetime.now().year}-{digest}"


def render_diagnostic_panel(data: dict) -> None:
    metrics = data.get("extracted_medical_necessity_metrics", {})
    meta = data.get("patient_metadata", {})
    case_id = data.get("case_id", "N/A")
    case_ref = _display_case_ref(case_id)
    carrier = data.get("insurance_carrier_target", "—")
    for label, slug in CARRIER_CHOICES:
        if slug == carrier:
            carrier = label
            break

    st.markdown(
        f'<p class="an-section-title">Case summary · {html.escape(case_ref)}</p>',
        unsafe_allow_html=True,
    )

    entered_note = (st.session_state.get("last_payload") or {}).get("clinical_indication")
    indication = (entered_note or meta.get("clinical_indication") or "").strip()
    if indication:
        st.caption(f"**Clinical indication (as documented):** {indication}")

    render_diagnostic_framework_badge()
    render_metrics_context_line(metrics)
    render_metrics_kpi_row(metrics)

    st.caption(f"**Payer:** {carrier}")


def fetch_observability_status() -> dict:
    try:
        resp = requests.get(OBSERVABILITY_URL, timeout=3)
        if resp.ok:
            return resp.json()
    except requests.exceptions.RequestException:
        pass
    return {"sentry_configured": False, "arize_initialized": False, "sentry_status": "unreachable"}


def _arize_observability_line(trace_status: str | None) -> tuple[str, str, str]:
    status = (trace_status or "").lower()
    if status == "logged":
        return (
            "🟢 LOGGED &amp; AUDITED (Verifying LLM prompt alignment)",
            "an-log-status",
            "",
        )
    if status == "stubbed_pending_credentials":
        return (
            "🟡 STUBBED (Arize SDK bound — pending full credentials)",
            "an-log-status-warn",
            "",
        )
    if status == "failed":
        return ("🔴 TRACE FAILED", "an-log-status-warn", "Span export error — check Arize keys")
    if status.startswith("skipped"):
        return (
            "🟢 CACHE SHORT-CIRCUIT (trace skipped — cache layer served response)",
            "an-log-status",
            "",
        )
    return ("🟡 PENDING", "an-log-status-warn", "Awaiting pipeline trace emission")


def _cache_engine_state(telemetry: dict) -> tuple[str, str, bool]:
    """Returns (title, note, is_emerald_hit) for the cache engine card."""
    latency = telemetry.get("processing_latency_ms")
    pipeline = telemetry.get("pipeline_source", "")
    similarity = telemetry.get("langcache_similarity")

    if isinstance(latency, (int, float)) and latency < 10:
        return (
            "⚡ REDIS LANGCACHE SEMANTIC HIT!",
            "Served from vector similarity cache; $0 incurred in LLM token overhead.",
            True,
        )
    if pipeline == "redis_exact":
        return (
            "⚡ REDIS EXACT CACHE HIT",
            f"Identical subject+carrier key returned in {latency}ms — full pipeline skipped.",
            False,
        )
    if pipeline == "langcache_semantic":
        sim_note = f" (similarity {similarity:.4f})" if similarity is not None else ""
        return (
            "🧠 LANGCACHE SEMANTIC HIT",
            f"Vector similarity match{sim_note}; Claude synthesis bypassed.",
            False,
        )
    return (
        "🔥 COLD PATH — LIVE INFERENCE",
        "Full clabtoolkit → LangCache miss → Claude LMN synthesis executed.",
        False,
    )


def render_telemetry_audit_tab(telemetry: dict, case_id: str) -> None:
    """System Telemetry & Audit Trails — enterprise observability dashboard."""
    obs = fetch_observability_status()
    arize_line, arize_class, arize_detail = _arize_observability_line(telemetry.get("arize_trace_status"))
    sentry_active = obs.get("sentry_configured", False)
    sentry_label = (
        "🟢 ACTIVE (Monitoring runtime exception states)"
        if sentry_active
        else "🟡 NOT CONFIGURED"
    )
    sentry_class = "an-log-status" if sentry_active else "an-log-status-warn"
    sentry_detail = "" if sentry_active else "Add SENTRY_DSN to backend/.env"

    st.markdown(
        f'<p class="an-section-title">System Telemetry &amp; Audit Trails · Case {html.escape(case_id)}</p>',
        unsafe_allow_html=True,
    )

    # Top-line reliability metrics
    k1, k2, k3, k4 = st.columns(4)
    latency = telemetry.get("processing_latency_ms")
    score = telemetry.get("llm_confidence_score")
    pipeline = telemetry.get("pipeline_source", "—")
    with k1:
        st.metric(
            "Pipeline Source",
            PIPELINE_LABELS.get(pipeline, str(pipeline)),
        )
    with k2:
        st.metric(
            "LLM Confidence",
            f"{float(score) * 100:.1f}%" if score is not None else "—",
        )
    with k3:
        sim = telemetry.get("langcache_similarity")
        st.metric(
            "LangCache Similarity",
            f"{sim:.4f}" if sim is not None else "—",
        )
    with k4:
        mail = telemetry.get("agentmail_status", "—")
        st.metric("AgentMail Outbox", str(mail).replace("_", " ").title())

    st.markdown("---")

    # 1. Observability logs
    with st.expander("📡 Observability Logs", expanded=True):
        st.markdown(
            f"""
            <div class="an-tel-card" style="padding:0.5rem 0.25rem;border:none;background:transparent;">
                <div class="an-log-row">
                    <span class="an-log-label">Arize AX Tracing Layer</span>
                    <span class="{arize_class}">{arize_line}</span>
                </div>
                {"<div style='color:" + MUTED + ";font-size:0.82rem;padding:0 0 0.55rem 0;'>" + arize_detail + "</div>" if arize_detail else ""}
                <div class="an-log-row">
                    <span class="an-log-label">Sentry Diagnostics</span>
                    <span class="{sentry_class}">{sentry_label}</span>
                </div>
                {"<div style='color:" + MUTED + ";font-size:0.82rem;padding:0.25rem 0 0;'>" + sentry_detail + "</div>" if sentry_detail else ""}
            </div>
            """,
            unsafe_allow_html=True,
        )
        if obs.get("arize_initialized"):
            st.caption("Arize OpenTelemetry exporter bound at process startup.")
        trace_raw = telemetry.get("arize_trace_status", "—")
        st.caption(f"Raw trace status: `{trace_raw}`")

    # 2. Performance optimization cards
    st.markdown('<p class="an-section-title">Performance Optimization</p>', unsafe_allow_html=True)
    perf_left, perf_right = st.columns(2)

    with perf_left:
        st.markdown(
            f"""
            <div class="an-tel-card">
                <h5>Processing Latency</h5>
                <div class="value">{latency if latency is not None else "—"} ms</div>
                <div class="sub">End-to-end authorize pipeline wall-clock time</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    cache_title, cache_note, cache_emerald = _cache_engine_state(telemetry)
    cache_class = "an-cache-hit" if cache_emerald else "an-cache-neutral"
    with perf_right:
        st.markdown(
            f"""
            <div class="an-tel-card">
                <h5>Cache Engine State</h5>
                <div class="{cache_class}">
                    {html.escape(cache_title)}
                    <div class="note">{html.escape(cache_note)}</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    # Structured audit table
    st.markdown('<p class="an-section-title">Compliance Audit Record</p>', unsafe_allow_html=True)
    audit_rows = [
        ("Case ID", case_id),
        ("Pipeline Source", PIPELINE_LABELS.get(pipeline, str(pipeline))),
        ("Processing Latency", f"{latency} ms" if latency is not None else "—"),
        ("Arize Trace", telemetry.get("arize_trace_status", "—")),
        ("AgentMail Status", telemetry.get("agentmail_status", "—")),
        ("Outbox Recipient", telemetry.get("agentmail_recipient") or "—"),
        ("PDF Attachment", telemetry.get("agentmail_attachment") or "—"),
        ("LangCache Similarity", f"{telemetry['langcache_similarity']:.4f}" if telemetry.get("langcache_similarity") is not None else "—"),
    ]
    table_lines = ["| Field | Value |", "| --- | --- |"]
    table_lines.extend(f"| {html.escape(str(k))} | {html.escape(str(v))} |" for k, v in audit_rows)
    st.markdown("\n".join(table_lines))

    st.markdown("**Sponsor stack activation**")
    stack_rows = [
        ("Redis exact cache", pipeline == "redis_exact"),
        ("clabtoolkit metrics", pipeline != "redis_exact"),
        ("LangCache semantic search", pipeline == "langcache_semantic"),
        ("Claude LMN synthesis", pipeline in ("claude_live", "placeholder")),
        ("Arize AX tracing", bool(telemetry.get("arize_trace_status"))),
        ("ReportLab PDF generation", bool(telemetry.get("agentmail_attachment"))),
        ("AgentMail programmable outbox", telemetry.get("agentmail_status") == "dispatched"),
    ]
    for name, active in stack_rows:
        icon = "✅" if active else "○"
        st.write(f"{icon} {name}")


def render_agentmail_outbox_card(telemetry: dict, case_id: str) -> None:
    """Surgeon-visible AgentMail status — email fires automatically after letter generation."""
    status = telemetry.get("agentmail_status") or "unknown"
    recipient = telemetry.get("agentmail_recipient") or "—"
    attachment = telemetry.get("agentmail_attachment") or "—"

    messages = {
        "dispatched": (
            "✅ Submitted to payer outbox",
            f"Your letter PDF was emailed to <b>{html.escape(str(recipient))}</b> via AgentMail.",
            "an-threshold-ok",
        ),
        "skipped_cached_response": (
            "📦 Loaded from saved copy",
            "This case was served from cache — email was not sent again. "
            "Use <b>New case</b> below if you need a fresh letter and outbox submission.",
            "an-threshold-warn",
        ),
        "skipped_not_configured": (
            "📭 Email not configured",
            "AgentMail keys are missing in backend .env. Download the PDF to submit manually.",
            "an-threshold-warn",
        ),
        "skipped_placeholder": (
            "⏭️ Draft only",
            "Letter is a placeholder — no email was sent.",
            "an-threshold-warn",
        ),
        "failed": (
            "❌ Email delivery failed",
            f"AgentMail could not deliver to {html.escape(str(recipient))}. "
            "Download the PDF and submit manually.",
            "an-threshold-warn",
        ),
    }
    title, detail, css_class = messages.get(
        status,
        ("Email status unknown", f"Status: {status}", "an-threshold-warn"),
    )

    st.markdown(
        f'<div class="{css_class}" style="margin-bottom:0.85rem;">'
        f"<b>{html.escape(title)}</b><br>"
        f'<span style="font-weight:500;font-size:0.88rem;">{detail}</span>'
        f"</div>",
        unsafe_allow_html=True,
    )
    if status == "dispatched":
        st.caption(f"Attachment: `{attachment}` · Case `{case_id}`")
    elif status != "skipped_cached_response":
        st.caption("A copy is routed to the authorization workflow when a new letter is drafted.")


def render_synthesis_panel(data: dict) -> None:
    telemetry = data.get("compliance_telemetry", {})
    letter = data.get("generated_artifacts", {})
    case_id = data.get("case_id", "case")
    pdf_bytes = fetch_case_pdf(case_id)

    st.markdown('<p class="an-section-title">Letter of Medical Necessity</p>', unsafe_allow_html=True)

    tab_letter, tab_audit = st.tabs(["Draft for review", "Technical details"])

    with tab_letter:
        render_agentmail_outbox_card(telemetry, case_id)

        st.text_input(
            "Subject line",
            value=letter.get("letter_subject", ""),
            disabled=True,
        )

        letter_col, export_col = st.columns([4, 1], vertical_alignment="top")
        with letter_col:
            st.caption("Submitted to payer outbox — review below and save to chart if needed")
            st.session_state["letter_draft"] = st.text_area(
                "Letter body",
                value=st.session_state.get("letter_draft") or letter.get("letter_body", ""),
                height=420,
                key="letter_editor",
                label_visibility="collapsed",
            )
        with export_col:
            st.markdown(
                f'<p style="color:{MUTED};font-size:0.72rem;font-weight:700;'
                f'text-transform:uppercase;letter-spacing:0.06em;margin:0 0 0.5rem;">Chart copy</p>',
                unsafe_allow_html=True,
            )
            if pdf_bytes:
                st.download_button(
                    "Download PDF",
                    data=pdf_bytes,
                    file_name=f"AuthNeuro_LMN_{case_id}.pdf",
                    mime="application/pdf",
                    use_container_width=True,
                    type="primary",
                    key="export_defensible_pdf",
                )
            else:
                st.button(
                    "PDF preparing…",
                    disabled=True,
                    use_container_width=True,
                    key="export_pdf_na",
                )
            st.download_button(
                "Download text",
                data=st.session_state.get("letter_draft", ""),
                file_name=f"{case_id}_appeal.txt",
                mime="text/plain",
                use_container_width=True,
                key="export_txt",
            )

        st.caption(
            "The letter is emailed to the payer outbox automatically when drafted. "
            "Download a PDF for the medical record; use **New case** to start another submission."
        )

    with tab_audit:
        render_telemetry_audit_tab(telemetry, case_id)


def render_empty_main() -> None:
    pass  # Hero copy lives inside the intake card


def _clear_case() -> None:
    st.session_state.pop("last_response", None)
    st.session_state.pop("last_payload", None)
    st.session_state["letter_draft"] = ""
    st.session_state["clinical_indication"] = ""
    st.session_state["dictation_reset"] = st.session_state.get("dictation_reset", 0) + 1
    _clear_imaging_upload()


def main() -> None:
    _init_session()
    _coerce_target_structure()
    inject_css()

    uploaded_file = _get_uploaded_stats_file()
    stats_ready = _stats_session_ready()

    render_sidebar_extras(stats_ready=stats_ready)
    render_header(stats_ready=stats_ready)

    if st.session_state.get("pipeline_running"):
        payload = st.session_state.get("pending_payload")
        if payload:
            execute_pipeline(payload)
        else:
            st.session_state["pipeline_running"] = False
            st.rerun()
        return

    if not stats_ready:
        render_stats_upload_landing()
        return

    sync_stats_metrics()

    has_results = bool(st.session_state.get("last_response"))

    if not has_results:
        pipeline_error = st.session_state.get("pipeline_error")
        if pipeline_error:
            st.error(pipeline_error)
        render_live_metrics_preview()
        render_intake_hero_and_patient_fields()
        _apply_pending_transcription()
        action = render_intake_clinical_section()
        if action == "transcribe":
            st.session_state["run_transcription"] = True
            st.rerun()
        elif action == "rerecord":
            _reset_dictation(clear_text=True)
            st.session_state["_transcription_notice"] = "Recorder reset — you may record a new clinical note."
            st.rerun()
        elif action == "clear":
            st.session_state["clinical_indication"] = ""
            st.rerun()
        elif action == "submit":
            payload = build_intake_payload(True)
            if payload:
                _queue_pipeline(payload)
                st.rerun()
        return

    sync_stats_metrics()
    data = st.session_state["last_response"]
    action = render_imaging_action_buttons(key_prefix="results")
    if action == "replace":
        _clear_imaging_upload()
        st.rerun()
    if action == "reparse":
        _force_reparse_imaging()
        st.rerun()
    render_diagnostic_panel(data)
    render_synthesis_panel(data)

    if st.button("New case", type="primary", use_container_width=False):
        _clear_case()
        st.rerun()


if __name__ == "__main__":
    main()
