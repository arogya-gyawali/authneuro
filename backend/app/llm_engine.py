"""LLM Generation Engine — produces appeal letters, clinical summaries, and case briefs.

Uses Claude Sonnet 4.6 when ANTHROPIC_API_KEY is configured; otherwise (or on any API
failure) falls back to a deterministic template so the pipeline always returns a result.
"""

import json
import os
from typing import Any

try:
    import anthropic
except ImportError:  # pragma: no cover - anthropic is an optional dependency
    anthropic = None

MODEL_ID = "claude-sonnet-4-6"

SYSTEM_PROMPT = """You are a clinical documentation assistant for AuthNeuro, a platform that drafts \
insurance medical-necessity appeal packages from neuroimaging findings.

Rules:
- Only state facts directly supported by the provided imaging metrics and patient metadata. Never \
invent clinical history, prior treatments, or imaging findings not provided.
- Write in a professional clinical/medical-administrative register appropriate for a payer review board.
- Every artifact you produce is a DRAFT that requires physician review and signature before submission. \
Do not claim the letter is final or already reviewed.
- Be concise but complete: justify medical necessity using the specific quantitative findings provided."""

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "clinical_summary": {
            "type": "string",
            "description": "Plain-language explanation of the imaging findings for a non-specialist reader.",
        },
        "medical_necessity_justification": {
            "type": "string",
            "description": "Clinical rationale connecting the findings to the requested intervention.",
        },
        "letter_subject": {
            "type": "string",
            "description": "Subject line for the formal appeal letter.",
        },
        "letter_body": {
            "type": "string",
            "description": "Full body of a formal insurance appeal letter addressed to the payer's medical review board.",
        },
        "case_brief": {
            "type": "string",
            "description": "Short executive summary suitable for a review board, 3-5 sentences.",
        },
    },
    "required": [
        "clinical_summary",
        "medical_necessity_justification",
        "letter_subject",
        "letter_body",
        "case_brief",
    ],
    "additionalProperties": False,
}


def generate_case_artifacts(
    case_id: str,
    patient_metadata: dict[str, str],
    insurance_carrier: str,
    findings: list[dict],
) -> dict[str, Any]:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if api_key and anthropic is not None:
        try:
            return _generate_with_claude(api_key, case_id, patient_metadata, insurance_carrier, findings)
        except Exception:
            pass  # fall through to deterministic template so the pipeline never hard-fails
    return _generate_with_template(case_id, patient_metadata, insurance_carrier, findings)


def _build_user_prompt(case_id, patient_metadata, insurance_carrier, findings) -> str:
    lines = []
    for f in findings:
        lines.append(
            f"- {f['target_structure']}: cortical thinning {f['measured_cortical_thinning_mm']} mm, "
            f"volume loss {f['structural_volume_loss_pct']}%, threshold met: {f['insurance_threshold_met']}"
        )
    findings_block = "\n".join(lines)
    return f"""Case ID: {case_id}
Subject ID: {patient_metadata.get('subject_id')}
Clinical Indication: {patient_metadata.get('clinical_indication')}
Insurance Carrier: {insurance_carrier}

Extracted structural imaging findings:
{findings_block}

Generate the clinical summary, medical necessity justification, appeal letter (subject + body), and \
case brief for this case, grounded only in the findings above."""


def _generate_with_claude(api_key, case_id, patient_metadata, insurance_carrier, findings) -> dict[str, Any]:
    client = anthropic.Anthropic(api_key=api_key)
    response = client.messages.create(
        model=MODEL_ID,
        max_tokens=4096,
        system=SYSTEM_PROMPT,
        output_config={"format": {"type": "json_schema", "schema": OUTPUT_SCHEMA}},
        messages=[
            {
                "role": "user",
                "content": _build_user_prompt(case_id, patient_metadata, insurance_carrier, findings),
            }
        ],
    )
    text = next(block.text for block in response.content if block.type == "text")
    return json.loads(text)


def _generate_with_template(case_id, patient_metadata, insurance_carrier, findings) -> dict[str, Any]:
    primary = max(
        findings,
        key=lambda f: max(
            (f["measured_cortical_thinning_mm"] or 0) / 1.5,
            (f["structural_volume_loss_pct"] or 0) / 10,
        ),
    )
    subject_id = patient_metadata.get("subject_id", "the patient")
    indication = patient_metadata.get("clinical_indication", "the reported clinical indication")
    structure = primary["target_structure"]
    thinning = primary["measured_cortical_thinning_mm"]
    volume_loss = primary["structural_volume_loss_pct"]

    metric_phrases = []
    if thinning is not None:
        metric_phrases.append(f"cortical thinning of {thinning} mm")
    if volume_loss is not None:
        metric_phrases.append(f"structural volume loss of {volume_loss}%")
    metric_text = " and ".join(metric_phrases) if metric_phrases else "a structural abnormality"

    clinical_summary = (
        f"Quantitative structural MRI analysis of subject {subject_id} identified {metric_text} in the "
        f"{structure}, consistent with the reported clinical indication of {indication}."
    )
    justification = (
        f"The measured {metric_text} in the {structure} exceeds the clinical threshold used to establish "
        f"medical necessity for the requested intervention. These objective imaging findings, in "
        f"conjunction with the patient's clinical presentation ({indication}), support continued or "
        f"escalated treatment."
    )
    letter_subject = f"Appeal for Prior Authorization Review - Subject {subject_id}"
    letter_body = (
        "Dear Medical Review Board,\n\n"
        f"This letter presents the clinical and structural imaging findings supporting medical necessity "
        f"for the requested intervention in subject {subject_id}. Quantitative morphometric analysis of "
        f"structural MRI data identified {metric_text} in the {structure}, relative to normative "
        f"reference ranges.\n\n"
        "These findings are submitted for clinical review alongside the full structural dataset and "
        "treating physician's assessment. This document is a drafting aid generated from extracted "
        "imaging metrics and requires review, clinical correlation, and signature by the treating "
        "physician prior to submission to the payer.\n\n"
        "[DRAFT - PENDING PHYSICIAN REVIEW AND SIGNATURE]\n\n"
        "Sincerely,\nAuthNeuro Clinical Analysis Pipeline"
    )
    case_brief = (
        f"Case {case_id}: Subject {subject_id} presents with {indication}. Imaging shows {metric_text} in "
        f"the {structure}. Findings "
        f"{'meet' if primary['insurance_threshold_met'] else 'do not meet'} the predefined "
        f"medical-necessity threshold for {insurance_carrier}."
    )
    return {
        "clinical_summary": clinical_summary,
        "medical_necessity_justification": justification,
        "letter_subject": letter_subject,
        "letter_body": letter_body,
        "case_brief": case_brief,
    }
