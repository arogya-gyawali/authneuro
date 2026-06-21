import json
import os
from pathlib import Path

import plotly.graph_objects as go
import requests
import streamlit as st

DATA_PATH = Path(__file__).parent / "sample_data.json"
API_BASE_URL = os.environ.get("API_BASE_URL", "http://127.0.0.1:8001")

INSURANCE_CARRIERS = [
    "Aetna_Commercial",
    "UnitedHealthcare",
    "Cigna",
    "Humana",
    "BlueCross_BlueShield",
    "Other",
]

ACCENT = "#4f46e5"
ACCENT_2 = "#06b6d4"
GOOD = "#16a34a"
WARN = "#d97706"
BAD = "#dc2626"
MUTED = "#64748b"
TEXT = "#1f2430"

SAMPLE_CSV = (
    "target_structure,measured_cortical_thinning_mm,structural_volume_loss_pct\n"
    "Left Frontal Lobe,1.82,14.8\n"
    "Right Hippocampus,1.1,8.3\n"
    "Left Parietal Lobe,0.6,3.2\n"
)

st.markdown(
    """
    <style>
    .block-container { padding-top: 1.4rem; max-width: 1180px; }

    .an-topbar {
        background: linear-gradient(135deg, #4f46e5 0%, #06b6d4 100%);
        border-radius: 16px;
        padding: 1rem 1.5rem;
        margin-bottom: 1.4rem;
        display: flex;
        align-items: center;
        justify-content: space-between;
        flex-wrap: wrap;
        gap: 0.6rem;
        color: white;
        box-shadow: 0 6px 20px rgba(79, 70, 229, 0.25);
    }
    .an-topbar-left { display: flex; align-items: baseline; gap: 0.9rem; flex-wrap: wrap; }
    .an-topbar-logo { font-size: 1.3rem; font-weight: 800; }
    .an-topbar-breadcrumb { font-size: 0.85rem; opacity: 0.88; }
    .an-topbar-right { display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap; }

    .an-badge {
        background: rgba(255,255,255,0.16);
        border: 1px solid rgba(255,255,255,0.45);
        border-radius: 999px;
        padding: 0.28rem 0.8rem;
        font-size: 0.78rem;
        font-weight: 600;
        color: white;
        white-space: nowrap;
    }
    .an-badge .dot { margin-right: 0.35rem; }

    .an-card {
        background: #ffffff;
        border: 1px solid #e6e8f0;
        border-radius: 12px;
        padding: 1.1rem 1.3rem;
        margin-bottom: 0.9rem;
        box-shadow: 0 1px 3px rgba(20, 20, 43, 0.04);
    }
    .an-card h4 { margin-top: 0; color: #475569; font-size: 0.85rem; text-transform: uppercase;
                   letter-spacing: 0.04em; font-weight: 700; }
    .an-card p { margin-bottom: 0; line-height: 1.6; color: #1f2430; }

    .an-grid {
        display: grid;
        grid-template-columns: repeat(3, 1fr);
        gap: 0.7rem;
        margin-bottom: 1.4rem;
    }
    @media (max-width: 700px) {
        .an-grid { grid-template-columns: repeat(2, 1fr); }
    }
    .an-gridcell {
        background: #ffffff;
        border: 1px solid #e6e8f0;
        border-radius: 12px;
        padding: 0.8rem 1rem;
        box-shadow: 0 1px 3px rgba(20, 20, 43, 0.04);
        transition: box-shadow 0.15s ease, transform 0.15s ease;
    }
    .an-gridcell:hover {
        box-shadow: 0 4px 12px rgba(79, 70, 229, 0.12);
        transform: translateY(-1px);
    }
    .an-gridcell .l { font-size: 0.72rem; color: #94a3b8; text-transform: uppercase;
                       letter-spacing: 0.04em; font-weight: 700; margin-bottom: 0.25rem; }
    .an-gridcell .v { font-size: 0.98rem; font-weight: 700; color: #1f2430; }

    button[data-testid="stBaseButton-secondary"] {
        border-radius: 10px;
        border-color: #e6e8f0;
        transition: all 0.15s ease;
    }
    button[data-testid="stBaseButton-secondary"]:hover {
        border-color: #4f46e5;
        color: #4f46e5;
        transform: translateY(-1px);
        box-shadow: 0 4px 10px rgba(79, 70, 229, 0.15);
    }
    button[data-testid="stBaseButton-primary"] {
        transition: all 0.15s ease;
    }
    button[data-testid="stBaseButton-primary"]:hover {
        transform: translateY(-1px);
        box-shadow: 0 4px 14px rgba(79, 70, 229, 0.3);
    }
    button[data-testid^="stBaseButton"] { cursor: pointer; }

    button[role="tab"] { transition: color 0.15s ease; }

    .an-banner {
        border-radius: 10px;
        padding: 0.65rem 1rem;
        font-size: 0.85rem;
        margin-bottom: 1rem;
        border: 1px solid #fbbf24;
        background-color: #fff8e6;
        color: #92670d;
    }
    .an-banner.info {
        border: 1px solid #93c5fd;
        background-color: #eff6ff;
        color: #1d4ed8;
    }

    .an-pill {
        display: inline-block;
        padding: 0.22rem 0.75rem;
        border-radius: 999px;
        font-size: 0.78rem;
        font-weight: 700;
        letter-spacing: 0.02em;
        border: 1px solid currentColor;
    }

    .an-hero { text-align: center; padding: 1rem 0 0.4rem 0; }
    .an-hero h1 {
        font-size: 2.5rem; font-weight: 800; margin-bottom: 0.3rem;
        background: linear-gradient(135deg, #4f46e5 0%, #06b6d4 100%);
        -webkit-background-clip: text; -webkit-text-fill-color: transparent;
        background-clip: text;
    }
    .an-hero p { color: #64748b; font-size: 1.05rem; max-width: 640px; margin: 0 auto; }

    .an-step {
        background: #ffffff;
        border: 1px solid #e6e8f0;
        border-radius: 12px;
        padding: 1rem;
        height: 100%;
        box-shadow: 0 1px 3px rgba(20, 20, 43, 0.04);
    }
    .an-step .num {
        display: inline-flex; align-items: center; justify-content: center;
        width: 26px; height: 26px; border-radius: 50%;
        background: rgba(79, 70, 229, 0.12); color: #4f46e5;
        font-weight: 700; font-size: 0.85rem; margin-bottom: 0.5rem;
    }
    .an-step b { display: block; margin-bottom: 0.25rem; color: #1f2430; }
    .an-step span { color: #64748b; font-size: 0.85rem; }

    .an-statrow { display: flex; gap: 0.9rem; justify-content: center; margin: 1.1rem 0 1.6rem 0; flex-wrap: wrap; }
    .an-stat { text-align: center; min-width: 130px; }
    .an-stat .v { font-size: 1.5rem; font-weight: 700; color: #4f46e5; }
    .an-stat .l { font-size: 0.78rem; color: #64748b; }

    div[data-testid="stStatusWidget"] { display: none; }

    .an-timeline { display: flex; gap: 0.6rem; margin-bottom: 1.1rem; flex-wrap: wrap; }
    .an-tstep { flex: 1; min-width: 150px; text-align: center; padding: 0.7rem 0.5rem;
                border-radius: 10px; background: #ffffff; border: 1px solid #e6e8f0; }
    .an-tstep .dot { width: 10px; height: 10px; border-radius: 50%; margin: 0 auto 0.4rem auto; }
    .an-tstep b { display: block; font-size: 0.82rem; color: #1f2430; }
    .an-tstep span { color: #64748b; font-size: 0.72rem; }

    .an-decision { text-align: center; padding: 1.4rem 1rem; }
    .an-decision .label { font-size: 1.3rem; font-weight: 700; margin-bottom: 0.3rem; }
    .an-decision .reason { color: #64748b; max-width: 560px; margin: 0 auto; line-height: 1.55; }

    .an-steplist { padding-left: 0; margin: 0; list-style: none; counter-reset: an-counter; }
    .an-steplist li { counter-increment: an-counter; position: relative; padding-left: 2.2rem;
                       margin-bottom: 0.7rem; line-height: 1.5; color: #1f2430; }
    .an-steplist li::before {
        content: counter(an-counter); position: absolute; left: 0; top: -0.05rem;
        width: 22px; height: 22px; border-radius: 50%; background: rgba(79, 70, 229, 0.12);
        color: #4f46e5; font-size: 0.78rem; font-weight: 700; display: flex;
        align-items: center; justify-content: center;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def pill(text: str, color: str) -> str:
    return (
        f'<span class="an-pill" style="color:{color};'
        f'background:{color}1a;">{text}</span>'
    )


def backend_status() -> tuple[bool, str]:
    try:
        resp = requests.get(f"{API_BASE_URL}/health", timeout=1.5)
        return resp.ok, "Backend Connected"
    except requests.exceptions.RequestException:
        return False, "Backend Unreachable"


def load_sample_case() -> dict:
    return json.loads(DATA_PATH.read_text())


def analyze_case(uploaded_file, subject_id: str, clinical_indication: str, insurance_carrier: str) -> dict:
    files = {"file": (uploaded_file.name, uploaded_file.getvalue())}
    data = {
        "subject_id": subject_id,
        "clinical_indication": clinical_indication,
        "insurance_carrier": insurance_carrier,
    }
    response = requests.post(f"{API_BASE_URL}/api/cases/analyze", files=files, data=data, timeout=60)
    response.raise_for_status()
    return response.json()


def render_topbar() -> None:
    data = st.session_state.get("case_data")
    online, label = backend_status()
    dot_color = "#4ade80" if online else "#f87171"

    breadcrumb = "New Case Intake"
    patient_badge = ""
    if data is not None:
        breadcrumb = f"Case Review · {data['case_id']}"
        patient_badge = (
            f'<span class="an-badge">👤 {data["patient_metadata"]["subject_id"]}</span>'
        )

    status_badge = (
        f'<span class="an-badge"><span class="dot" style="color:{dot_color};">●</span>{label}</span>'
    )
    topbar_html = (
        '<div class="an-topbar">'
        '<div class="an-topbar-left">'
        '<span class="an-topbar-logo">🧠 AuthNeuro</span>'
        f'<span class="an-topbar-breadcrumb">{breadcrumb}</span>'
        "</div>"
        '<div class="an-topbar-right">'
        f"{patient_badge}{status_badge}"
        "</div>"
        "</div>"
    )
    st.markdown(topbar_html, unsafe_allow_html=True)


def render_sidebar() -> None:
    with st.sidebar:
        st.markdown("### 🧠 AuthNeuro")
        st.caption("From Brain Scan to Insurance Appeal in 30 Seconds.")
        st.divider()
        if st.button("📂 Load Demo Case", use_container_width=True):
            st.session_state["case_data"] = load_sample_case()
            st.session_state["is_demo"] = True
            st.rerun()
        if "case_data" in st.session_state and st.button("🆕 Start New Case", use_container_width=True):
            del st.session_state["case_data"]
            st.session_state["is_demo"] = False
            st.rerun()

        st.divider()
        st.caption(
            "Every generated artifact is a draft requiring physician review and "
            "signature before payer submission."
        )
        st.caption(f"Backend: `{API_BASE_URL}`")


def render_landing() -> None:
    st.markdown(
        """
        <div class="an-hero">
            <h1>From Brain Scan to Insurance Appeal in 30 Seconds.</h1>
            <p>AuthNeuro extracts clinically significant neuroimaging findings, evaluates them against
            insurer medical-necessity criteria, and drafts evidence-based appeal documentation —
            so clinicians spend less time on paperwork and more time delivering care.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.markdown(
        """
        <div class="an-statrow">
            <div class="an-stat"><div class="v">90%</div><div class="l">less admin burden</div></div>
            <div class="an-stat"><div class="v">&lt;30s</div><div class="l">case turnaround</div></div>
            <div class="an-stat"><div class="v">6</div><div class="l">step workflow, fully automated</div></div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    c1, c2, c3 = st.columns(3)
    steps = [
        ("1", "Upload imaging metrics", "Pre-processed structural morphometry, cortical thickness, volume statistics, CSV/JSON, or FreeSurfer-derived metrics."),
        ("2", "Extract & evaluate", "Identifies cortical thinning, regional atrophy, and structural volume loss, then scores them against insurer medical-necessity thresholds."),
        ("3", "Generate & review", "Drafts a clinical summary, medical-necessity justification, and appeal letter — ready for physician sign-off."),
    ]
    for col, (num, title, desc) in zip((c1, c2, c3), steps):
        with col:
            st.markdown(
                f"""
                <div class="an-step">
                    <div class="num">{num}</div>
                    <b>{title}</b>
                    <span>{desc}</span>
                </div>
                """,
                unsafe_allow_html=True,
            )

    st.write("")
    st.subheader("New Case Intake")

    upload_col, demo_col = st.columns([3, 1])
    with upload_col:
        with st.container(border=True):
            st.markdown("**📤 Drop a neuroimaging metrics file here**")
            st.caption("Accepts CSV or JSON — one row per brain structure.")
            with st.form("intake_form"):
                uploaded_file = st.file_uploader(
                    "Neuroimaging metrics file", type=["csv", "json"], label_visibility="collapsed"
                )
                col1, col2 = st.columns(2)
                with col1:
                    subject_id = st.text_input("Subject ID", value="sub-01")
                    insurance_carrier = st.selectbox("Insurance Carrier", INSURANCE_CARRIERS)
                with col2:
                    clinical_indication = st.text_input(
                        "Clinical Indication", value="Progressive Neurological Deficit"
                    )
                submitted = st.form_submit_button(
                    "Generate Appeal Package →", type="primary", use_container_width=True
                )
    with demo_col:
        with st.container(border=True):
            st.markdown("**🧪 No file handy?**")
            st.caption("Load a ready-made demo case to explore the full workflow instantly.")
            if st.button("📂 Load Demo Case", use_container_width=True, key="landing_demo_btn"):
                st.session_state["case_data"] = load_sample_case()
                st.session_state["is_demo"] = True
                st.rerun()

    with st.expander("Expected file format"):
        st.caption(
            "One row per brain structure. Provide cortical thinning and/or volume loss directly, "
            "or raw thickness/volume measurements to have them derived automatically."
        )
        st.code(SAMPLE_CSV, language="text")
        st.download_button(
            "Download example CSV",
            data=SAMPLE_CSV,
            file_name="sample_metrics.csv",
            mime="text/csv",
        )

    if submitted:
        if uploaded_file is None:
            st.error("Please upload a CSV or JSON metrics file.")
            return
        try:
            with st.spinner("Parsing imaging metrics and generating appeal package..."):
                result = analyze_case(uploaded_file, subject_id, clinical_indication, insurance_carrier)
            st.session_state["case_data"] = result
            st.session_state["is_demo"] = False
            st.rerun()
        except requests.exceptions.ConnectionError:
            st.error(
                f"Could not reach the AuthNeuro backend at {API_BASE_URL}. "
                "Start it with `uvicorn app.main:app --reload` from the backend/ directory."
            )
        except requests.exceptions.HTTPError as exc:
            detail = exc.response.json().get("detail", str(exc)) if exc.response is not None else str(exc)
            st.error(f"Could not process this file: {detail}")


def render_case_header(data: dict) -> None:
    metrics = data["extracted_medical_necessity_metrics"]
    met = metrics["insurance_threshold_met"]
    status_label = "Threshold Met" if met else "Threshold Not Met"
    status_color = GOOD if met else WARN

    if st.session_state.get("is_demo"):
        st.markdown(
            '<div class="an-banner info">ℹ️ Demo Mode — you are viewing a simulated case with '
            "illustrative data, not a real patient record.</div>",
            unsafe_allow_html=True,
        )

    st.markdown(
        f"""
        <div class="an-grid">
            <div class="an-gridcell"><div class="l">Subject ID</div>
                <div class="v">{data['patient_metadata']['subject_id']}</div></div>
            <div class="an-gridcell"><div class="l">Clinical Indication</div>
                <div class="v">{data['patient_metadata']['clinical_indication']}</div></div>
            <div class="an-gridcell"><div class="l">Insurance Carrier</div>
                <div class="v">{data['insurance_carrier_target']}</div></div>
            <div class="an-gridcell"><div class="l">Primary Structure</div>
                <div class="v">{metrics['target_structure']}</div></div>
            <div class="an-gridcell"><div class="l">Medical Necessity</div>
                <div class="v" style="color:{status_color};">{status_label}</div></div>
            <div class="an-gridcell"><div class="l">Approval Likelihood</div>
                <div class="v">{metrics.get('approval_likelihood_pct', 'N/A')}%</div></div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def likelihood_color(value: int) -> str:
    if value >= 65:
        return GOOD
    if value >= 35:
        return WARN
    return BAD


def render_likelihood_gauge(value: int) -> None:
    color = likelihood_color(value)
    fig = go.Figure(
        go.Indicator(
            mode="gauge+number",
            value=value,
            number={"suffix": "%", "font": {"color": TEXT, "size": 36}},
            gauge={
                "axis": {
                    "range": [0, 100],
                    "showticklabels": False,
                    "ticks": "",
                },
                "bar": {"color": color},
                "bgcolor": "rgba(0,0,0,0)",
                "borderwidth": 0,
                "steps": [
                    {"range": [0, 35], "color": "#fdecea"},
                    {"range": [35, 65], "color": "#fef3e2"},
                    {"range": [65, 100], "color": "#eaf7ef"},
                ],
            },
        )
    )
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        font={"color": TEXT},
        margin=dict(l=20, r=20, t=10, b=10),
        height=200,
    )
    st.plotly_chart(fig, use_container_width=True)


def render_overview_tab(data: dict) -> None:
    metrics = data["extracted_medical_necessity_metrics"]
    left, right = st.columns([3, 2])

    with left:
        thinning = metrics.get("measured_cortical_thinning_mm")
        volume_loss = metrics.get("structural_volume_loss_pct")
        st.markdown(
            f"""
            <div class="an-grid">
                <div class="an-gridcell"><div class="l">Primary Structure</div>
                    <div class="v">{metrics['target_structure']}</div></div>
                <div class="an-gridcell"><div class="l">Cortical Thinning</div>
                    <div class="v">{f'{thinning} mm' if thinning is not None else 'N/A'}</div></div>
                <div class="an-gridcell"><div class="l">Volume Loss</div>
                    <div class="v">{f'{volume_loss}%' if volume_loss is not None else 'N/A'}</div></div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        mesh = data.get("mesh_layers")
        if mesh:
            st.caption("3D Structural Mesh")
            render_mesh(mesh)
        else:
            st.markdown(
                f"""
                <div class="an-card" style="text-align:center; color:{MUTED};">
                    <h4>3D Structural Mesh</h4>
                    <p>Not available — this case's source file didn't include mesh geometry.</p>
                </div>
                """,
                unsafe_allow_html=True,
            )

    with right:
        likelihood = metrics.get("approval_likelihood_pct")
        if likelihood is not None:
            st.caption("Approval Likelihood")
            render_likelihood_gauge(likelihood)


def render_mesh(mesh: dict) -> None:
    fig = go.Figure(
        data=[
            go.Mesh3d(
                x=mesh["x"], y=mesh["y"], z=mesh["z"],
                i=mesh["i"], j=mesh["j"], k=mesh["k"],
                color=ACCENT, opacity=0.75, flatshading=True,
            )
        ]
    )
    fig.update_layout(
        scene=dict(
            xaxis=dict(visible=False), yaxis=dict(visible=False), zaxis=dict(visible=False),
            bgcolor="rgba(0,0,0,0)",
        ),
        paper_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=0, r=0, t=0, b=0),
        height=340,
    )
    st.plotly_chart(fig, use_container_width=True)


def render_findings_tab(data: dict) -> None:
    all_findings = data.get("all_findings") or [data["extracted_medical_necessity_metrics"]]
    rows = [
        {
            "Structure": f["target_structure"],
            "Cortical Thinning (mm)": f.get("measured_cortical_thinning_mm"),
            "Volume Loss (%)": f.get("structural_volume_loss_pct"),
            "Threshold Met": "✅ Yes" if f.get("insurance_threshold_met") else "— No",
            "Approval Likelihood": f.get("approval_likelihood_pct"),
        }
        for f in all_findings
    ]
    st.caption("Per-Structure Findings")
    st.dataframe(
        rows,
        use_container_width=True,
        hide_index=True,
        column_config={
            "Approval Likelihood": st.column_config.ProgressColumn(
                "Approval Likelihood", min_value=0, max_value=100, format="%d%%"
            ),
        },
    )


def render_documentation_tab(data: dict) -> None:
    panels = [
        ("Clinical Summary", data.get("clinical_summary")),
        ("Medical Necessity Justification", data.get("medical_necessity_justification")),
        ("Case Brief", data.get("case_brief")),
    ]
    for title, text in panels:
        if not text:
            continue
        st.markdown(
            f'<div class="an-card"><h4>{title}</h4><p>{text}</p></div>',
            unsafe_allow_html=True,
        )


def decision_color(status: str) -> str:
    if status.startswith("Likely Approved"):
        return GOOD
    if status.startswith("Pending"):
        return WARN
    return BAD


def render_decision_tab(data: dict) -> None:
    decision = data.get("insurance_decision")
    next_steps = data.get("recommended_next_steps") or []

    st.markdown(
        """
        <div class="an-timeline">
            <div class="an-tstep"><div class="dot" style="background:#16a34a;"></div>
                <b>1. Findings Extracted</b><span>Parser service</span></div>
            <div class="an-tstep"><div class="dot" style="background:#16a34a;"></div>
                <b>2. Necessity Evaluated</b><span>Rules engine</span></div>
            <div class="an-tstep"><div class="dot" style="background:#4f46e5;"></div>
                <b>3. Payer Decision</b><span>Simulated</span></div>
            <div class="an-tstep"><div class="dot" style="background:#4f46e5;"></div>
                <b>4. Physician Action</b><span>Recommended</span></div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.markdown(
        '<div class="an-banner">⚠️ This is an illustrative, rules-based projection of how a '
        "typical payer responds at this approval-likelihood level — not an actual insurance "
        "determination. Real outcomes depend on the payer's specific policy and a human "
        "reviewer.</div>",
        unsafe_allow_html=True,
    )

    if decision:
        color = decision_color(decision["status"])
        st.markdown(
            f"""
            <div class="an-card an-decision">
                <div class="label" style="color:{color};">{decision['status']}</div>
                <div class="reason">{decision['reasoning']}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    if next_steps:
        st.markdown('<div class="an-card"><h4>What the Doctor Can Do Next</h4></div>', unsafe_allow_html=True)
        st.markdown(
            f'<ol class="an-steplist">{"".join(f"<li>{step}</li>" for step in next_steps)}</ol>',
            unsafe_allow_html=True,
        )


def render_letter_tab(data: dict) -> None:
    artifacts = data["generated_artifacts"]
    st.markdown(
        '<div class="an-banner">⚠️ Draft generated from extracted imaging metrics. '
        "Requires clinical review and physician signature before submission to any payer.</div>",
        unsafe_allow_html=True,
    )
    st.text_input("Subject", value=artifacts["letter_subject"], disabled=True)
    st.text_area("Body", value=artifacts["letter_body"], height=320, disabled=True)

    col1, col2 = st.columns(2)
    with col1:
        st.download_button(
            "⬇ Download Draft Letter",
            data=f"Subject: {artifacts['letter_subject']}\n\n{artifacts['letter_body']}",
            file_name=f"{data['case_id']}_draft_letter.txt",
            use_container_width=True,
        )
    with col2:
        st.download_button(
            "⬇ Download Full Case JSON",
            data=json.dumps(data, indent=2),
            file_name=f"{data['case_id']}_case.json",
            mime="application/json",
            use_container_width=True,
        )


def render_results(data: dict) -> None:
    render_case_header(data)
    st.write("")

    overview, findings, decision, documentation, letter = st.tabs(
        [
            "📋 Overview",
            "🔬 Findings",
            "🏛️ Decision & Next Steps",
            "📄 Clinical Documentation",
            "✉️ Appeal Letter",
        ]
    )
    with overview:
        render_overview_tab(data)
    with findings:
        render_findings_tab(data)
    with decision:
        render_decision_tab(data)
    with documentation:
        render_documentation_tab(data)
    with letter:
        render_letter_tab(data)


def main() -> None:
    render_sidebar()
    render_topbar()
    data = st.session_state.get("case_data")
    if data is None:
        render_landing()
    else:
        render_results(data)


main()
