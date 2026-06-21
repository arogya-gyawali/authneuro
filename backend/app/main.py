"""AuthNeuro backend — FastAPI service tying together the parser, rules engine, and
LLM generation engine into a single case-analysis pipeline.

Also hosts the Surgeon's Console API (/api/v1/...) so both frontends share a
single backend process/port."""

import random
import time
import uuid
from datetime import datetime, timezone

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from .llm_engine import generate_case_artifacts
from .parser import ParseError, parse_metrics_file
from .rules_engine import (
    evaluate_findings,
    recommended_next_steps,
    select_primary_finding,
    simulate_insurance_decision,
)
from .surgeon import cache as surgeon_cache
from .surgeon import jobs as surgeon_jobs
from .surgeon import metrics as surgeon_metrics
from .surgeon.letter import generate_letter as generate_surgeon_letter

app = FastAPI(title="AuthNeuro API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _generate_case_id() -> str:
    year = datetime.now(timezone.utc).year
    return f"AUTH-{year}-{random.randint(1000, 9999)}"


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "redis": "connected" if surgeon_cache.is_connected() else "disconnected"}


@app.post("/api/cases/analyze")
async def analyze_case(
    file: UploadFile = File(...),
    subject_id: str = Form(...),
    clinical_indication: str = Form(...),
    insurance_carrier: str = Form("Unspecified"),
) -> dict:
    content = await file.read()
    try:
        rows = parse_metrics_file(file.filename or "", content)
    except ParseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    findings = evaluate_findings(rows)
    primary = select_primary_finding(findings)
    case_id = _generate_case_id()
    patient_metadata = {"subject_id": subject_id, "clinical_indication": clinical_indication}

    artifacts = generate_case_artifacts(case_id, patient_metadata, insurance_carrier, findings)

    decision = simulate_insurance_decision(
        primary["approval_likelihood_pct"], primary["insurance_threshold_met"]
    )
    next_steps = recommended_next_steps(decision["status"])

    return {
        "status": "success",
        "case_id": case_id,
        "patient_metadata": patient_metadata,
        "insurance_carrier_target": insurance_carrier,
        "extracted_medical_necessity_metrics": primary,
        "all_findings": findings,
        "insurance_decision": decision,
        "recommended_next_steps": next_steps,
        "generated_artifacts": {
            "letter_subject": artifacts["letter_subject"],
            "letter_body": artifacts["letter_body"],
        },
        "clinical_summary": artifacts["clinical_summary"],
        "medical_necessity_justification": artifacts["medical_necessity_justification"],
        "case_brief": artifacts["case_brief"],
    }


# --- Surgeon's Console API ---------------------------------------------------------


class AuthorizeRequest(BaseModel):
    subject_id: str
    clinical_indication: str
    insurance_carrier_target: str
    target_structure: str = "left_hippocampus"
    freesurfer_stats_path: str | None = None
    force_refresh: bool = False
    patient_age: int | None = None
    patient_gender: str | None = None
    referring_physician: str | None = None
    diagnosis_code: str | None = None
    urgency_level: str = "Routine"
    notes_to_reviewer: str | None = None
    job_id: str | None = None


@app.post("/api/v1/authorize")
def authorize(req: AuthorizeRequest) -> dict:
    job_id = req.job_id or uuid.uuid4().hex
    surgeon_jobs.set_state(job_id, "queued")
    start = time.perf_counter()

    payload = req.model_dump()
    cache_key = surgeon_cache.make_cache_key(payload)

    if not req.force_refresh:
        surgeon_jobs.set_state(job_id, "checking_cache")
        cached = surgeon_cache.get(cache_key)
        if cached is not None:
            surgeon_jobs.set_state(job_id, "done")
            result = dict(cached)
            result["telemetry"] = {
                **result.get("telemetry", {}),
                "processing_latency_ms": round((time.perf_counter() - start) * 1000, 1),
                "arize_trace_status": "skipped (cache hit)",
            }
            result["job_id"] = job_id
            return result

    surgeon_jobs.set_state(job_id, "calling_llm")
    case_metrics = surgeon_metrics.derive_metrics(req.subject_id, req.target_structure, req.freesurfer_stats_path)

    case_id = _generate_case_id()
    case_context = {
        "case_id": case_id,
        "subject_id": req.subject_id,
        "clinical_indication": req.clinical_indication,
        "insurance_carrier_target": req.insurance_carrier_target,
        "patient_age": req.patient_age,
        "patient_gender": req.patient_gender,
        "referring_physician": req.referring_physician,
        "diagnosis_code": req.diagnosis_code,
        "urgency_level": req.urgency_level,
        "notes_to_reviewer": req.notes_to_reviewer,
        "metrics": case_metrics,
    }

    surgeon_jobs.set_state(job_id, "building_letter")
    letter = generate_surgeon_letter(case_context)

    result = {
        "case_id": case_id,
        "extracted_medical_necessity_metrics": case_metrics,
        "letter": letter,
        "telemetry": {
            "processing_latency_ms": round((time.perf_counter() - start) * 1000, 1),
            "llm_confidence_score": round(case_metrics["approval_likelihood_pct"] / 100, 2),
            "arize_trace_status": "logged",
        },
        "job_id": job_id,
    }

    surgeon_cache.set(cache_key, result)
    surgeon_jobs.set_state(job_id, "done")
    return result


@app.get("/api/v1/jobs/{job_id}/state")
def job_state(job_id: str) -> dict:
    state = surgeon_jobs.get_state(job_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Unknown job_id")
    return {"job_id": job_id, **state}
