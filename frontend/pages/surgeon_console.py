"""AuthNeuro — Surgeon's Console page (runs under the unified navigation shell)."""

import html
import os
import threading
import time
import uuid
from datetime import datetime

import requests
import streamlit as st

BASE_URL = os.environ.get("API_BASE_URL", "http://localhost:8000")
HEALTH_URL = f"{BASE_URL}/health"
AUTHORIZE_URL = f"{BASE_URL}/api/v1/authorize"


def job_state_url(job_id: str) -> str:
    return f"{BASE_URL}/api/v1/jobs/{job_id}/state"


CARRIER_OPTIONS = ["aetna", "cigna", "united", "bcbs", "humana", "Other (specify below)"]
GENDER_OPTIONS = ["Female", "Male", "Other", "Prefer not to say"]
URGENCY_LEVELS = ["Routine", "Urgent", "Stat"]

ACCENT = "#4f46e5"
ACCENT_2 = "#06b6d4"
GOOD = "#16a34a"
WARN = "#d97706"
BAD = "#dc2626"
MUTED = "#64748b"

URGENCY_STYLE = {
    "Routine": {"color": "#0ea5e9", "bg": "#eff6ff"},
    "Urgent": {"color": "#d97706", "bg": "#fff8e6"},
    "Stat": {"color": "#dc2626", "bg": "#fdecea"},
}

STAGES = ["Form", "Processing", "Results"]

if "dark_mode" not in st.session_state:
    st.session_state["dark_mode"] = False
if "case_history" not in st.session_state:
    st.session_state["case_history"] = []
if "stage" not in st.session_state:
    st.session_state["stage"] = "Form"
if "last_payload" not in st.session_state:
    st.session_state["last_payload"] = None
if "compare_responses" not in st.session_state:
    st.session_state["compare_responses"] = None


def palette() -> dict:
    if st.session_state["dark_mode"]:
        return {
            "page_bg": "#0b0f19",
            "card_bg": "#141a26",
            "card_border": "#232b3d",
            "text": "#e6edf3",
            "muted": "#8b96a8",
        }
    return {
        "page_bg": "#f5f6fb",
        "card_bg": "#ffffff",
        "card_border": "#e6e8f0",
        "text": "#1f2430",
        "muted": "#64748b",
    }


def inject_css() -> None:
    p = palette()
    st.markdown(
        f"""
        <style>
        .stApp {{ background-color: {p['page_bg']}; color: {p['text']}; }}
        [data-testid="stSidebarContent"] {{ background-color: {p['page_bg']}; }}
        [data-testid="stCaptionContainer"] {{ color: {p['muted']} !important; }}
        [data-testid="stCheckbox"] p, [data-testid="stToggle"] p {{ color: {p['text']} !important; }}
        .block-container {{ padding-top: 1.3rem; max-width: 1180px; }}

        .an-topbar {{
            background: linear-gradient(135deg, #4f46e5 0%, #06b6d4 100%);
            border-radius: 16px;
            padding: 1rem 1.5rem;
            margin-bottom: 1.3rem;
            display: flex;
            align-items: center;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 0.6rem;
            color: white;
            box-shadow: 0 6px 20px rgba(79, 70, 229, 0.25);
        }}
        .an-topbar-logo {{ font-size: 1.3rem; font-weight: 800; }}
        .an-topbar-sub {{ font-size: 0.85rem; opacity: 0.88; margin-left: 0.7rem; }}
        .an-badge {{
            background: rgba(255,255,255,0.16);
            border: 1px solid rgba(255,255,255,0.45);
            border-radius: 999px;
            padding: 0.28rem 0.8rem;
            font-size: 0.78rem;
            font-weight: 600;
            color: white;
            white-space: nowrap;
        }}

        .an-card {{
            background: {p['card_bg']};
            border: 1px solid {p['card_border']};
            border-radius: 12px;
            padding: 1.1rem 1.3rem;
            margin-bottom: 0.9rem;
            box-shadow: 0 1px 3px rgba(20, 20, 43, 0.04);
        }}
        .an-card h4 {{ margin-top: 0; color: {p['muted']}; font-size: 0.85rem; text-transform: uppercase;
                       letter-spacing: 0.04em; font-weight: 700; }}
        .an-card p {{ margin-bottom: 0; line-height: 1.6; color: {p['text']}; }}

        .an-grid {{
            display: grid;
            grid-template-columns: repeat(3, 1fr);
            gap: 0.7rem;
            margin-bottom: 1.2rem;
        }}
        @media (max-width: 700px) {{
            .an-grid {{ grid-template-columns: repeat(2, 1fr); }}
        }}
        .an-gridcell {{
            background: {p['card_bg']};
            border: 1px solid {p['card_border']};
            border-radius: 12px;
            padding: 0.8rem 1rem;
            box-shadow: 0 1px 3px rgba(20, 20, 43, 0.04);
            transition: box-shadow 0.15s ease, transform 0.15s ease;
        }}
        .an-gridcell:hover {{
            box-shadow: 0 4px 12px rgba(79, 70, 229, 0.12);
            transform: translateY(-1px);
        }}
        .an-gridcell .l {{ font-size: 0.72rem; color: #94a3b8; text-transform: uppercase;
                           letter-spacing: 0.04em; font-weight: 700; margin-bottom: 0.25rem; }}
        .an-gridcell .v {{ font-size: 0.95rem; font-weight: 700; color: {p['text']}; }}

        button[data-testid="stBaseButton-secondary"] {{
            border-radius: 10px;
            transition: all 0.15s ease;
        }}
        button[data-testid="stBaseButton-secondary"]:hover {{
            border-color: #4f46e5;
            color: #4f46e5;
            transform: translateY(-1px);
            box-shadow: 0 4px 10px rgba(79, 70, 229, 0.15);
        }}
        button[data-testid="stBaseButton-primary"] {{
            transition: all 0.15s ease;
        }}
        button[data-testid="stBaseButton-primary"]:hover {{
            transform: translateY(-1px);
            box-shadow: 0 4px 14px rgba(79, 70, 229, 0.3);
        }}
        button[data-testid^="stBaseButton"] {{ cursor: pointer; }}

        .an-stepper {{ display: flex; align-items: center; margin-bottom: 1.3rem; }}
        .an-stepnode {{ display: flex; flex-direction: column; align-items: center; flex: 0 0 auto; }}
        .an-stepnode .circle {{
            width: 32px; height: 32px; border-radius: 50%; display: flex; align-items: center;
            justify-content: center; font-weight: 700; font-size: 0.85rem; color: white;
        }}
        .an-stepnode .label {{ font-size: 0.75rem; margin-top: 0.3rem; color: {p['muted']}; font-weight: 600; }}
        .an-stepnode .label.active {{ color: {ACCENT}; }}
        .an-stepline {{ flex: 1 1 auto; height: 3px; margin: 0 0.5rem; border-radius: 2px; margin-bottom: 1.1rem; }}

        .an-riskcard {{
            border-radius: 14px;
            padding: 1.1rem 1.4rem;
            margin-bottom: 1rem;
            display: flex;
            align-items: center;
            gap: 0.9rem;
        }}
        .an-riskcard .icon {{ font-size: 1.8rem; }}
        .an-riskcard .label {{ font-size: 1.05rem; font-weight: 800; }}
        .an-riskcard .sub {{ font-size: 0.85rem; opacity: 0.85; }}

        .an-pill {{
            display: inline-block;
            padding: 0.22rem 0.75rem;
            border-radius: 999px;
            font-size: 0.78rem;
            font-weight: 700;
            letter-spacing: 0.02em;
            border: 1px solid currentColor;
        }}

        .an-meter-track {{
            background: {p['card_border']};
            border-radius: 999px;
            height: 12px;
            width: 100%;
            overflow: hidden;
        }}
        .an-meter-fill {{
            height: 100%;
            border-radius: 999px;
            background: linear-gradient(135deg, #4f46e5 0%, #06b6d4 100%);
        }}

        .an-history-row {{
            display: flex; justify-content: space-between; font-size: 0.78rem;
            padding: 0.35rem 0; border-bottom: 1px solid {p['card_border']};
            color: {p['text']};
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def check_backend_health() -> str:
    """Returns one of: 'ok', 'redis_down', 'unreachable'."""
    try:
        resp = requests.get(HEALTH_URL, timeout=3)
    except requests.exceptions.RequestException:
        return "unreachable"
    if not resp.ok:
        return "unreachable"
    try:
        payload = resp.json()
    except ValueError:
        return "unreachable"
    if payload.get("status") == "ok" and payload.get("redis") == "connected":
        return "ok"
    return "redis_down"


def poll_job_state(job_id: str, attempts: int = 2, delay: float = 0.4) -> str | None:
    """Live status check against GET /api/v1/jobs/{job_id}/state.

    Failures (backend down, job not yet registered) are silent — the caller
    falls back to whatever status label it last showed.
    """
    for _ in range(attempts):
        try:
            resp = requests.get(job_state_url(job_id), timeout=1.5)
            if resp.ok:
                return resp.json().get("state")
        except requests.exceptions.RequestException:
            return None
        time.sleep(delay)
    return None


STATE_LABELS = {
    "queued": "🔍 Queued...",
    "checking_cache": "📡 Checking cache...",
    "calling_llm": "🧠 Calling Claude...",
    "building_letter": "📝 Building letter...",
    "done": "✅ Finalizing...",
}


def render_topbar() -> None:
    status = check_backend_health()
    if status == "ok":
        badge = '<span class="an-badge">🟢 Connected</span>'
    elif status == "redis_down":
        badge = '<span class="an-badge">🟠 Redis Disconnected</span>'
    else:
        badge = '<span class="an-badge">🔴 Unreachable</span>'

    topbar_html = (
        '<div class="an-topbar">'
        '<div><span class="an-topbar-logo">🧠 AuthNeuro</span>'
        '<span class="an-topbar-sub">Surgeon\'s Console</span></div>'
        f"<div>{badge}</div>"
        "</div>"
    )
    st.markdown(topbar_html, unsafe_allow_html=True)


def render_stepper() -> None:
    stage = st.session_state["stage"]
    current_idx = STAGES.index(stage)
    nodes = []
    for i, name in enumerate(STAGES):
        if i < current_idx:
            circle_bg = GOOD
            icon = "✓"
        elif i == current_idx:
            circle_bg = ACCENT
            icon = str(i + 1)
        else:
            circle_bg = "#cbd5e1"
            icon = str(i + 1)
        label_class = "label active" if i == current_idx else "label"
        nodes.append(
            f'<div class="an-stepnode"><div class="circle" style="background:{circle_bg};">{icon}</div>'
            f'<div class="{label_class}">{name}</div></div>'
        )
        if i < len(STAGES) - 1:
            line_color = GOOD if i < current_idx else "#cbd5e1"
            nodes.append(f'<div class="an-stepline" style="background:{line_color};"></div>')
    st.markdown(f'<div class="an-stepper">{"".join(nodes)}</div>', unsafe_allow_html=True)


def render_sidebar() -> None:
    st.sidebar.markdown("### 🧠 AuthNeuro")
    st.sidebar.caption("AI-powered prior authorization for neuroimaging procedures.")

    st.sidebar.toggle("🌙 Dark Mode", key="dark_mode")

    st.sidebar.divider()
    st.sidebar.markdown("#### 🗂️ Case History")
    history = st.session_state["case_history"]
    if not history:
        st.sidebar.caption("No cases generated yet this session.")
    else:
        for entry in reversed(history[-5:]):
            risk_dot = "🔴" if entry["threshold_met"] else "🟢"
            st.sidebar.markdown(
                f'<div class="an-history-row"><span>{risk_dot} {entry["subject_id"]}</span>'
                f'<span>{entry["case_id"]}</span></div>',
                unsafe_allow_html=True,
            )
        st.sidebar.caption(f"Showing last {min(len(history), 5)} of {len(history)} cases.")

    st.sidebar.divider()
    st.sidebar.caption(
        "Every generated artifact is a draft requiring physician review and "
        "signature before payer submission."
    )


def safe_error_detail(response: requests.Response) -> str:
    try:
        return response.json().get("detail", "Unknown error")
    except ValueError:
        return "Unknown error"


def staged_call(payload: dict) -> requests.Response | None:
    """Fires the authorize request on a background thread while the main
    thread polls GET /api/v1/jobs/{job_id}/state for live progress — the
    status label updates in real time as the backend moves through its
    cache-check / LLM-call / letter-build stages."""
    job_id = uuid.uuid4().hex
    payload = {**payload, "job_id": job_id}
    status = st.empty()
    status.info(STATE_LABELS["queued"])

    holder: dict = {}

    def worker() -> None:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        try:
            holder["response"] = requests.post(AUTHORIZE_URL, json=payload, headers=headers, timeout=120)
        except requests.exceptions.RequestException as exc:
            holder["error"] = exc

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()

    last_label = STATE_LABELS["queued"]
    while thread.is_alive():
        state = poll_job_state(job_id, attempts=1, delay=0)
        label = STATE_LABELS.get(state, last_label)
        if label != last_label:
            status.info(label)
            last_label = label
        time.sleep(0.3)
    thread.join()

    status.empty()
    if "error" in holder:
        st.error(f"❌ Cannot reach backend at {BASE_URL}. Make sure the AuthNeuro backend is running.")
        return None
    return holder.get("response")


def submit_authorization(payload: dict) -> None:
    st.session_state["last_payload"] = payload
    st.session_state["stage"] = "Processing"

    response = staged_call(payload)
    if response is None:
        st.session_state["stage"] = "Form"
        return

    if response.status_code == 200:
        data = response.json()
        st.session_state["last_response"] = data
        st.session_state["last_patient_info"] = _patient_info_from_payload(payload)
        st.session_state["compare_responses"] = None
        _record_history(data, payload)
        st.session_state["stage"] = "Results"
        st.rerun()
    else:
        st.session_state["stage"] = "Form"
        _show_error(response)


def submit_compare(payload_a: dict, payload_b: dict) -> None:
    st.session_state["last_payload"] = payload_a
    st.session_state["stage"] = "Processing"

    resp_a = staged_call(payload_a)
    if resp_a is None or resp_a.status_code != 200:
        st.session_state["stage"] = "Form"
        if resp_a is not None:
            _show_error(resp_a)
        return

    resp_b = staged_call(payload_b)
    if resp_b is None or resp_b.status_code != 200:
        st.session_state["stage"] = "Form"
        if resp_b is not None:
            _show_error(resp_b)
        return

    data_a, data_b = resp_a.json(), resp_b.json()
    st.session_state["compare_responses"] = [
        (payload_a["insurance_carrier_target"], data_a),
        (payload_b["insurance_carrier_target"], data_b),
    ]
    st.session_state["last_response"] = data_a
    st.session_state["last_patient_info"] = _patient_info_from_payload(payload_a)
    _record_history(data_a, payload_a)
    _record_history(data_b, payload_b)
    st.session_state["stage"] = "Results"
    st.rerun()


def _show_error(response: requests.Response) -> None:
    if response.status_code == 422:
        st.error("❌ Invalid request — check all required fields are filled correctly.")
    elif response.status_code == 502:
        st.error(f"❌ LLM synthesis failed: {safe_error_detail(response)}")
    elif response.status_code == 500:
        st.error(f"❌ Pipeline failure: {safe_error_detail(response)}")
    elif response.status_code == 503:
        st.error("❌ Redis is unavailable — backend cache is down. Contact backend lead.")
    else:
        st.error(f"❌ Unexpected error {response.status_code}: {response.text}")


def _patient_info_from_payload(payload: dict) -> dict:
    return {
        "subject_id": payload["subject_id"],
        "clinical_indication": payload["clinical_indication"],
        "insurance_carrier": payload["insurance_carrier_target"],
        "age": payload.get("patient_age"),
        "gender": payload.get("patient_gender"),
        "referring_physician": payload.get("referring_physician"),
        "diagnosis_code": payload.get("diagnosis_code"),
        "urgency": payload.get("urgency_level"),
        "notes": payload.get("notes_to_reviewer"),
    }


def _record_history(data: dict, payload: dict) -> None:
    metrics = data.get("extracted_medical_necessity_metrics", {})
    st.session_state["case_history"].append(
        {
            "subject_id": payload["subject_id"],
            "case_id": data.get("case_id", "N/A"),
            "threshold_met": bool(metrics.get("insurance_threshold_met")),
            "timestamp": datetime.now().strftime("%H:%M:%S"),
        }
    )
    st.session_state["case_history"] = st.session_state["case_history"][-5:]


def render_form() -> None:
    render_stepper()

    with st.form("auth_form"):
        st.markdown("**Patient & Clinical Details**")
        col1, col2, col3 = st.columns(3)
        with col1:
            subject_id = st.text_input("Patient / Subject ID", value="")
            patient_age = st.number_input("Patient Age", min_value=0, max_value=120, value=45)
        with col2:
            clinical_indication = st.text_input("Clinical Indication", value="")
            patient_gender = st.selectbox("Patient Gender", GENDER_OPTIONS)
        with col3:
            diagnosis_code = st.text_input("Diagnosis Code (ICD-10)", value="", placeholder="e.g. G40.209")
            urgency_level = st.selectbox("Urgency Level", URGENCY_LEVELS)

        st.markdown("**Referral & Coverage**")
        col4, col5, col6 = st.columns(3)
        with col4:
            referring_physician = st.text_input("Referring Physician Name", value="")
        with col5:
            insurance_carrier_select = st.selectbox("Insurance Carrier", CARRIER_OPTIONS, index=0)
            insurance_carrier_other = st.text_input("Other Carrier (only if 'Other' selected above)", value="")
        with col6:
            target_structure = st.text_input("Target Structure", value="left_hippocampus")
            freesurfer_stats_path = st.text_input("FreeSurfer Stats Path", value="")

        compare_mode = st.checkbox("⚖️ Compare across 2 carriers")
        second_carrier = None
        if compare_mode:
            second_carrier = st.selectbox("Second Insurance Carrier", CARRIER_OPTIONS, index=1)

        notes_to_reviewer = st.text_area("Notes to Reviewer", value="", placeholder="Optional context for the reviewing payer or medical director...")
        force_refresh = st.checkbox("Force Refresh", value=False)

        submitted = st.form_submit_button("Generate Authorization Letter", type="primary", use_container_width=True)

    if not submitted:
        return

    if not subject_id.strip() or not clinical_indication.strip():
        st.warning("Please fill in all required fields.")
        return

    if insurance_carrier_select.startswith("Other") and insurance_carrier_other.strip():
        insurance_carrier_target = insurance_carrier_other.strip()
    else:
        insurance_carrier_target = insurance_carrier_select

    base_payload = {
        "subject_id": subject_id.strip(),
        "clinical_indication": clinical_indication.strip(),
        "target_structure": target_structure.strip() or "left_hippocampus",
        "freesurfer_stats_path": freesurfer_stats_path.strip() or None,
        "force_refresh": force_refresh,
        "patient_age": patient_age,
        "patient_gender": patient_gender,
        "referring_physician": referring_physician.strip() or None,
        "diagnosis_code": diagnosis_code.strip() or None,
        "urgency_level": urgency_level,
        "notes_to_reviewer": notes_to_reviewer.strip() or None,
    }

    if compare_mode and second_carrier:
        payload_a = {**base_payload, "insurance_carrier_target": insurance_carrier_target}
        payload_b = {**base_payload, "insurance_carrier_target": second_carrier}
        submit_compare(payload_a, payload_b)
    else:
        payload = {**base_payload, "insurance_carrier_target": insurance_carrier_target}
        submit_authorization(payload)


def render_urgency_badge(level: str | None) -> None:
    if not level:
        return
    style = URGENCY_STYLE.get(level, URGENCY_STYLE["Routine"])
    st.markdown(
        f'<span class="an-pill" style="color:{style["color"]};background:{style["bg"]};">'
        f"{level.upper()} PRIORITY</span>",
        unsafe_allow_html=True,
    )


def render_risk_card(metrics: dict) -> None:
    threshold_met = metrics.get("insurance_threshold_met")
    if threshold_met:
        bg, color, icon, label, sub = (
            "#fdecea", BAD, "🔴", "HIGH RISK", "Insurance threshold MET — authorization likely required."
        )
    else:
        bg, color, icon, label, sub = (
            "#eaf7ef", GOOD, "🟢", "WITHIN NORMAL RANGE", "Threshold NOT met."
        )
    st.markdown(
        f'<div class="an-riskcard" style="background:{bg};color:{color};">'
        f'<div class="icon">{icon}</div>'
        f'<div><div class="label">{label}</div><div class="sub">{sub}</div></div>'
        "</div>",
        unsafe_allow_html=True,
    )


def render_confidence_meter(score) -> None:
    try:
        value = max(0.0, min(1.0, float(score)))
    except (TypeError, ValueError):
        value = 0.0
    pct = round(value * 100)
    st.caption(f"LLM Confidence Score — {pct}%")
    st.markdown(
        f'<div class="an-meter-track"><div class="an-meter-fill" style="width:{pct}%;"></div></div>',
        unsafe_allow_html=True,
    )


@st.dialog("📄 Letter of Medical Necessity", width="large")
def show_letter_dialog(letter: dict, case_id: str) -> None:
    subject_html = html.escape(letter.get("letter_subject", ""))
    body_html = html.escape(letter.get("letter_body", "")).replace("\n", "<br>")
    st.markdown(
        f'<div class="an-card"><p><b>Subject:</b> {subject_html}</p></div>',
        unsafe_allow_html=True,
    )
    st.markdown(
        f'<div class="an-card"><p>{body_html}</p></div>',
        unsafe_allow_html=True,
    )
    st.download_button(
        "⬇️ Download Letter (.txt)",
        data=letter.get("letter_body", ""),
        file_name=f"{case_id}_auth_letter.txt",
        mime="text/plain",
        use_container_width=True,
    )


def render_case_panel(data: dict, patient_info: dict, panel_key: str = "") -> None:
    telemetry = data.get("compliance_telemetry") or data.get("telemetry") or {}
    trace_status = (telemetry.get("arize_trace_status") or "").lower()
    if trace_status:
        # Trust the backend's explicit signal when it's available — latency alone is
        # unreliable once the LLM call is a near-instant template fallback (no API key),
        # since a cache miss and a cache hit then both finish in well under 500ms.
        cache_hit = trace_status.startswith("skipped")
    else:
        cache_hit = telemetry.get("processing_latency_ms") is not None and telemetry["processing_latency_ms"] < 500

    top_row = st.columns([3, 1, 1])
    with top_row[0]:
        st.markdown(f"### Case `{data.get('case_id', 'N/A')}`")
    with top_row[1]:
        render_urgency_badge(patient_info.get("urgency"))
    with top_row[2]:
        if cache_hit:
            st.markdown(
                '<span class="an-pill" style="color:#0ea5e9;background:#eff6ff;">⚡ Cached Result</span>',
                unsafe_allow_html=True,
            )

    st.write("")
    metrics = data.get("extracted_medical_necessity_metrics", {})
    render_risk_card(metrics)

    st.markdown(
        f"""
        <div class="an-grid">
            <div class="an-gridcell"><div class="l">Subject ID</div><div class="v">{patient_info.get('subject_id', 'N/A')}</div></div>
            <div class="an-gridcell"><div class="l">Age / Gender</div><div class="v">{patient_info.get('age', 'N/A')} / {patient_info.get('gender', 'N/A')}</div></div>
            <div class="an-gridcell"><div class="l">Clinical Indication</div><div class="v">{patient_info.get('clinical_indication', 'N/A')}</div></div>
            <div class="an-gridcell"><div class="l">Diagnosis (ICD-10)</div><div class="v">{patient_info.get('diagnosis_code') or 'N/A'}</div></div>
            <div class="an-gridcell"><div class="l">Referring Physician</div><div class="v">{patient_info.get('referring_physician') or 'N/A'}</div></div>
            <div class="an-gridcell"><div class="l">Insurance Carrier</div><div class="v">{patient_info.get('insurance_carrier', 'N/A')}</div></div>
            <div class="an-gridcell"><div class="l">Cortical Thinning (mm)</div><div class="v">{metrics.get('measured_cortical_thinning_mm', 'N/A')}</div></div>
            <div class="an-gridcell"><div class="l">Volume Loss (%)</div><div class="v">{metrics.get('structural_volume_loss_pct', 'N/A')}</div></div>
            <div class="an-gridcell"><div class="l">Target Structure</div><div class="v">{metrics.get('target_structure', 'N/A')}</div></div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if patient_info.get("notes"):
        notes_html = html.escape(patient_info["notes"]).replace("\n", "<br>")
        st.markdown(
            f'<div class="an-card"><h4>Notes to Reviewer</h4><p>{notes_html}</p></div>',
            unsafe_allow_html=True,
        )

    letter = data.get("letter") or data.get("generated_artifacts") or {}
    key_suffix = f"{data.get('case_id')}_{panel_key}"
    btn_col1, btn_col2 = st.columns(2)
    with btn_col1:
        if st.button("👁 Preview Letter", use_container_width=True, key=f"preview_{key_suffix}"):
            show_letter_dialog(letter, data.get("case_id", "case"))
    with btn_col2:
        st.download_button(
            "⬇️ Download Letter (.txt)",
            data=letter.get("letter_body", ""),
            file_name=f"{data.get('case_id', 'case')}_auth_letter.txt",
            mime="text/plain",
            use_container_width=True,
            key=f"download_{key_suffix}",
        )

    with st.expander("🔬 Compliance Telemetry"):
        render_confidence_meter(telemetry.get("llm_confidence_score", 0))
        st.metric("Processing Latency (ms)", telemetry.get("processing_latency_ms", "N/A"))
        st.write(f"Arize Trace Status: {telemetry.get('arize_trace_status', 'N/A')}")
        st.caption("Latency < 500ms indicates a Redis or LangCache hit.")


def render_results() -> None:
    data = st.session_state.get("last_response")
    if not data:
        return

    render_stepper()
    patient_info = st.session_state.get("last_patient_info", {})
    compare = st.session_state.get("compare_responses")

    if compare:
        tab_a, tab_b = st.tabs([f"🏷️ {compare[0][0]}", f"🏷️ {compare[1][0]}"])
        with tab_a:
            render_case_panel(compare[0][1], {**patient_info, "insurance_carrier": compare[0][0]}, panel_key="a")
        with tab_b:
            render_case_panel(compare[1][1], {**patient_info, "insurance_carrier": compare[1][0]}, panel_key="b")
    else:
        render_case_panel(data, patient_info)

    st.divider()
    col1, col2 = st.columns(2)
    with col1:
        if st.button("🔄 Force Refresh (Regenerate)", use_container_width=True):
            payload = dict(st.session_state.get("last_payload") or {})
            payload["force_refresh"] = True
            submit_authorization(payload)
    with col2:
        if st.button("🆕 Clear / New Patient", use_container_width=True):
            st.session_state.pop("last_response", None)
            st.session_state.pop("last_patient_info", None)
            st.session_state["compare_responses"] = None
            st.session_state["stage"] = "Form"
            st.rerun()


def main() -> None:
    inject_css()
    render_sidebar()
    render_topbar()
    if st.session_state.get("last_response"):
        render_results()
    else:
        render_form()


main()
