"""LLM-based authorization letter generation for the Surgeon's Console.

Uses Claude Sonnet 4.6 when ANTHROPIC_API_KEY is set; otherwise falls back
to a deterministic template so the API always returns a usable letter.
"""

import json
import os
from typing import Any

try:
    import anthropic
except ImportError:  # pragma: no cover - anthropic is an optional dependency
    anthropic = None

MODEL_ID = "claude-sonnet-4-6"

SYSTEM_PROMPT = """You are a clinical documentation assistant drafting a prior-authorization \
letter of medical necessity for a neuroimaging-guided procedure.

Rules:
- Only state facts directly supported by the provided metrics and case details. Never invent \
clinical history, prior treatments, or findings not provided.
- Write in a professional clinical/medical-administrative register appropriate for a payer's \
medical review board.
- This is a DRAFT that requires physician review and signature before submission. Do not claim \
it is final or already reviewed.
- If the urgency level is Stat or Urgent, reflect that appropriately in tone without exaggerating \
clinical risk beyond what the data supports."""

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "letter_subject": {"type": "string"},
        "letter_body": {"type": "string"},
    },
    "required": ["letter_subject", "letter_body"],
    "additionalProperties": False,
}


def generate_letter(case: dict) -> dict[str, Any]:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if api_key and anthropic is not None:
        try:
            return _generate_with_claude(api_key, case)
        except Exception:
            pass  # fall through to deterministic template so the API never hard-fails
    return _generate_with_template(case)


def _build_prompt(case: dict) -> str:
    m = case["metrics"]
    return f"""Case ID: {case['case_id']}
Subject ID: {case['subject_id']}
Patient Age / Gender: {case.get('patient_age', 'N/A')} / {case.get('patient_gender', 'N/A')}
Clinical Indication: {case['clinical_indication']}
Diagnosis Code (ICD-10): {case.get('diagnosis_code') or 'Not provided'}
Referring Physician: {case.get('referring_physician') or 'Not provided'}
Urgency Level: {case.get('urgency_level', 'Routine')}
Insurance Carrier: {case['insurance_carrier_target']}
Notes to Reviewer: {case.get('notes_to_reviewer') or 'None'}

Imaging findings — {m['target_structure']}:
- Cortical thinning: {m['measured_cortical_thinning_mm']} mm
- Structural volume loss: {m['structural_volume_loss_pct']}%
- Medical necessity threshold met: {m['insurance_threshold_met']}

Draft the letter of medical necessity (subject + body) for this case, grounded only in the \
details above. Address it to {case['insurance_carrier_target']}'s medical review board."""


def _generate_with_claude(api_key: str, case: dict) -> dict[str, Any]:
    client = anthropic.Anthropic(api_key=api_key)
    response = client.messages.create(
        model=MODEL_ID,
        max_tokens=2048,
        system=SYSTEM_PROMPT,
        output_config={"format": {"type": "json_schema", "schema": OUTPUT_SCHEMA}},
        messages=[{"role": "user", "content": _build_prompt(case)}],
    )
    text = next(block.text for block in response.content if block.type == "text")
    return json.loads(text)


def _generate_with_template(case: dict) -> dict[str, Any]:
    m = case["metrics"]
    subject_id = case["subject_id"]
    structure = m["target_structure"]
    metric_text = (
        f"cortical thinning of {m['measured_cortical_thinning_mm']} mm and structural volume "
        f"loss of {m['structural_volume_loss_pct']}%"
    )

    header_lines = [f"Re: Patient {subject_id} — {case['clinical_indication']}"]
    if case.get("diagnosis_code"):
        header_lines.append(f"Diagnosis (ICD-10): {case['diagnosis_code']}")
    if case.get("referring_physician"):
        header_lines.append(f"Referring Physician: {case['referring_physician']}")
    header_lines.append(f"Urgency: {case.get('urgency_level', 'Routine')}")
    header = "\n".join(header_lines)

    letter_subject = f"Prior Authorization Request — {structure} Intervention for Subject {subject_id}"
    body_parts = [
        "Dear Medical Review Board,",
        "",
        header,
        "",
        f"This letter presents the clinical and structural imaging findings supporting medical "
        f"necessity for the requested intervention in subject {subject_id}. Quantitative "
        f"morphometric analysis identified {metric_text} in the {structure}, relative to "
        f"normative reference ranges, which "
        f"{'meets' if m['insurance_threshold_met'] else 'approaches'} the medical-necessity "
        f"threshold for this indication.",
    ]
    if case.get("notes_to_reviewer"):
        body_parts.append("")
        body_parts.append(f"Additional context from the referring clinician: {case['notes_to_reviewer']}")
    body_parts += [
        "",
        "This document is a drafting aid generated from extracted imaging metrics and requires "
        "review, clinical correlation, and signature by the treating physician prior to "
        "submission to the payer.",
        "",
        "[DRAFT - PENDING PHYSICIAN REVIEW AND SIGNATURE]",
        "",
        "Sincerely,",
        "AuthNeuro Surgeon's Console",
    ]
    return {"letter_subject": letter_subject, "letter_body": "\n".join(body_parts)}
