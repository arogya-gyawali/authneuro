"""
AuthNeuro API — Neurosurgical Prior Authorization & Appeals backend.

Pipeline: clabtoolkit → Agent Memory recall → LangCache → Claude → Agent Memory commit → Arize.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import ssl
import tempfile
import time
import unicodedata
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, urlparse
from xml.sax.saxutils import escape

import redis
import sentry_sdk
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import RedirectResponse, Response
from httpx import HTTPStatusError, TimeoutException
import httpx
from langcache import LangCache
from langcache.models.searchstrategy import SearchStrategy
from pydantic import BaseModel, ConfigDict, Field
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.starlette import StarletteIntegration

# Load backend/.env regardless of where uvicorn is launched from (repo root vs backend/).
_ENV_FILE = Path(__file__).resolve().parent / ".env"
load_dotenv(_ENV_FILE)

logger = logging.getLogger("authneuro")
logging.basicConfig(level=logging.INFO)
logger.info(
    "Environment bootstrap | env_file=%s exists=%s cwd=%s",
    _ENV_FILE,
    _ENV_FILE.exists(),
    os.getcwd(),
)

# ---------------------------------------------------------------------------
# Sentry — error monitoring & distributed tracing (do not remove)
# ---------------------------------------------------------------------------
sentry_sdk.init(
    dsn=os.getenv("SENTRY_DSN"),
    integrations=[
        FastApiIntegration(transaction_style="endpoint"),
        StarletteIntegration(transaction_style="endpoint"),
    ],
    traces_sample_rate=float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "1.0")),
    profiles_sample_rate=float(os.getenv("SENTRY_PROFILES_SAMPLE_RATE", "0.1")),
    environment=os.getenv("ENVIRONMENT", "development"),
    release=os.getenv("SENTRY_RELEASE", "authneuro@0.1.0"),
    send_default_pii=False,
)


def _sentry_diagnostics_status(*, transmit_test_message: bool = False) -> dict[str, Any]:
    """Inspect Sentry client binding and optionally emit a dashboard test message."""
    from sentry_sdk import Hub

    client = Hub.current.client
    is_active = client is not None and bool(client.options.get("dsn"))

    if is_active:
        dsn = str(client.options["dsn"])
        payload: dict[str, Any] = {
            "sentry_configured": True,
            "status": "Sentry SDK active with DSN configured",
            "dsn_configured": dsn[:25] + "...",
        }
        if transmit_test_message:
            event_id = sentry_sdk.capture_message(
                "AuthNeuro Sentry Integration Verified Live",
                level="info",
            )
            payload["status"] = "Transmitting diagnostics message..."
            payload["event_id"] = event_id
        return payload

    return {
        "sentry_configured": False,
        "status": (
            "Sentry SDK initialized as a structural fallback/no-op due to "
            "missing or empty SENTRY_DSN."
        ),
    }


def _log_sentry_startup_status() -> None:
    status = _sentry_diagnostics_status()
    message = (
        f"Sentry startup | configured={status['sentry_configured']} | "
        f"{status['status']}"
    )
    print(message)
    logger.info(message)
    if status.get("dsn_configured"):
        logger.info("Sentry DSN preview: %s", status["dsn_configured"])


_log_sentry_startup_status()

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
REDIS_JOB_PREFIX = "authneuro:job"
REDIS_CACHE_PREFIX = "authneuro:cache"
REDIS_PDF_PREFIX = "authneuro:pdf"
REDIS_CACHE_TTL_SECONDS = int(os.getenv("REDIS_CACHE_TTL_SECONDS", "3600"))
PipelineSource = Literal["redis_exact", "langcache_semantic", "claude_live", "placeholder"]
AgentMailStatus = Literal[
    "dispatched",
    "skipped_not_configured",
    "skipped_placeholder",
    "skipped_cached_response",
    "failed",
]
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-opus-4-7")
ARIZE_SPACE_KEY = os.getenv("ARIZE_SPACE_KEY")
ARIZE_SPACE_ID = os.getenv("ARIZE_SPACE_ID") or ARIZE_SPACE_KEY
ARIZE_API_KEY = os.getenv("ARIZE_API_KEY")
ARIZE_PROJECT_NAME = os.getenv("ARIZE_PROJECT_NAME", "authneuro")
LANGCACHE_HOST = os.getenv("LANGCACHE_HOST")
LANGCACHE_CACHE_ID = os.getenv("LANGCACHE_CACHE_ID")
LANGCACHE_API_KEY = os.getenv("LANGCACHE_API_KEY")
LANGCACHE_SIMILARITY_THRESHOLD = float(os.getenv("LANGCACHE_SIMILARITY_THRESHOLD", "0.9"))
AGENT_MEMORY_URL = os.getenv("AGENT_MEMORY_URL")
AGENT_MEMORY_STORE_ID = os.getenv("AGENT_MEMORY_STORE_ID")
AGENT_MEMORY_API_KEY = os.getenv("AGENT_MEMORY_API_KEY")
AGENT_MEMORY_ENABLED = os.getenv("AGENT_MEMORY_ENABLED", "false").lower() in ("1", "true", "yes")
AGENT_MEMORY_PLACEHOLDER_URL = "https://PASTE_YOUR_AGENT_MEMORY_ENDPOINT"
DEEPGRAM_API_KEY = os.getenv("DEEPGRAM_API_KEY")
DEEPGRAM_LISTEN_URL = "https://api.deepgram.com/v1/listen?model=nova-2-medical&smart_format=true&punctuate=true"
DEEPGRAM_ALLOWED_EXTENSIONS = {".mp3", ".wav", ".m4a", ".webm", ".ogg"}
DEEPGRAM_CONTENT_TYPES = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".webm": "audio/webm",
    ".ogg": "audio/ogg",
}
DEEPGRAM_FALLBACK_TRANSCRIPTION = (
    "Clinical dictation is temporarily unavailable. "
    "Please enter the clinical indication manually or retry shortly."
)
DEEPGRAM_MISSING_KEY_TRANSCRIPTION = (
    "Vocal dictation is not configured. Add DEEPGRAM_API_KEY to backend/.env to enable transcription."
)
AGENT_MAIL_API_BASE = os.getenv("AGENT_MAIL_API_BASE", "https://api.agentmail.to")
AGENT_MAIL_REVIEW_DOMAIN = os.getenv("AGENT_MAIL_REVIEW_DOMAIN", "authneuro.com")

# Insurance adjudication thresholds (mm thinning / % volume loss)
CORTICAL_THINNING_THRESHOLD_MM = float(os.getenv("CORTICAL_THINNING_THRESHOLD_MM", "0.15"))
VOLUME_LOSS_THRESHOLD_PCT = float(os.getenv("VOLUME_LOSS_THRESHOLD_PCT", "8.0"))

JobState = Literal["PROCESSING", "SUCCESS", "FAILED"]


def _strip_env(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip().strip('"').strip("'")
    return cleaned or None


def _resolve_redis_url() -> str:
    """
    Resolve Redis connection settings.

    Priority:
    1. REDIS_URL — single connection string (best for deploy platforms)
    2. REDIS_HOST + REDIS_PASSWORD (+ optional PORT, USERNAME, DB, TLS)
    3. Local fallback for dev without cloud credentials
    """
    explicit_url = _strip_env(os.getenv("REDIS_URL"))
    if explicit_url:
        # Tolerate pasting the full `redis-cli -u redis://...` command from Redis Cloud.
        if explicit_url.startswith("redis-cli"):
            parts = explicit_url.split()
            for part in parts:
                if part.startswith("redis://") or part.startswith("rediss://"):
                    explicit_url = part
                    break
        if not explicit_url.endswith("/0") and explicit_url.count("/") == 2:
            explicit_url = f"{explicit_url}/0"
        return explicit_url

    host = _strip_env(os.getenv("REDIS_HOST"))
    password = _strip_env(os.getenv("REDIS_PASSWORD"))
    if host and password:
        port = _strip_env(os.getenv("REDIS_PORT")) or "6379"
        username = _strip_env(os.getenv("REDIS_USERNAME")) or "default"
        db = _strip_env(os.getenv("REDIS_DB")) or "0"
        tls_setting = _strip_env(os.getenv("REDIS_TLS"))
        if tls_setting is None:
            use_tls = "redislabs.com" in host or "redis.cloud" in host
        else:
            use_tls = tls_setting.lower() in ("1", "true", "yes")
        scheme = "rediss" if use_tls else "redis"
        userinfo = f"{quote(username, safe='')}:{quote(password, safe='')}"
        return f"{scheme}://{userinfo}@{host}:{port}/{db}"

    return "redis://localhost:6379/0"


def _sanitize_redis_url_for_logs(url: str) -> str:
    """Redact credentials before writing Redis URLs to logs."""
    parsed = urlparse(url)
    host = parsed.hostname or "unknown-host"
    port = f":{parsed.port}" if parsed.port else ""
    db = parsed.path or "/0"
    return f"{parsed.scheme}://***@{host}{port}{db}"


def _redis_startup_error_hint(exc: Exception) -> str:
    message = str(exc)
    if "nodename nor servname provided" in message or "Name or service not known" in message:
        parsed = urlparse(REDIS_URL)
        host = parsed.hostname or "unknown-host"
        return (
            f"Redis DNS lookup failed for host '{host}'. "
            "The endpoint in backend/.env is missing or stale — copy the current "
            "Public endpoint from Redis Cloud (Database → Connect), or use local Redis: "
            "REDIS_URL=redis://localhost:6379/0"
        )
    if isinstance(exc, redis.TimeoutError) or "Timeout" in message:
        parsed = urlparse(REDIS_URL)
        host = parsed.hostname or "unknown-host"
        return (
            f"Redis timed out connecting to {host}. "
            "Common fixes: (1) Redis Cloud → your database → Configuration → "
            "turn OFF 'IP access control' or add your current public IP / 0.0.0.0/0; "
            "(2) re-copy REDIS_URL from Connect (eye icon) — URL only, not the redis-cli command; "
            "(3) for local dev, use REDIS_URL=redis://localhost:6379/0 with `brew services start redis`."
        )
    if isinstance(exc, redis.AuthenticationError) or "WRONGPASS" in message or "NOAUTH" in message:
        return (
            "Redis authentication failed — REDIS_URL password does not match Redis Cloud → Connect. "
            "Click the eye icon and paste only redis://default:PASSWORD@host:port/0"
        )
    return f"Redis unavailable at startup: {exc}"


REDIS_URL = _resolve_redis_url()


def _normalize_redis_url(url: str) -> str:
    """Accept redis-cli pastes and ensure a DB suffix for from_url."""
    cleaned = url.strip()
    if cleaned.startswith("redis-cli"):
        for part in cleaned.split():
            if part.startswith("redis://") or part.startswith("rediss://"):
                cleaned = part
                break
    if not cleaned.endswith("/0") and cleaned.count("/") == 2:
        cleaned = f"{cleaned}/0"
    return cleaned


def _describe_redis_target() -> str:
    """Human-readable, redacted connection target for logs."""
    explicit_url = _strip_env(os.getenv("REDIS_URL"))
    if explicit_url:
        return _sanitize_redis_url_for_logs(_normalize_redis_url(explicit_url))
    host = _strip_env(os.getenv("REDIS_HOST")) or "localhost"
    port = _strip_env(os.getenv("REDIS_PORT")) or "6379"
    db = _strip_env(os.getenv("REDIS_DB")) or "0"
    return f"redis://***@{host}:{port}/{db}"


def _redis_socket_kwargs() -> dict[str, float | int]:
    return {
        "decode_responses": True,
        "protocol": 2,
        "socket_connect_timeout": 5.0,
        "socket_timeout": 5.0,
    }


def _create_redis_client() -> redis.Redis:
    """
    Build a Redis client from env vars.

    Prefers REDIS_URL when set; otherwise uses discrete REDIS_HOST/PORT/PASSWORD
    (matches Redis Cloud console fields). Never hardcodes credentials.
    """
    explicit_url = _strip_env(os.getenv("REDIS_URL"))
    if explicit_url:
        return redis.Redis.from_url(
            _normalize_redis_url(explicit_url),
            **_redis_socket_kwargs(),
        )

    host = _strip_env(os.getenv("REDIS_HOST"))
    password = _strip_env(os.getenv("REDIS_PASSWORD"))
    port = int(_strip_env(os.getenv("REDIS_PORT")) or 6379)
    username = _strip_env(os.getenv("REDIS_USERNAME")) or "default"
    db = int(_strip_env(os.getenv("REDIS_DB")) or 0)
    tls_setting = _strip_env(os.getenv("REDIS_TLS"))
    use_ssl = tls_setting.lower() in ("1", "true", "yes") if tls_setting else False

    if host and password:
        kwargs: dict[str, Any] = {
            "host": host,
            "port": port,
            "username": username,
            "password": password,
            "db": db,
            **_redis_socket_kwargs(),
        }
        if use_ssl:
            kwargs["ssl"] = True
            kwargs["ssl_cert_reqs"] = ssl.CERT_NONE
        return redis.Redis(**kwargs)

    if host:
        return redis.Redis(host=host, port=port, db=db, **_redis_socket_kwargs())

    return redis.Redis(host="localhost", port=6379, db=0, **_redis_socket_kwargs())

# ---------------------------------------------------------------------------
# Arize AX — OpenTelemetry tracing (must run BEFORE `import anthropic`)
# ---------------------------------------------------------------------------
_arize_initialized = False


def _init_arize_ax() -> bool:
    """Register Arize OTLP exporter and auto-instrument Anthropic SDK calls."""
    global _arize_initialized

    space_id = _strip_env(ARIZE_SPACE_ID)
    api_key = _strip_env(ARIZE_API_KEY)
    if not space_id or not api_key:
        logger.info("Arize AX not configured — set ARIZE_SPACE_ID and ARIZE_API_KEY")
        return False

    try:
        from arize.otel import register
        from openinference.instrumentation.anthropic import AnthropicInstrumentor

        tracer_provider = register(
            space_id=space_id,
            api_key=api_key,
            project_name=_strip_env(ARIZE_PROJECT_NAME) or "authneuro",
        )
        AnthropicInstrumentor().instrument(tracer_provider=tracer_provider)
        _arize_initialized = True
        message = "Arize AX tracing initialized"
        print(message)
        logger.info(message)
        return True
    except Exception as exc:
        logger.warning("Arize AX initialization failed (non-fatal): %s", exc)
        return False


_init_arize_ax()

from anthropic import Anthropic


def _debug_anthropic_key_context() -> dict[str, Any]:
    """Safe diagnostics for ANTHROPIC_API_KEY resolution (never logs the secret)."""
    runtime_key = os.environ.get("ANTHROPIC_API_KEY")
    stripped = runtime_key.strip() if runtime_key else ""
    return {
        "module_level_key_set": bool(ANTHROPIC_API_KEY and ANTHROPIC_API_KEY.strip()),
        "runtime_key_set": bool(stripped),
        "runtime_key_length": len(stripped),
        "runtime_key_prefix": stripped[:7] if len(stripped) >= 7 else None,
        "env_file": str(_ENV_FILE),
        "env_file_exists": _ENV_FILE.exists(),
        "cwd": os.getcwd(),
    }


# ---------------------------------------------------------------------------
# Pydantic models — universal JSON contract
# ---------------------------------------------------------------------------
class PatientMetadata(BaseModel):
    subject_id: str
    clinical_indication: str
    patient_age: int | None = None
    patient_gender: str | None = None
    referring_physician: str | None = None
    diagnosis_code: str | None = None
    urgency_level: str | None = None
    notes_to_reviewer: str | None = None


class ExtractedMedicalNecessityMetrics(BaseModel):
    target_structure: str
    measured_cortical_thinning_mm: float
    structural_volume_loss_pct: float
    insurance_threshold_met: bool


class GeneratedArtifacts(BaseModel):
    letter_subject: str
    letter_body: str


class ComplianceTelemetry(BaseModel):
    arize_trace_status: str
    llm_confidence_score: float
    processing_latency_ms: int
    pipeline_source: PipelineSource = "claude_live"
    langcache_similarity: float | None = None
    agentmail_status: AgentMailStatus = "skipped_not_configured"
    agentmail_recipient: str | None = None
    agentmail_attachment: str | None = None


class AuthorizeResponse(BaseModel):
    status: Literal["success"] = "success"
    case_id: str
    patient_metadata: PatientMetadata
    extracted_medical_necessity_metrics: ExtractedMedicalNecessityMetrics
    insurance_carrier_target: str
    generated_artifacts: GeneratedArtifacts
    compliance_telemetry: ComplianceTelemetry


class AuthorizeRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    subject_id: str = Field(..., min_length=1, description="BIDS / FreeSurfer subject identifier")
    clinical_indication: str = Field(
        ...,
        min_length=1,
        description="Clinical indication driving prior-auth (e.g. refractory temporal lobe epilepsy)",
    )
    insurance_carrier_target: str = Field(..., min_length=1, description="Target payer for the appeal")
    target_structure: str = Field(
        default="left_hippocampus",
        description="Anatomical structure under review for medical necessity",
    )
    freesurfer_stats_path: str | None = Field(
        default=None,
        description="Optional path to FreeSurfer stats file for clabtoolkit parsing",
    )
    force_refresh: bool = Field(
        default=False,
        description="Bypass Redis cache and re-run the full pipeline",
    )
    job_id: str | None = Field(
        default=None,
        description="Optional client job id — used as case_id so the UI can poll /api/v1/jobs/{id}/state",
    )
    patient_age: int | None = Field(default=None, ge=0, le=120)
    patient_gender: str | None = None
    referring_physician: str | None = None
    diagnosis_code: str | None = None
    urgency_level: str | None = None
    notes_to_reviewer: str | None = None


class DictateResponse(BaseModel):
    transcription: str


# ---------------------------------------------------------------------------
# Redis client
# ---------------------------------------------------------------------------
redis_client: redis.Redis | None = None


@asynccontextmanager
async def lifespan(_: FastAPI):
    global redis_client
    redis_client = _create_redis_client()
    try:
        redis_client.ping()
        logger.info("Redis connection established at %s", _describe_redis_target())
    except (redis.ConnectionError, redis.TimeoutError, redis.AuthenticationError, OSError) as exc:
        logger.warning(_redis_startup_error_hint(exc))
    yield
    if redis_client is not None:
        redis_client.close()


app = FastAPI(
    title="AuthNeuro API",
    description="Enterprise neurosurgical prior authorization & appeals platform",
    version="0.1.0",
    lifespan=lifespan,
)


def _require_redis() -> redis.Redis:
    if redis_client is None:
        raise HTTPException(status_code=503, detail="Redis client not initialized")
    return redis_client


def _job_state_key(case_id: str) -> str:
    return f"{REDIS_JOB_PREFIX}:{case_id}:state"


def _job_cache_key(
    subject_id: str,
    carrier: str,
    clinical_indication: str,
    target_structure: str,
    freesurfer_stats_path: str | None = None,
) -> str:
    """Cache key includes clinical inputs so a new dictation does not replay an old letter."""
    fingerprint = "|".join(
        [
            clinical_indication.strip(),
            (target_structure or "").strip().lower(),
            (freesurfer_stats_path or "").strip(),
        ]
    )
    digest = hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()[:16]
    return f"{REDIS_CACHE_PREFIX}:{subject_id}:{carrier}:{digest}"


def _cache_lookup_params(request: AuthorizeRequest) -> tuple[str, str, str, str, str | None]:
    return (
        request.subject_id,
        request.insurance_carrier_target,
        request.clinical_indication,
        request.target_structure,
        request.freesurfer_stats_path,
    )


def _generate_case_id() -> str:
    year = datetime.now(timezone.utc).year
    suffix = uuid.uuid4().hex[:4].upper()
    return f"AUTH-{year}-{suffix}"


def set_job_state(case_id: str, state: JobState) -> None:
    client = _require_redis()
    client.set(_job_state_key(case_id), state, ex=REDIS_CACHE_TTL_SECONDS)


def get_job_state(case_id: str) -> JobState | None:
    client = _require_redis()
    value = client.get(_job_state_key(case_id))
    if value in ("PROCESSING", "SUCCESS", "FAILED"):
        return value  # type: ignore[return-value]
    return None


def cache_authorize_response(
    subject_id: str,
    carrier: str,
    clinical_indication: str,
    target_structure: str,
    payload: dict[str, Any],
    freesurfer_stats_path: str | None = None,
) -> None:
    client = _require_redis()
    client.setex(
        _job_cache_key(
            subject_id,
            carrier,
            clinical_indication,
            target_structure,
            freesurfer_stats_path,
        ),
        REDIS_CACHE_TTL_SECONDS,
        json.dumps(payload),
    )


def get_cached_authorize_response(
    subject_id: str,
    carrier: str,
    clinical_indication: str,
    target_structure: str,
    freesurfer_stats_path: str | None = None,
) -> dict[str, Any] | None:
    client = _require_redis()
    raw = client.get(
        _job_cache_key(
            subject_id,
            carrier,
            clinical_indication,
            target_structure,
            freesurfer_stats_path,
        )
    )
    if raw is None:
        return None
    return json.loads(raw)


def _patient_from_request(request: AuthorizeRequest) -> PatientMetadata:
    return PatientMetadata(
        subject_id=request.subject_id,
        clinical_indication=request.clinical_indication,
        patient_age=request.patient_age,
        patient_gender=request.patient_gender,
        referring_physician=request.referring_physician,
        diagnosis_code=request.diagnosis_code,
        urgency_level=request.urgency_level,
        notes_to_reviewer=request.notes_to_reviewer,
    )


def store_case_pdf(case_id: str, pdf_bytes: bytes) -> None:
    client = _require_redis()
    client.setex(
        f"{REDIS_PDF_PREFIX}:{case_id}",
        REDIS_CACHE_TTL_SECONDS,
        base64.b64encode(pdf_bytes).decode("ascii"),
    )


def get_case_pdf_bytes(case_id: str) -> bytes | None:
    client = _require_redis()
    raw = client.get(f"{REDIS_PDF_PREFIX}:{case_id}")
    if not raw:
        return None
    return base64.b64decode(raw)


def _clinical_context_block(patient: PatientMetadata) -> str:
    lines: list[str] = []
    if patient.patient_age is not None:
        lines.append(f"- Patient Age: {patient.patient_age}")
    if patient.patient_gender:
        lines.append(f"- Patient Gender: {patient.patient_gender}")
    if patient.referring_physician:
        lines.append(f"- Referring Physician: {patient.referring_physician}")
    if patient.diagnosis_code:
        lines.append(f"- Diagnosis Code (ICD-10): {patient.diagnosis_code}")
    if patient.urgency_level:
        lines.append(f"- Urgency Level: {patient.urgency_level}")
    if patient.notes_to_reviewer:
        lines.append(f"- Notes to Reviewer: {patient.notes_to_reviewer}")
    if not lines:
        return ""
    return "Additional Clinical Context:\n" + "\n".join(lines) + "\n\n"


# ---------------------------------------------------------------------------
# clabtoolkit — structural metric extraction
# ---------------------------------------------------------------------------
NORMATIVE_HIPPOCAMPUS_VOLUME_MM3 = float(
    os.getenv("NORMATIVE_HIPPOCAMPUS_VOLUME_MM3", "3800")
)


class MetricsParseError(ValueError):
    """FreeSurfer .stats morphometry could not be extracted."""

    def __init__(self, message: str, *, stats_path: str | None = None) -> None:
        super().__init__(message)
        self.stats_path = stats_path

_STRUCTURE_ROW_ALIASES: dict[str, list[str]] = {
    "left_hippocampus": ["left-hippocampus", "left_hippocampus", "left hippocampus"],
    "right_hippocampus": ["right-hippocampus", "right_hippocampus", "right hippocampus"],
    "left_amygdala": ["left-amygdala", "left_amygdala"],
    "right_amygdala": ["right-amygdala", "right_amygdala"],
}

_APARC_THICKNESS_PROXY: dict[str, list[str]] = {
    "left_hippocampus": ["entorhinal", "parahippocampal", "temporalpole", "middletemporal"],
    "right_hippocampus": ["entorhinal", "parahippocampal", "temporalpole", "middletemporal"],
}

# FreeSurfer aseg.mgz / aseg.nii.gz integer label codes
_FREESURFER_ASEG_CODES: dict[str, int] = {
    "left_hippocampus": 17,
    "right_hippocampus": 53,
    "left_amygdala": 18,
    "right_amygdala": 54,
}

_ASEG_NAME_HINTS: dict[str, list[str]] = {
    "left_hippocampus": ["Left-Hippocampus", "left-hippocampus", "left hippocampus"],
    "right_hippocampus": ["Right-Hippocampus", "right-hippocampus", "right hippocampus"],
}


def _is_nifti_segmentation_path(path: Path) -> bool:
    lowered = path.name.lower()
    return lowered.endswith((".nii", ".nii.gz", ".mgz", ".img", ".img.gz"))


def _volume_loss_pct_from_mm3(volume_mm3: float) -> float:
    return max(
        0.0,
        (NORMATIVE_HIPPOCAMPUS_VOLUME_MM3 - volume_mm3) / NORMATIVE_HIPPOCAMPUS_VOLUME_MM3 * 100.0,
    )


def _thickness_proxy_from_volume_loss(volume_loss_pct: float) -> float:
    """Mesial temporal thickness proxy when only a subcortical segmentation volume is available."""
    return round(0.10 + min(volume_loss_pct, 25.0) * 0.006, 3)


def _parse_nifti_segmentation_file(
    seg_path: str,
    target_structure: str,
) -> dict[str, float | str]:
    """
  Extract regional volume from a labeled NIfTI (e.g. FreeSurfer ``aseg.nii.gz``) via clabtoolkit.

  Cortical thickness is not present in subcortical segmentations; we derive a conservative
  mesial temporal thickness proxy from the measured volume loss for payer-facing KPIs.
    """
    try:
        import clabtoolkit.parcellationtools as cltparc  # type: ignore[import-untyped]
    except ImportError as exc:
        raise ValueError("clabtoolkit is required for NIfTI segmentation parsing") from exc

    structure_key = _normalize_structure_key(target_structure)
    aseg_code = _FREESURFER_ASEG_CODES.get(structure_key)
    name_hints = _ASEG_NAME_HINTS.get(structure_key, [target_structure])

    parc = cltparc.Parcellation(seg_path)
    volume_table = None
    if aseg_code is not None:
        volume_table, _ = parc.compute_volume_table(
            include_by_code=[aseg_code],
            include_global=False,
        )
    if volume_table is None or volume_table.empty:
        for hint in name_hints:
            try:
                volume_table, _ = parc.compute_volume_table(
                    include_by_name=[hint],
                    include_global=False,
                )
                if volume_table is not None and not volume_table.empty:
                    break
            except (ValueError, KeyError, TypeError):
                continue

    if volume_table is None or volume_table.empty:
        raise ValueError(
            f"Could not locate '{target_structure}' in segmentation volume {seg_path}"
        )

    row = volume_table.iloc[0]
    region_label = str(row.get("Region", target_structure))
    raw_value = float(row["Value"])
    units = str(row.get("Units", "mm3")).lower()
    if units == "cm3":
        volume_mm3 = raw_value * 1000.0
    elif units == "mm3":
        volume_mm3 = raw_value
    else:
        # clabtoolkit reports cm³ for labeled NIfTI; treat unknown units as mm³.
        volume_mm3 = raw_value if raw_value > 100 else raw_value * 1000.0

    volume_loss_pct = _volume_loss_pct_from_mm3(volume_mm3)
    thinning_mm = _thickness_proxy_from_volume_loss(volume_loss_pct)

    return {
        "StructureName": region_label,
        "MeanThickness": thinning_mm,
        "volume_mm3": volume_mm3,
        "volume_loss_pct": volume_loss_pct,
    }


def _normalize_structure_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def _structure_aliases(target_structure: str) -> list[str]:
    key = _normalize_structure_key(target_structure)
    aliases = {_normalize_structure_key(target_structure), key}
    aliases.update(_normalize_structure_key(a) for a in _STRUCTURE_ROW_ALIASES.get(key, []))
    if "hippocampus" in key:
        if key.startswith("left") or "left" in key:
            aliases.add("left_hippocampus")
        if key.startswith("right") or "right" in key:
            aliases.add("right_hippocampus")
    return list(aliases)


def _row_matches_structure(row_name: str, target_structure: str) -> bool:
    normalized_row = _normalize_structure_key(row_name)
    return normalized_row in _structure_aliases(target_structure) or any(
        alias in normalized_row for alias in _structure_aliases(target_structure)
    )


def _parse_stats_table(path: str) -> tuple[list[str], list[list[str]]]:
    """Return (headers, rows) from a FreeSurfer ASCII .stats export."""
    headers: list[str] = []
    rows: list[list[str]] = []
    for raw_line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if not parts:
            continue
        if not headers:
            headers = parts
            continue
        if parts[0].lower() == "measure":
            continue
        rows.append(parts)
    return headers, rows


def _column_index(headers: list[str], *candidates: str) -> int | None:
    lowered = [h.lower() for h in headers]
    for candidate in candidates:
        candidate_lower = candidate.lower()
        for idx, header in enumerate(lowered):
            if candidate_lower in header:
                return idx
    return None


def _parse_freesurfer_stats_file(
    stats_path: str,
    target_structure: str,
) -> dict[str, float | str]:
    """
    Extract morphometric values from a FreeSurfer .stats text export.

    clabtoolkit integrates with FreeSurfer *outputs* (stats tables, subject trees,
    surfaces) — it does not run segmentation on a raw scanner DICOM/NIfTI in this API path.
    """
    headers, rows = _parse_stats_table(stats_path)
    if not rows:
        raise ValueError(f"No tabular data found in FreeSurfer stats file: {stats_path}")

    name_idx = 0
    thick_idx = _column_index(headers, "thickavg", "meanthickness", "thickness")
    volume_idx = _column_index(headers, "volume_mm3", "volume", "grayvol")

    structure_label = target_structure
    thinning_mm = 0.0
    volume_mm3: float | None = None

    for row in rows:
        if len(row) <= name_idx:
            continue
        row_name = row[name_idx]
        if _row_matches_structure(row_name, target_structure):
            structure_label = row_name
            if thick_idx is not None and thick_idx < len(row):
                thinning_mm = float(row[thick_idx])
            if volume_idx is not None and volume_idx < len(row):
                volume_mm3 = float(row[volume_idx])
            break

    if volume_mm3 is None and thick_idx is not None:
        proxies = _APARC_THICKNESS_PROXY.get(_normalize_structure_key(target_structure), [])
        for row in rows:
            row_name = row[name_idx]
            if any(proxy in _normalize_structure_key(row_name) for proxy in proxies):
                structure_label = row_name
                if thick_idx < len(row):
                    thinning_mm = float(row[thick_idx])
                if volume_idx is not None and volume_idx < len(row):
                    volume_mm3 = float(row[volume_idx])
                break

    if volume_mm3 is None:
        raise ValueError(
            f"Could not locate '{target_structure}' (or mesial temporal proxy) in {stats_path}"
        )

    if thinning_mm <= 0 and thick_idx is not None:
        for row in rows:
            row_name = row[name_idx]
            if any(token in _normalize_structure_key(row_name) for token in ("entorhinal", "parahippocampal")):
                if thick_idx < len(row):
                    thinning_mm = float(row[thick_idx])
                    break

    volume_loss_pct = _volume_loss_pct_from_mm3(volume_mm3)
    if thinning_mm <= 0:
        thinning_mm = _thickness_proxy_from_volume_loss(volume_loss_pct)

    return {
        "StructureName": structure_label,
        "MeanThickness": thinning_mm,
        "volume_mm3": volume_mm3,
        "volume_loss_pct": volume_loss_pct,
    }


def _extract_metrics_from_freesurfer_subject_dir(
    subject_dir: str,
    subject_id: str,
    target_structure: str,
) -> dict[str, float | str] | None:
    """Use clabtoolkit tabular export when a full FreeSurfer subject folder is available."""
    try:
        import clabtoolkit.freesurfertools as cltfree  # type: ignore[import-untyped]
    except ImportError:
        return None

    subj_name = Path(subject_dir).name
    parent_dir = str(Path(subject_dir).parent)
    try:
        table = cltfree.create_individual_freesurfer_table(subj_name, subjs_dir=parent_dir)
    except Exception as exc:
        logger.warning("clabtoolkit subject table failed for %s: %s", subject_dir, exc)
        return None

    if table is None or table.empty:
        return None

    # Prefer explicit hippocampal volume columns when present in the morphometry table.
    lowered_cols = {str(col).lower(): col for col in table.columns}
    volume_col = next(
        (lowered_cols[c] for c in lowered_cols if "hippocampus" in c and "volume" in c),
        None,
    )
    thick_col = next(
        (lowered_cols[c] for c in lowered_cols if "thickness" in c or "thick" in c),
        None,
    )
    if volume_col is None:
        return None

    volume_mm3 = float(table[volume_col].iloc[0])
    thinning_mm = float(table[thick_col].iloc[0]) if thick_col is not None else 0.12
    volume_loss_pct = _volume_loss_pct_from_mm3(volume_mm3)
    return {
        "StructureName": target_structure,
        "MeanThickness": thinning_mm,
        "volume_mm3": volume_mm3,
        "volume_loss_pct": volume_loss_pct,
    }


def _parse_imaging_upload_file(upload_path: Path, target_structure: str) -> dict[str, float | str]:
    if upload_path.is_dir():
        parsed = _extract_metrics_from_freesurfer_subject_dir(
            str(upload_path),
            "upload",
            target_structure,
        )
        if parsed is None:
            raise ValueError(f"Could not read FreeSurfer subject directory: {upload_path}")
        return parsed
    if _is_nifti_segmentation_path(upload_path):
        return _parse_nifti_segmentation_file(str(upload_path), target_structure)
    return _parse_freesurfer_stats_file(str(upload_path), target_structure)


def extract_structural_metrics(
    subject_id: str,
    target_structure: str,
    freesurfer_stats_path: str | None = None,
) -> ExtractedMedicalNecessityMetrics:
    """
    Parse cortical thickness and volumetric deltas from FreeSurfer ``.stats`` output.

    Raises ``MetricsParseError`` when a stats path is provided but morphometry cannot
    be extracted. Mock metrics are never used for clinical authorization paths.
    """
    structure = target_structure
    parsed: dict[str, float | str] | None = None
    parse_error: str | None = None
    stats_path = (freesurfer_stats_path or "").strip()

    if stats_path and os.path.isfile(stats_path):
        try:
            parsed = _parse_imaging_upload_file(Path(stats_path), target_structure)
        except (OSError, ValueError) as exc:
            parse_error = str(exc)
            logger.warning("Imaging parse failed for %s: %s", stats_path, exc)
    elif stats_path and os.path.isdir(stats_path):
        try:
            parsed = _parse_imaging_upload_file(Path(stats_path), target_structure)
        except (OSError, ValueError) as exc:
            parse_error = str(exc)
            logger.warning("Imaging parse failed for %s: %s", stats_path, exc)
    elif stats_path:
        raise MetricsParseError(
            f"FreeSurfer .stats file not found: {stats_path}",
            stats_path=stats_path,
        )
    else:
        raise MetricsParseError(
            "FreeSurfer .stats morphometry file is required.",
            stats_path=None,
        )

    if not parsed:
        detail = (
            parse_error
            or f"Could not extract '{target_structure}' morphometry from the provided .stats file."
        )
        raise MetricsParseError(detail, stats_path=stats_path or None)

    structure = str(parsed.get("StructureName", target_structure))
    thinning_mm = float(parsed.get("MeanThickness", 0.0))
    volume_loss_pct = float(parsed.get("volume_loss_pct", 0.0))
    logger.info(
        "clabtoolkit imaging metrics parsed | subject=%s structure=%s thinning=%.3f loss=%.2f%%",
        subject_id,
        structure,
        thinning_mm,
        volume_loss_pct,
    )

    threshold_met = (
        thinning_mm >= CORTICAL_THINNING_THRESHOLD_MM
        and volume_loss_pct >= VOLUME_LOSS_THRESHOLD_PCT
    )

    return ExtractedMedicalNecessityMetrics(
        target_structure=structure,
        measured_cortical_thinning_mm=round(thinning_mm, 3),
        structural_volume_loss_pct=round(volume_loss_pct, 2),
        insurance_threshold_met=threshold_met,
    )


def _clabtoolkit_mock_metrics(subject_id: str, target_structure: str) -> tuple[float, float]:
    """Legacy demo helper — not used in authorize or /metrics/extract paths."""
    seed = hash(f"{subject_id}:{target_structure}") % 10_000
    thinning_mm = 0.08 + (seed % 250) / 1000.0  # 0.08 – 0.33 mm
    volume_loss_pct = 3.0 + (seed % 180) / 10.0  # 3.0 – 20.9 %
    return thinning_mm, volume_loss_pct


FS_STATS_UPLOAD_DIR = Path(tempfile.gettempdir()) / "authneuro_freesurfer"
FS_STATS_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def _upload_filename_suffix(filename: str | None) -> str:
    name = (filename or "upload.stats").lower()
    for ext in (".nii.gz", ".img.gz", ".nii", ".mgz", ".stats", ".txt"):
        if name.endswith(ext):
            return ext
    return Path(filename or "upload.stats").suffix or ".stats"


def _require_freesurfer_stats_path(stats_path: str | None) -> str:
    cleaned = (stats_path or "").strip()
    if not cleaned or not os.path.isfile(cleaned):
        raise HTTPException(
            status_code=422,
            detail="Upload required: FreeSurfer .stats morphometry file (e.g. aseg.stats).",
        )
    if not cleaned.lower().endswith(".stats"):
        raise HTTPException(
            status_code=422,
            detail="A FreeSurfer .stats morphometry file is required.",
        )
    return cleaned


async def _persist_uploaded_stats_file(upload: UploadFile) -> str:
    """Write an uploaded FreeSurfer morphometry export to disk for parsing."""
    raw = await upload.read()
    if not raw:
        raise HTTPException(status_code=422, detail="Uploaded stats file is empty.")
    suffix = _upload_filename_suffix(upload.filename)
    dest = FS_STATS_UPLOAD_DIR / f"{uuid.uuid4().hex}{suffix}"
    dest.write_bytes(raw)
    return str(dest)


# ---------------------------------------------------------------------------
# LangCache — semantic LLM response caching
# ---------------------------------------------------------------------------
def _create_langcache_client() -> LangCache | None:
    """Initialize Redis LangCache client when sponsor credentials are present."""
    if not LANGCACHE_HOST or not LANGCACHE_CACHE_ID or not LANGCACHE_API_KEY:
        logger.info("LangCache not configured — skipping semantic cache layer")
        return None

    return LangCache(
        server_url=LANGCACHE_HOST.strip().strip('"'),
        api_key=LANGCACHE_API_KEY.strip().strip('"'),
        cache_id=LANGCACHE_CACHE_ID.strip().strip('"'),
    )


def _build_semantic_cache_prompt(
    *,
    patient: PatientMetadata,
    metrics: ExtractedMedicalNecessityMetrics,
    insurance_carrier: str,
) -> str:
    """
    Canonical semantic cache key for LMN generation.

    Excludes case_id so similar clinical profiles can share cached letters.
    """
    return (
        f"Clinical Indication: {patient.clinical_indication}\n"
        f"Insurance Carrier: {insurance_carrier}\n"
        f"Target Structure: {metrics.target_structure}\n"
        f"Measured Cortical Thinning (mm): {metrics.measured_cortical_thinning_mm}\n"
        f"Structural Volume Loss (%): {metrics.structural_volume_loss_pct}\n"
        f"Insurance Threshold Met: {metrics.insurance_threshold_met}"
    )


def _langcache_hit_log(entry_similarity: float) -> None:
    message = f"LangCache SEMANTIC HIT! similarity={entry_similarity:.4f}"
    print(message)
    logger.info(message)


def _langcache_miss_log() -> None:
    message = "LangCache Miss"
    print(message)
    logger.info(message)


def _search_langcache(
    client: LangCache,
    semantic_prompt: str,
) -> tuple[GeneratedArtifacts, float] | None:
    """Return cached LMN artifacts and similarity on semantic hit, else None."""
    try:
        result = client.search(
            prompt=semantic_prompt,
            search_strategies=[SearchStrategy.SEMANTIC],
            similarity_threshold=LANGCACHE_SIMILARITY_THRESHOLD,
            max_results=1,
        )
    except Exception as exc:
        sentry_sdk.capture_exception(exc)
        logger.warning("LangCache search failed — falling back to Claude: %s", exc)
        return None

    if not result.data:
        return None

    entry = result.data[0]
    try:
        payload = json.loads(entry.response)
        artifacts = GeneratedArtifacts(
            letter_subject=payload["letter_subject"],
            letter_body=payload["letter_body"],
        )
        return artifacts, entry.similarity
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        logger.warning("LangCache entry payload invalid — treating as miss: %s", exc)
        return None


def _store_langcache(
    client: LangCache,
    semantic_prompt: str,
    artifacts: GeneratedArtifacts,
) -> None:
    """Persist successful Claude output for future semantic reuse."""
    try:
        client.set(
            prompt=semantic_prompt,
            response=json.dumps(
                {
                    "letter_subject": artifacts.letter_subject,
                    "letter_body": artifacts.letter_body,
                }
            ),
        )
        logger.info("LangCache stored new LMN response")
    except Exception as exc:
        sentry_sdk.capture_exception(exc)
        logger.warning("LangCache store failed (non-fatal): %s", exc)


# ---------------------------------------------------------------------------
# Redis Agent Memory — patient context recall & session persistence
# ---------------------------------------------------------------------------
def _is_agent_memory_configured() -> bool:
    if not AGENT_MEMORY_ENABLED:
        return False
    url = _strip_env(AGENT_MEMORY_URL)
    store_id = _strip_env(AGENT_MEMORY_STORE_ID)
    api_key = _strip_env(AGENT_MEMORY_API_KEY)
    if not url or not store_id or not api_key:
        return False
    if url.upper() == AGENT_MEMORY_PLACEHOLDER_URL or "PASTE_YOUR" in url.upper():
        return False
    return True


def _agent_memory_headers() -> dict[str, str]:
    api_key = _strip_env(AGENT_MEMORY_API_KEY)
    if not api_key:
        raise RuntimeError("AGENT_MEMORY_API_KEY is not configured")
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "accept": "application/json",
    }


def _agent_memory_store_base() -> str:
    base_url = _strip_env(AGENT_MEMORY_URL)
    store_id = _strip_env(AGENT_MEMORY_STORE_ID)
    if not base_url or not store_id:
        raise RuntimeError("Agent Memory URL or store ID is not configured")
    return f"{base_url.rstrip('/')}/v1/stores/{store_id}"


def _agent_memory_session_id(subject_id: str) -> str:
    return f"authneuro-{subject_id}"


def _pipeline_log(message: str) -> None:
    print(message)
    logger.info(message)


def _parse_agent_memory_search_results(payload: dict[str, Any]) -> list[str]:
    memories = payload.get("memories")
    if memories is None and isinstance(payload.get("data"), dict):
        memories = payload["data"].get("memories")
    if not isinstance(memories, list):
        return []

    texts: list[str] = []
    for memory in memories:
        if not isinstance(memory, dict):
            continue
        text = memory.get("text")
        if text:
            texts.append(str(text))
    return texts


def recall_agent_memory(subject_id: str) -> str:
    """
    Query Redis Agent Memory for prior denials, appeals, and clinician notes
    associated with this patient (ownerId = subject_id).
    """
    if not _is_agent_memory_configured():
        logger.info("Agent Memory not configured — skipping recall")
        return ""

    search_url = f"{_agent_memory_store_base()}/long-term-memory/search"
    search_body = {
        "text": (
            f"prior authorization denials appeals clinician notes insurance history "
            f"for patient {subject_id}"
        ),
        "filter": {"ownerId": {"eq": subject_id}},
        "limit": 5,
    }

    try:
        response = httpx.post(
            search_url,
            headers=_agent_memory_headers(),
            json=search_body,
            timeout=30.0,
        )
        response.raise_for_status()
        memory_texts = _parse_agent_memory_search_results(response.json())
    except (HTTPStatusError, TimeoutException, httpx.HTTPError, ValueError) as exc:
        sentry_sdk.capture_exception(exc)
        logger.warning("Agent Memory recall failed — continuing without history: %s", exc)
        return ""

    if not memory_texts:
        _pipeline_log("Agent Memory Recall Empty")
        return ""

    context = "\n".join(f"- {text}" for text in memory_texts)
    _pipeline_log(f"Agent Memory Recall Success | subject={subject_id} memories={len(memory_texts)}")
    return context


def _build_claude_system_prompt(agent_memory_context: str) -> str:
    base = (
        "You are an attending epileptologist drafting a Letter of Medical Necessity for "
        "insurance prior authorization. Write in a clear, professional physician voice — "
        "concise and persuasive (roughly 600–900 words), not legal memorandum style.\n\n"
        "Rules:\n"
        "- Cite ONLY the verified structural neuroimaging metrics provided in the user message "
        "for all volumetric and laterality claims.\n"
        "- Use the clinical indication for seizure history, medication trials, and functional "
        "impact — not as a second source of imaging numbers.\n"
        "- If the clinical narrative conflicts with verified metrics, silently follow the "
        "verified metrics. Never mention discrepancies, reconciliation, pipeline flags, or "
        "internal QA notices in the letter.\n"
        "- Do not cite ERISA, CFR, or lengthy statutory boilerplate.\n"
        "- Do not include bracket placeholders — write complete header fields using "
        "[DATE], [TREATING PHYSICIAN NAME, MD/DO], [INSTITUTION NAME], [CASE ID], etc. "
        "exactly as bracket tokens so downstream systems can fill them.\n"
        "- Never invent member IDs, CPT codes, or credentials not provided."
    )
    if not agent_memory_context.strip():
        return base

    return (
        f"{base}\n\n"
        "=== Patient Historical Context (Redis Agent Memory) ===\n"
        f"{agent_memory_context.strip()}\n"
        "=== End Historical Context ===\n"
        "Incorporate relevant prior appeals when helpful. Do not invent facts beyond the "
        "metrics and history above."
    )


def _build_agent_memory_fact(
    *,
    subject_id: str,
    case_id: str,
    insurance_carrier: str,
    metrics: ExtractedMedicalNecessityMetrics,
) -> str:
    threshold_status = "met" if metrics.insurance_threshold_met else "not met"
    return (
        f"Patient {subject_id} has {insurance_carrier} prior authorization activity on "
        f"{metrics.target_structure} metrics "
        f"(cortical thinning {metrics.measured_cortical_thinning_mm} mm, "
        f"volume loss {metrics.structural_volume_loss_pct}%, insurance threshold {threshold_status}) "
        f"documented in case {case_id}."
    )


def commit_agent_memory(
    *,
    subject_id: str,
    case_id: str,
    insurance_carrier: str,
    metrics: ExtractedMedicalNecessityMetrics,
    semantic_prompt: str,
    artifacts: GeneratedArtifacts,
) -> None:
    """Persist session interaction and extracted episodic fact to Agent Memory."""
    if not _is_agent_memory_configured():
        logger.info("Agent Memory not configured — skipping commit")
        return

    _pipeline_log(f"Committing to Agent Memory | subject={subject_id} case={case_id}")
    store_base = _agent_memory_store_base()
    session_id = _agent_memory_session_id(subject_id)
    headers = _agent_memory_headers()
    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    session_events = [
        {
            "sessionId": session_id,
            "actorId": subject_id,
            "role": "USER",
            "content": [{"text": semantic_prompt}],
            "createdAt": now_iso,
            "metadata": {
                "case_id": case_id,
                "carrier": insurance_carrier,
                "source": "authneuro-authorize",
            },
        },
        {
            "sessionId": session_id,
            "actorId": "authneuro",
            "role": "ASSISTANT",
            "content": [{"text": artifacts.letter_body}],
            "createdAt": now_iso,
            "metadata": {
                "case_id": case_id,
                "letter_subject": artifacts.letter_subject,
                "source": "authneuro-authorize",
            },
        },
    ]

    long_term_payload = {
        "memories": [
            {
                "text": _build_agent_memory_fact(
                    subject_id=subject_id,
                    case_id=case_id,
                    insurance_carrier=insurance_carrier,
                    metrics=metrics,
                ),
                "memoryType": "episodic",
                "sessionId": session_id,
                "ownerId": subject_id,
            }
        ]
    }

    try:
        with httpx.Client(timeout=30.0) as client:
            for event in session_events:
                event_response = client.post(
                    f"{store_base}/session-memory/events",
                    headers=headers,
                    json=event,
                )
                event_response.raise_for_status()

            memory_response = client.post(
                f"{store_base}/long-term-memory/",
                headers=headers,
                json=long_term_payload,
            )
            memory_response.raise_for_status()

        _pipeline_log(f"Agent Memory Commit Success | subject={subject_id} case={case_id}")
    except (HTTPStatusError, TimeoutException, httpx.HTTPError) as exc:
        sentry_sdk.capture_exception(exc)
        logger.warning("Agent Memory commit failed (non-fatal): %s", exc)


# ---------------------------------------------------------------------------
# Anthropic — Letter of Medical Necessity synthesis (placeholder integration)
# ---------------------------------------------------------------------------
def generate_letter_of_medical_necessity(
    *,
    case_id: str,
    patient: PatientMetadata,
    metrics: ExtractedMedicalNecessityMetrics,
    insurance_carrier: str,
    force_refresh: bool = False,
) -> tuple[GeneratedArtifacts, float, PipelineSource, float | None]:
    """
    Invoke Claude Sonnet to produce a formal Letter of Medical Necessity.

    Returns (artifacts, confidence, pipeline_source, langcache_similarity).
    """
    # Step 1 — Agent Memory recall (before Claude / LangCache)
    agent_memory_context = recall_agent_memory(patient.subject_id)
    claude_system_prompt = _build_claude_system_prompt(agent_memory_context)

    semantic_prompt = _build_semantic_cache_prompt(
        patient=patient,
        metrics=metrics,
        insurance_carrier=insurance_carrier,
    )
    langcache_client = _create_langcache_client()

    # Step 2 — LangCache semantic search (before Claude)
    if langcache_client and not force_refresh:
        cache_result = _search_langcache(langcache_client, semantic_prompt)
        if cache_result is not None:
            cached_artifacts, similarity = cache_result
            _langcache_hit_log(similarity)
            return cached_artifacts, 0.86, "langcache_semantic", similarity
        _langcache_miss_log()
    elif langcache_client and force_refresh:
        logger.info("LangCache bypassed — force_refresh=true")

    prompt = _build_lmn_prompt(
        case_id=case_id,
        patient=patient,
        metrics=metrics,
        insurance_carrier=insurance_carrier,
    )

    # Read at call-time — module-level ANTHROPIC_API_KEY is only a startup snapshot.
    anthropic_key = os.environ.get("ANTHROPIC_API_KEY")
    key_debug = _debug_anthropic_key_context()
    logger.info("Anthropic key resolution: %s", key_debug)

    if not anthropic_key or not anthropic_key.strip():
        logger.warning(
            "ANTHROPIC_API_KEY missing at runtime — placeholder LMN path "
            "(module_level_key_set=%s runtime_key_set=%s env_file_exists=%s)",
            key_debug["module_level_key_set"],
            key_debug["runtime_key_set"],
            key_debug["env_file_exists"],
        )
        return _placeholder_lmn(case_id, patient, metrics, insurance_carrier), 0.72, "placeholder", None

    logger.info(
        "Invoking Claude live synthesis | model=%s key_length=%d",
        ANTHROPIC_MODEL,
        len(anthropic_key.strip()),
    )

    try:
        client = Anthropic(api_key=anthropic_key.strip())
        message = client.messages.create(
            model=ANTHROPIC_MODEL,
            max_tokens=2048,
            system=claude_system_prompt,
            messages=[{"role": "user", "content": prompt}],
        )

        raw_text = message.content[0].text if message.content else ""
        subject, body = _parse_lmn_response(raw_text, case_id, patient, insurance_carrier)
        confidence = _estimate_llm_confidence(metrics, raw_text)
        artifacts = GeneratedArtifacts(letter_subject=subject, letter_body=body)

        # Step 3 — persist on LangCache miss (fresh Claude synthesis)
        if langcache_client:
            _store_langcache(langcache_client, semantic_prompt, artifacts)

        commit_agent_memory(
            subject_id=patient.subject_id,
            case_id=case_id,
            insurance_carrier=insurance_carrier,
            metrics=metrics,
            semantic_prompt=semantic_prompt,
            artifacts=artifacts,
        )

        return artifacts, confidence, "claude_live", None

    except Exception as exc:
        sentry_sdk.capture_exception(exc)
        logger.exception("Anthropic LMN generation failed for case=%s", case_id)
        raise HTTPException(
            status_code=502,
            detail=f"LLM synthesis failed: {exc}",
        ) from exc


def _build_lmn_prompt(
    *,
    case_id: str,
    patient: PatientMetadata,
    metrics: ExtractedMedicalNecessityMetrics,
    insurance_carrier: str,
) -> str:
    context_block = _clinical_context_block(patient)
    letter_case_id = _letter_case_reference(case_id)
    structure_label = metrics.target_structure.replace("_", " ").title()
    payer_name = insurance_carrier.replace("_", " ").title()

    if metrics.insurance_threshold_met:
        threshold_guidance = (
            "The verified metrics MEET automated payer thresholds. Lead with objective "
            "imaging evidence and standard-of-care indication for presurgical evaluation."
        )
    else:
        threshold_guidance = (
            "The verified metrics are BELOW automated payer thresholds. Build a focused "
            "counter-argument: drug-resistant epilepsy per ILAE criteria, clinical correlation "
            "with the measured structural findings, and why individualized review is warranted. "
            "Keep this to one short paragraph — do not dwell on the automated flag or apologize "
            "for the numbers."
        )

    return f"""Draft a Letter of Medical Necessity for prior authorization.

Case reference: {letter_case_id}
Patient / subject ID: {patient.subject_id}
Insurance carrier: {payer_name}
Clinical history (seizure semiology, AED trials, cognitive/functional impact — do NOT treat
imaging numbers in this block as authoritative if they differ from verified metrics below):
{patient.clinical_indication}

{context_block}Verified structural neuroimaging metrics (authoritative — cite these exclusively):
- Target structure: {structure_label}
- Cortical thinning: {metrics.measured_cortical_thinning_mm} mm
- Structural volume loss: {metrics.structural_volume_loss_pct}%

{threshold_guidance}

Structure the letter as:
1. Header block with bracket tokens: [DATE], [TREATING PHYSICIAN NAME, MD/DO], [INSTITUTION NAME],
   [Address], [Phone / Fax], patient ID, Case ID {letter_case_id}, carrier {payer_name},
   and [SPECIFY REQUESTED PROCEDURE/SERVICE].
2. Brief introduction (2–3 sentences).
3. Clinical background from the history above (no conflicting imaging stats).
4. Neuroimaging findings — bullet the three verified metrics.
5. Medical necessity argument (2–3 short paragraphs).
6. Closing request and physician signature line.

Format your response exactly as:
SUBJECT: <one-line subject>
BODY:
<letter text>"""


def _parse_lmn_response(
    raw_text: str,
    case_id: str,
    patient: PatientMetadata,
    insurance_carrier: str,
) -> tuple[str, str]:
    if "SUBJECT:" in raw_text and "BODY:" in raw_text:
        _, remainder = raw_text.split("SUBJECT:", 1)
        subject_part, body_part = remainder.split("BODY:", 1)
        return subject_part.strip(), body_part.strip()

    return (
        f"Letter of Medical Necessity — {patient.subject_id} ({case_id})",
        raw_text.strip(),
    )


def _placeholder_lmn(
    case_id: str,
    patient: PatientMetadata,
    metrics: ExtractedMedicalNecessityMetrics,
    insurance_carrier: str,
) -> GeneratedArtifacts:
    threshold_language = (
        "exceeds payer-defined structural degeneration thresholds"
        if metrics.insurance_threshold_met
        else "demonstrates clinically significant structural compromise warranting expedited review"
    )

    body = (
        f"RE: Prior Authorization Appeal — {patient.clinical_indication}\n"
        f"Case Reference: {case_id}\n"
        f"Subject Identifier: {patient.subject_id}\n\n"
        f"To Whom It May Concern at {insurance_carrier},\n\n"
        f"This Letter of Medical Necessity documents objective neuroimaging evidence supporting "
        f"surgical intervention. Quantitative morphometric analysis of the {metrics.target_structure} "
        f"reveals cortical thinning of {metrics.measured_cortical_thinning_mm} mm and "
        f"structural volume loss of {metrics.structural_volume_loss_pct}%, which {threshold_language}.\n\n"
        f"These metrics were derived via standardized FreeSurfer processing and parsed through "
        f"clabtoolkit.freesurfertools for regional morphometric validation. The documented structural "
        f"degeneration correlates with the patient's clinical presentation of {patient.clinical_indication} "
        f"and supports medical necessity for the requested neurosurgical procedure.\n\n"
        f"We respectfully request reversal of the prior denial and authorization of care without "
        f"further delay to mitigate ongoing neurological morbidity.\n\n"
        f"Respectfully submitted,\n"
        f"AuthNeuro Clinical Intelligence Platform\n"
        f"[Placeholder — configure ANTHROPIC_API_KEY for live Claude synthesis]"
    )

    return GeneratedArtifacts(
        letter_subject=f"Letter of Medical Necessity — {patient.subject_id} ({case_id})",
        letter_body=body,
    )


def _estimate_llm_confidence(metrics: ExtractedMedicalNecessityMetrics, raw_text: str) -> float:
    """Heuristic confidence proxy until Arize eval pipelines are wired."""
    base = 0.82 if metrics.insurance_threshold_met else 0.74
    if metrics.target_structure.lower() in raw_text.lower():
        base += 0.05
    if str(metrics.measured_cortical_thinning_mm) in raw_text:
        base += 0.04
    return min(round(base, 2), 0.99)


# ---------------------------------------------------------------------------
# Arize — AI observability telemetry (placeholder integration)
# ---------------------------------------------------------------------------
def log_arize_telemetry(
    *,
    case_id: str,
    prompt: str,
    response_text: str,
    model: str,
    latency_ms: int,
) -> str:
    """
    Record pipeline-level LMN telemetry in Arize AX.

    Anthropic SDK calls are auto-traced via OpenInference. This span captures
    the full authorize case context for Mission Control dashboards.
    """
    if not _arize_initialized:
        logger.info(
            "Arize stub trace | case=%s model=%s latency_ms=%d prompt_len=%d response_len=%d",
            case_id,
            model,
            latency_ms,
            len(prompt),
            len(response_text),
        )
        return "stubbed_pending_credentials"

    try:
        from openinference.semconv.trace import SpanAttributes
        from opentelemetry import trace

        tracer = trace.get_tracer("authneuro.pipeline")
        with tracer.start_as_current_span("authneuro.authorize.lmn") as span:
            span.set_attribute(SpanAttributes.OPENINFERENCE_SPAN_KIND, "CHAIN")
            span.set_attribute("authneuro.case_id", case_id)
            span.set_attribute(SpanAttributes.LLM_MODEL_NAME, model)
            span.set_attribute("authneuro.latency_ms", latency_ms)
            span.set_attribute(SpanAttributes.INPUT_VALUE, prompt[:8000])
            span.set_attribute(SpanAttributes.OUTPUT_VALUE, response_text[:8000])

        _pipeline_log(f"Arize trace logged | case={case_id} model={model}")
        return "logged"
    except Exception as exc:
        sentry_sdk.capture_exception(exc)
        logger.exception("Arize telemetry failed for case=%s", case_id)
        return "failed"


# ---------------------------------------------------------------------------
# AgentMail — programmable prior-auth outbox dispatch
# ---------------------------------------------------------------------------
LMN_PDF_MARGIN = 0.75 * inch
LMN_SECTION_HEADER_RE = re.compile(
    r"^\s*\*{0,2}\s*([IVX]+\.\s+[A-Z][A-Z0-9\s/&'\"():,\-–—]+?)\s*\*{0,2}\s*$"
)
LMN_BULLET_LINE_RE = re.compile(r"^\s*[-•*]\s+")
LMN_HORIZONTAL_RULE_RE = re.compile(r"^\s*-{3,}\s*$")


def _reportlab_safe_text(text: str) -> str:
    """Normalize Unicode for Helvetica-based PDF output."""
    normalized = unicodedata.normalize("NFKD", text)
    return normalized.encode("latin-1", errors="replace").decode("latin-1")


def _strip_markdown_inline(text: str) -> str:
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"\*(.+?)\*", r"\1", text)
    text = re.sub(r"__(.+?)__", r"\1", text)
    text = re.sub(r"`(.+?)`", r"\1", text)
    return text.strip()


def _para_text(text: str) -> str:
    return escape(_reportlab_safe_text(_strip_markdown_inline(text)))


def _lmn_facility_metadata() -> dict[str, str]:
    """Believable demo defaults — override via LMN_* env vars for real deployments."""
    return {
        "facility_name": _strip_env(os.getenv("LMN_FACILITY_NAME"))
        or "Columbia University Irving Medical Center — Epilepsy & Neuromodulation Service",
        "physician_name": _strip_env(os.getenv("LMN_PHYSICIAN_NAME"))
        or "Sarah Chen, MD, FAANS",
        "physician_npi": _strip_env(os.getenv("LMN_PHYSICIAN_NPI")) or "1841259637",
        "physician_board": _strip_env(os.getenv("LMN_PHYSICIAN_BOARD"))
        or "Neurological Surgery; Clinical Neurophysiology (Epilepsy)",
        "facility_address": _strip_env(os.getenv("LMN_FACILITY_ADDRESS"))
        or "710 West 168th Street, New York, NY 10032",
        "facility_phone": _strip_env(os.getenv("LMN_FACILITY_PHONE")) or "(212) 305-3900",
        "institution_tax_id": _strip_env(os.getenv("LMN_INSTITUTION_TAX_ID")) or "13-2624186",
        "requested_service": _strip_env(os.getenv("LMN_REQUESTED_SERVICE"))
        or (
            "Comprehensive epilepsy surgical evaluation, including Phase I video-EEG monitoring "
            "and candidacy assessment for anterior temporal lobectomy"
        ),
    }


def _letter_case_reference(case_id: str) -> str:
    """Human-readable case reference for payer correspondence (not the Redis job id)."""
    if re.fullmatch(r"AUTH-\d{4}-[A-F0-9]{4}", case_id, re.IGNORECASE):
        return case_id.upper()
    year = datetime.now(timezone.utc).year
    digest = re.sub(r"[^a-f0-9]", "", case_id.lower())[:4].upper() or uuid.uuid4().hex[:4].upper()
    return f"AUTH-{year}-{digest}"


def _sanitize_lmn_clinical_language(text: str, *, threshold_met: bool) -> str:
    """Replace internal pipeline phrasing with payer-appropriate clinical language."""
    threshold_phrase = (
        "objective morphometric findings meet published criteria for mesial temporal sclerosis"
        if threshold_met
        else (
            "objective morphometric findings support individualized medical necessity review "
            "in the setting of medically refractory focal epilepsy"
        )
    )
    updated = re.sub(
        r"Insurance Threshold Met:\s*TRUE\b",
        threshold_phrase,
        text,
        flags=re.IGNORECASE,
    )
    updated = re.sub(
        r"Insurance Threshold Met:\s*FALSE\b",
        threshold_phrase,
        updated,
        flags=re.IGNORECASE,
    )
    updated = re.sub(
        r"Automated Insurance Threshold Flag:\s*Not Met\s*\(False\)",
        "Quantitative findings warrant individualized clinical review",
        updated,
        flags=re.IGNORECASE,
    )
    updated = re.sub(
        r"as affirmatively flagged by the automated analysis pipeline",
        "on quantitative MRI volumetric analysis",
        updated,
        flags=re.IGNORECASE,
    )
    # Strip meta-disclaimer blocks the model occasionally emits despite instructions.
    updated = re.sub(
        r"(?is)^\s*IMPORTANT PRELIMINARY NOTICE.*?---\s*\n+",
        "",
        updated,
    )
    updated = re.sub(
        r"(?is)\n*V\.?\s*CRITICAL DISCREPANCY NOTICE AND REQUEST FOR CLARIFICATION.*$",
        "",
        updated,
    )
    return _strip_markdown_inline(updated)


def _apply_lmn_placeholders(
    text: str,
    *,
    case_id: str,
    subject_id: str,
    clinical_indication: str,
    insurance_carrier: str,
) -> str:
    facility = _lmn_facility_metadata()
    submission_date = datetime.now(timezone.utc).strftime("%B %d, %Y")
    payer_name = insurance_carrier.replace("_", " ").title()
    replacements = {
        "[DATE OF SUBMISSION]": submission_date,
        "[DATE]": submission_date,
        "[Insert Date]": submission_date,
        "[INSERT DATE]": submission_date,
        "[Treating Physician Name, Credentials, NPI]": (
            f"{facility['physician_name']} | NPI {facility['physician_npi']}"
        ),
        "[TREATING PHYSICIAN NAME, CREDENTIALS, NPI]": (
            f"{facility['physician_name']} | NPI {facility['physician_npi']}"
        ),
        "[Facility Name, Address, Phone, Fax]": (
            f"{facility['facility_name']}, {facility['facility_address']}, {facility['facility_phone']}"
        ),
        "[FACILITY NAME, ADDRESS, PHONE, FAX]": (
            f"{facility['facility_name']}, {facility['facility_address']}, {facility['facility_phone']}"
        ),
        "[Member ID / Group Number]": "On file with carrier",
        "[MEMBER ID / GROUP NUMBER]": "On file with carrier",
        "[Plan Name]": f"{payer_name} commercial / managed care plan",
        "[PLAN NAME]": f"{payer_name} commercial / managed care plan",
        "[Insert applicable codes, e.g., 95700-series EEG monitoring, 70553 MRI brain with and without contrast, neurosurgical consultation codes]": (
            "95700 (EEG monitoring), 70553 (MRI brain w/ and w/o contrast), 99205 (new patient consult)"
        ),
        "[Insert]": "—",
        "[INSERT]": "—",
        "[TREATING PHYSICIAN NAME, MD/DO]": facility["physician_name"],
        "[Treating Physician Name, MD/DO]": facility["physician_name"],
        "[TREATING PHYSICIAN NAME]": facility["physician_name"],
        "[Treating Physician Name]": facility["physician_name"],
        "[INSTITUTION NAME]": facility["facility_name"],
        "[Institution / Practice Name]": facility["facility_name"],
        "[Practice/Institution Name]": facility["facility_name"],
        "[Institution / Practice Name]": facility["facility_name"],
        "[PROVIDER NAME AND NPI]": f"{facility['physician_name']} | NPI {facility['physician_npi']}",
        "[TREATING PHYSICIAN NPI]": facility["physician_npi"],
        "[NPI Number]": facility["physician_npi"],
        "[NPI NUMBER]": facility["physician_npi"],
        "[Board Certification(s)]": facility["physician_board"],
        "[BOARD CERTIFICATION(S)]": facility["physician_board"],
        "[Specialty: Neurosurgery / Epileptology]": facility["physician_board"],
        "[Address]": facility["facility_address"],
        "[ADDRESS]": facility["facility_address"],
        "[Phone / Fax]": facility["facility_phone"],
        "[PHONE / FAX]": facility["facility_phone"],
        "[INSTITUTION TAX ID]": facility["institution_tax_id"],
        "[CASE ID]": case_id,
        "[Case ID]": case_id,
        "[SUBJECT ID]": subject_id,
        "[Subject ID]": subject_id,
        "[PATIENT/SUBJECT ID]": subject_id,
        "[Insured/Subject ID]": subject_id,
        "[CLINICAL INDICATION]": clinical_indication,
        "[INSURANCE CARRIER]": payer_name,
        "[PAYER]": payer_name,
        "[SPECIFY REQUESTED PROCEDURE/SERVICE, e.g. surgical evaluation, Phase I/II epilepsy monitoring, anterior temporal lobectomy, or other indicated intervention]": facility["requested_service"],
        "[SPECIFY REQUESTED PROCEDURE/SERVICE]": facility["requested_service"],
        "___________________________________": f"Electronically submitted — {facility['physician_name']}",
    }
    updated = text
    # Longest keys first so partial matches do not clobber longer placeholders.
    for placeholder, value in sorted(replacements.items(), key=lambda item: len(item[0]), reverse=True):
        updated = updated.replace(placeholder, value)
    return updated


def finalize_generated_artifacts(
    artifacts: GeneratedArtifacts,
    *,
    case_id: str,
    subject_id: str,
    clinical_indication: str,
    insurance_carrier: str,
    threshold_met: bool,
) -> GeneratedArtifacts:
    """Apply demo-ready placeholder resolution to API + PDF letter text."""
    letter_case_id = _letter_case_reference(case_id)
    body = _sanitize_lmn_clinical_language(artifacts.letter_body, threshold_met=threshold_met)
    # Replace raw Redis job UUIDs the model may echo from older prompts/cache.
    if case_id != letter_case_id:
        body = body.replace(case_id, letter_case_id)
        artifacts = GeneratedArtifacts(
            letter_subject=artifacts.letter_subject.replace(case_id, letter_case_id),
            letter_body=body,
        )
        body = artifacts.letter_body
    body = _apply_lmn_placeholders(
        body,
        case_id=letter_case_id,
        subject_id=subject_id,
        clinical_indication=clinical_indication,
        insurance_carrier=insurance_carrier,
    )
    subject = _apply_lmn_placeholders(
        artifacts.letter_subject,
        case_id=letter_case_id,
        subject_id=subject_id,
        clinical_indication=clinical_indication,
        insurance_carrier=insurance_carrier,
    )
    return GeneratedArtifacts(letter_subject=subject, letter_body=body)


def _is_neuroimaging_section(title: str) -> bool:
    return bool(re.search(r"QUANTITATIVE|NEUROIMAGING", title, re.I))


def _lmn_pdf_filename(case_id: str) -> str:
    safe_case_id = re.sub(r"[^A-Za-z0-9_-]+", "-", case_id).strip("-") or "case"
    return f"Letter_of_Medical_Necessity_{safe_case_id}.pdf"


def _build_lmn_pdf_styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "LMNTitle",
            parent=base["Heading1"],
            fontName="Helvetica-Bold",
            fontSize=14,
            leading=18,
            spaceAfter=12,
            textColor=colors.HexColor("#111111"),
        ),
        "header_left": ParagraphStyle(
            "LMNHeaderLeft",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=9,
            leading=12,
            textColor=colors.HexColor("#333333"),
        ),
        "header_right": ParagraphStyle(
            "LMNHeaderRight",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=9,
            leading=12,
            alignment=TA_RIGHT,
            textColor=colors.HexColor("#333333"),
        ),
        "body": ParagraphStyle(
            "LMNBody",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=10,
            leading=14,
            spaceAfter=8,
            textColor=colors.HexColor("#222222"),
        ),
        "section": ParagraphStyle(
            "LMNSection",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=11,
            leading=14,
            textColor=colors.HexColor("#1a1a1a"),
        ),
        "table_header": ParagraphStyle(
            "LMNTableHeader",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=9,
            leading=11,
            textColor=colors.HexColor("#111111"),
        ),
        "table_cell": ParagraphStyle(
            "LMNTableCell",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=9,
            leading=11,
            textColor=colors.HexColor("#222222"),
        ),
    }


def _build_lmn_header_table(
    *,
    doc_width: float,
    case_id: str,
    subject_id: str,
    insurance_carrier: str,
    styles: dict[str, ParagraphStyle],
) -> Table:
    facility = _lmn_facility_metadata()
    left = Paragraph(
        (
            f"<b>{_para_text(facility['facility_name'])}</b><br/>"
            f"{_para_text(facility['physician_name'])}<br/>"
            f"NPI: {_para_text(facility['physician_npi'])}<br/>"
            f"Tax ID: {_para_text(facility['institution_tax_id'])}"
        ),
        styles["header_left"],
    )
    right = Paragraph(
        (
            f"<b>Case ID:</b> {_para_text(case_id)}<br/>"
            f"<b>Subject ID:</b> {_para_text(subject_id)}<br/>"
            f"<b>Target Payer:</b> {_para_text(insurance_carrier)}"
        ),
        styles["header_right"],
    )
    table = Table([[left, right]], colWidths=[doc_width / 2, doc_width / 2])
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 0), (-1, -1), 1, colors.HexColor("#CCCCCC")),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    return table


def _build_section_banner(title: str, width: float, styles: dict[str, ParagraphStyle]) -> Table:
    banner = Table([[Paragraph(_para_text(title), styles["section"])]], colWidths=[width])
    banner.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F0F0F0")),
                ("LINEBELOW", (0, 0), (-1, -1), 1, colors.HexColor("#B8B8B8")),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    return banner


def _build_neuroimaging_metrics_table(
    metrics: ExtractedMedicalNecessityMetrics,
    doc_width: float,
    styles: dict[str, ParagraphStyle],
) -> Table:
    structure_label = metrics.target_structure.replace("_", " ").title()
    threshold_label = "Yes" if metrics.insurance_threshold_met else "No"
    rows = [
        [
            Paragraph("<b>Metric</b>", styles["table_header"]),
            Paragraph("<b>Value</b>", styles["table_header"]),
        ],
        [
            Paragraph(_para_text("Target Structure"), styles["table_cell"]),
            Paragraph(_para_text(structure_label), styles["table_cell"]),
        ],
        [
            Paragraph(_para_text("Measured Cortical Thinning"), styles["table_cell"]),
            Paragraph(_para_text(f"{metrics.measured_cortical_thinning_mm:.3f} mm"), styles["table_cell"]),
        ],
        [
            Paragraph(_para_text("Structural Volume Loss"), styles["table_cell"]),
            Paragraph(_para_text(f"{metrics.structural_volume_loss_pct:.1f}%"), styles["table_cell"]),
        ],
        [
            Paragraph(_para_text("Insurance Threshold Met"), styles["table_cell"]),
            Paragraph(_para_text(threshold_label), styles["table_cell"]),
        ],
    ]
    table = Table(rows, colWidths=[doc_width * 0.42, doc_width * 0.58])
    table_style = [
        ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#B0B0B0")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#D8D8D8")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8E8E8")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]
    for row_idx in range(1, len(rows)):
        if row_idx % 2 == 0:
            table_style.append(("BACKGROUND", (0, row_idx), (-1, row_idx), colors.HexColor("#F7F7F7")))
    table.setStyle(TableStyle(table_style))
    return table


def _build_lmn_pdf_story(
    *,
    doc_width: float,
    case_id: str,
    subject_id: str,
    clinical_indication: str,
    insurance_carrier: str,
    letter_subject: str,
    letter_body: str,
    metrics: ExtractedMedicalNecessityMetrics,
) -> list[Any]:
    styles = _build_lmn_pdf_styles()
    letter_case_id = _letter_case_reference(case_id)
    # letter_body is finalized before PDF render; header uses the payer-facing case reference.
    cleaned_body = letter_body

    story: list[Any] = [
        _build_lmn_header_table(
            doc_width=doc_width,
            case_id=letter_case_id,
            subject_id=subject_id,
            insurance_carrier=insurance_carrier,
            styles=styles,
        ),
        Spacer(1, 14),
        Paragraph(_para_text(letter_subject), styles["title"]),
        Spacer(1, 6),
    ]

    skip_bullets = False
    metrics_table_inserted = False

    for raw_line in cleaned_body.splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            if not skip_bullets:
                story.append(Spacer(1, 6))
            continue
        if LMN_HORIZONTAL_RULE_RE.match(line):
            continue

        section_match = LMN_SECTION_HEADER_RE.match(line)
        if section_match:
            section_title = _strip_markdown_inline(section_match.group(1))
            story.append(Spacer(1, 8))
            story.append(_build_section_banner(section_title, doc_width, styles))
            story.append(Spacer(1, 8))
            skip_bullets = _is_neuroimaging_section(section_title)
            if skip_bullets and not metrics_table_inserted:
                story.append(_build_neuroimaging_metrics_table(metrics, doc_width, styles))
                story.append(Spacer(1, 10))
                metrics_table_inserted = True
            continue

        if skip_bullets and LMN_BULLET_LINE_RE.match(line):
            continue

        if LMN_BULLET_LINE_RE.match(line):
            bullet_text = LMN_BULLET_LINE_RE.sub("", line).strip()
            story.append(Paragraph(f"&bull; {_para_text(bullet_text)}", styles["body"]))
            continue

        story.append(Paragraph(_para_text(line), styles["body"]))

    if not metrics_table_inserted:
        story.append(Spacer(1, 12))
        story.append(_build_section_banner("Quantitative Structural Neuroimaging Findings", doc_width, styles))
        story.append(Spacer(1, 8))
        story.append(_build_neuroimaging_metrics_table(metrics, doc_width, styles))

    return story


def _build_lmn_pdf_bytes(
    *,
    case_id: str,
    subject_id: str,
    clinical_indication: str,
    insurance_carrier: str,
    letter_subject: str,
    letter_body: str,
    metrics: ExtractedMedicalNecessityMetrics,
) -> bytes:
    """Render the LMN as a payer-ready PDF attachment using ReportLab."""
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        leftMargin=LMN_PDF_MARGIN,
        rightMargin=LMN_PDF_MARGIN,
        topMargin=LMN_PDF_MARGIN,
        bottomMargin=LMN_PDF_MARGIN,
        title=_lmn_pdf_filename(case_id),
        author="AuthNeuro",
    )
    story = _build_lmn_pdf_story(
        doc_width=doc.width,
        case_id=case_id,
        subject_id=subject_id,
        clinical_indication=clinical_indication,
        insurance_carrier=insurance_carrier,
        letter_subject=letter_subject,
        letter_body=letter_body,
        metrics=metrics,
    )
    doc.build(story)
    return buffer.getvalue()


def _build_outbox_cover_email(
    *,
    case_id: str,
    insurance_carrier: str,
    pdf_filename: str,
) -> str:
    """Short transmittal note — full clinical letter lives in the PDF attachment."""
    facility = _lmn_facility_metadata()
    letter_case_id = _letter_case_reference(case_id)
    payer_name = insurance_carrier.replace("_", " ").title()
    return (
        f"Dear {payer_name} Prior Authorization Review Team,\n\n"
        f"Please find attached the Letter of Medical Necessity for review.\n\n"
        f"Case reference: {letter_case_id}\n"
        f"Attachment: {pdf_filename}\n\n"
        "The attached PDF contains the complete clinical narrative and quantitative "
        "structural neuroimaging metrics supporting medical necessity.\n\n"
        f"Respectfully submitted,\n"
        f"{facility['physician_name']}\n"
        f"{facility['facility_name']}"
    )


def _resolve_agentmail_recipient(insurance_carrier: str) -> str:
    """
    Route the LMN to a payer-specific simulated appeals inbox.

    Example: insurance_carrier_target="Aetna" → appeals-review@aetna-sim.authneuro.com
    Set AGENT_MAIL_TO to override and send every appeal to one address (e.g. your test inbox).
    """
    override = _strip_env(os.getenv("AGENT_MAIL_TO"))
    if override:
        return override

    slug = re.sub(r"[^a-z0-9]+", "-", insurance_carrier.lower()).strip("-") or "payer"
    return f"appeals-review@{slug}-sim.{AGENT_MAIL_REVIEW_DOMAIN}"


def dispatch_agentmail_outbox(
    *,
    case_id: str,
    subject_id: str,
    clinical_indication: str,
    insurance_carrier: str,
    letter_subject: str,
    letter_body: str,
    metrics: ExtractedMedicalNecessityMetrics,
) -> dict[str, str | None]:
    """
    Send the generated Letter of Medical Necessity to the configured payer review inbox
    via AgentMail, with the full LMN attached as a PDF (standard payer submission format).
    """
    api_key = _strip_env(os.getenv("AGENT_MAIL_API_KEY"))
    inbox_id = _strip_env(os.getenv("AGENT_MAIL_INBOX_ID"))
    recipient = _resolve_agentmail_recipient(insurance_carrier)
    pdf_filename = _lmn_pdf_filename(case_id)

    if "[Placeholder — configure ANTHROPIC_API_KEY" in letter_body:
        logger.info("Skipping AgentMail dispatch for placeholder LMN | case=%s", case_id)
        return {
            "status": "skipped_placeholder",
            "recipient": recipient,
            "attachment": pdf_filename,
        }

    pdf_bytes = _build_lmn_pdf_bytes(
        case_id=case_id,
        subject_id=subject_id,
        clinical_indication=clinical_indication,
        insurance_carrier=insurance_carrier,
        letter_subject=letter_subject,
        letter_body=letter_body,
        metrics=metrics,
    )
    store_case_pdf(case_id, pdf_bytes)

    if not api_key:
        logger.info("AGENT_MAIL_API_KEY not configured — skipping programmable outbox dispatch")
        return {
            "status": "skipped_not_configured",
            "recipient": recipient,
            "attachment": pdf_filename,
        }
    if not inbox_id:
        logger.warning("AGENT_MAIL_INBOX_ID not configured — skipping AgentMail dispatch")
        return {
            "status": "skipped_not_configured",
            "recipient": recipient,
            "attachment": pdf_filename,
        }

    encoded_pdf = base64.b64encode(pdf_bytes).decode("ascii")

    send_url = f"{AGENT_MAIL_API_BASE.rstrip('/')}/v0/inboxes/{inbox_id}/messages/send"
    payload = {
        "to": recipient,
        "subject": letter_subject,
        "text": _build_outbox_cover_email(
            case_id=case_id,
            insurance_carrier=insurance_carrier,
            pdf_filename=pdf_filename,
        ),
        "attachments": [
            {
                "content": encoded_pdf,
                "filename": pdf_filename,
                "content_type": "application/pdf",
            }
        ],
    }

    try:
        response = httpx.post(
            send_url,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=30.0,
        )
        response.raise_for_status()
        result = response.json()
        message = "📬 Programmable Outbox Dispatched via AgentMail"
        print(message)
        logger.info(
            "%s | case=%s carrier=%s to=%s attachment=%s message_id=%s thread_id=%s",
            message,
            case_id,
            insurance_carrier,
            recipient,
            pdf_filename,
            result.get("message_id"),
            result.get("thread_id"),
        )
        return {
            "status": "dispatched",
            "recipient": recipient,
            "attachment": pdf_filename,
        }
    except (HTTPStatusError, TimeoutException, httpx.HTTPError, ValueError) as exc:
        sentry_sdk.capture_exception(exc)
        logger.warning("AgentMail dispatch failed (non-fatal) | case=%s: %s", case_id, exc)
        return {
            "status": "failed",
            "recipient": recipient,
            "attachment": pdf_filename,
        }
    except Exception as exc:
        sentry_sdk.capture_exception(exc)
        logger.warning("Unexpected AgentMail dispatch failure | case=%s: %s", case_id, exc)
        return {
            "status": "failed",
            "recipient": recipient,
            "attachment": pdf_filename,
        }


# ---------------------------------------------------------------------------
# Core pipeline orchestration
# ---------------------------------------------------------------------------
def run_authorization_pipeline(request: AuthorizeRequest) -> AuthorizeResponse:
    started_at = time.perf_counter()
    case_id = (request.job_id or "").strip() or _generate_case_id()
    _require_freesurfer_stats_path(request.freesurfer_stats_path)

    patient = _patient_from_request(request)

    set_job_state(case_id, "PROCESSING")

    try:
        metrics = extract_structural_metrics(
            subject_id=request.subject_id,
            target_structure=request.target_structure,
            freesurfer_stats_path=request.freesurfer_stats_path,
        )

        artifacts, confidence, pipeline_source, langcache_similarity = generate_letter_of_medical_necessity(
            case_id=case_id,
            patient=patient,
            metrics=metrics,
            insurance_carrier=request.insurance_carrier_target,
            force_refresh=request.force_refresh,
        )
        artifacts = finalize_generated_artifacts(
            artifacts,
            case_id=case_id,
            subject_id=request.subject_id,
            clinical_indication=request.clinical_indication,
            insurance_carrier=request.insurance_carrier_target,
            threshold_met=metrics.insurance_threshold_met,
        )

        latency_ms = int((time.perf_counter() - started_at) * 1000)

        prompt_snapshot = _build_lmn_prompt(
            case_id=case_id,
            patient=patient,
            metrics=metrics,
            insurance_carrier=request.insurance_carrier_target,
        )
        arize_status = log_arize_telemetry(
            case_id=case_id,
            prompt=prompt_snapshot,
            response_text=artifacts.letter_body,
            model=ANTHROPIC_MODEL,
            latency_ms=latency_ms,
        )

        mail_result = dispatch_agentmail_outbox(
            case_id=case_id,
            subject_id=request.subject_id,
            clinical_indication=request.clinical_indication,
            insurance_carrier=request.insurance_carrier_target,
            letter_subject=artifacts.letter_subject,
            letter_body=artifacts.letter_body,
            metrics=metrics,
        )

        response = AuthorizeResponse(
            case_id=case_id,
            patient_metadata=patient,
            extracted_medical_necessity_metrics=metrics,
            insurance_carrier_target=request.insurance_carrier_target,
            generated_artifacts=artifacts,
            compliance_telemetry=ComplianceTelemetry(
                arize_trace_status=arize_status,
                llm_confidence_score=confidence,
                processing_latency_ms=latency_ms,
                pipeline_source=pipeline_source,
                langcache_similarity=langcache_similarity,
                agentmail_status=mail_result["status"],  # type: ignore[arg-type]
                agentmail_recipient=mail_result.get("recipient"),
                agentmail_attachment=mail_result.get("attachment"),
            ),
        )

        set_job_state(case_id, "SUCCESS")
        cache_authorize_response(
            request.subject_id,
            request.insurance_carrier_target,
            request.clinical_indication,
            request.target_structure,
            response.model_dump(),
            request.freesurfer_stats_path,
        )

        return response

    except HTTPException:
        set_job_state(case_id, "FAILED")
        raise
    except MetricsParseError as exc:
        set_job_state(case_id, "FAILED")
        logger.warning("Morphometry parse failed for case=%s: %s", case_id, exc)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        set_job_state(case_id, "FAILED")
        sentry_sdk.capture_exception(exc)
        logger.exception("Authorization pipeline failed for case=%s", case_id)
        raise HTTPException(
            status_code=500,
            detail=f"Authorization pipeline failed: {exc}",
        ) from exc


# ---------------------------------------------------------------------------
# Deepgram — vocal clinical dictation
# ---------------------------------------------------------------------------
def _resolve_audio_content_type(upload: UploadFile) -> str:
    """Map uploaded doctor dictation file to a Deepgram-compatible Content-Type."""
    if upload.content_type in {
        "audio/mpeg",
        "audio/wav",
        "audio/x-wav",
        "audio/mp4",
        "audio/x-m4a",
        "audio/webm",
        "audio/ogg",
    }:
        return upload.content_type

    suffix = Path(upload.filename or "").suffix.lower()
    if suffix not in DEEPGRAM_ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="Unsupported audio format. Upload .mp3, .wav, .m4a, .webm, or .ogg.",
        )
    return DEEPGRAM_CONTENT_TYPES[suffix]


def _extract_deepgram_transcript(payload: dict[str, Any]) -> str:
    channels = payload.get("results", {}).get("channels", [])
    if not channels:
        return ""
    alternatives = channels[0].get("alternatives", [])
    if not alternatives:
        return ""
    return str(alternatives[0].get("transcript", "")).strip()


def _transcribe_audio_with_deepgram(audio_bytes: bytes, content_type: str) -> str:
    """Send pre-recorded audio to Deepgram nova-2-medical and return transcript text."""
    api_key = _strip_env(os.getenv("DEEPGRAM_API_KEY"))
    if not api_key:
        logger.warning("DEEPGRAM_API_KEY not configured — returning dictation fallback")
        return DEEPGRAM_MISSING_KEY_TRANSCRIPTION

    response = httpx.post(
        DEEPGRAM_LISTEN_URL,
        headers={
            "Authorization": f"Token {api_key}",
            "Content-Type": content_type,
        },
        content=audio_bytes,
        timeout=120.0,
    )
    response.raise_for_status()
    transcript = _extract_deepgram_transcript(response.json())
    if not transcript:
        return "No speech detected in the uploaded recording."
    return transcript


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    """Browser-friendly entry point — sends users to interactive API docs."""
    return RedirectResponse(url="/docs")


@app.get("/health")
def health_check() -> dict[str, str]:
    redis_status = "unknown"
    try:
        _require_redis().ping()
        redis_status = "connected"
    except Exception:
        redis_status = "disconnected"

    return {
        "status": "ok",
        "service": "authneuro-api",
        "redis": redis_status,
    }


@app.post("/api/v1/metrics/extract", response_model=ExtractedMedicalNecessityMetrics)
async def extract_metrics_from_stats(
    stats_file: UploadFile = File(...),
    subject_id: str = Form(default="PREVIEW"),
    target_structure: str = Form(default="left_hippocampus"),
) -> ExtractedMedicalNecessityMetrics:
    """
    Parse structural metrics from a FreeSurfer morphometry ``.stats`` file via clabtoolkit.

    Raw T1 MRI and segmentation volumes are not accepted on this endpoint — upload
    post–recon-all text reports such as ``aseg.stats``.
    """
    filename = (stats_file.filename or "").lower()
    if not filename.endswith(".stats"):
        raise HTTPException(
            status_code=422,
            detail="Only FreeSurfer .stats morphometry files are accepted (e.g. aseg.stats).",
        )
    stats_path = await _persist_uploaded_stats_file(stats_file)
    subject = (subject_id or "PREVIEW").strip() or "PREVIEW"
    structure = (target_structure or "left_hippocampus").strip().lower().replace(" ", "_")
    try:
        return extract_structural_metrics(
            subject_id=subject,
            target_structure=structure,
            freesurfer_stats_path=stats_path,
        )
    except MetricsParseError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/v1/metrics/resolve", response_model=ExtractedMedicalNecessityMetrics)
def resolve_metrics_for_subject(
    subject_id: str = Form(...),
    target_structure: str = Form(default="left_hippocampus"),
) -> ExtractedMedicalNecessityMetrics:
    """Morphometry requires an uploaded FreeSurfer .stats file — use /metrics/extract."""
    _ = (subject_id or "").strip()
    _ = (target_structure or "left_hippocampus").strip()
    raise HTTPException(
        status_code=422,
        detail="Upload required: provide a FreeSurfer .stats file via POST /api/v1/metrics/extract.",
    )


@app.post("/api/v1/dictate", response_model=DictateResponse)
async def dictate(audio: UploadFile = File(...)) -> DictateResponse:
    """
    Transcribe a surgeon's vocal clinical dictation via Deepgram nova-2-medical.

    Accepts standard audio uploads (.mp3, .wav, .m4a) and returns clean clinical text.
    """
    try:
        content_type = _resolve_audio_content_type(audio)
        audio_bytes = await audio.read()
        if not audio_bytes:
            return DictateResponse(
                transcription="No audio data received. Please upload a non-empty recording.",
            )

        transcription = _transcribe_audio_with_deepgram(audio_bytes, content_type)

        if transcription in {DEEPGRAM_MISSING_KEY_TRANSCRIPTION, DEEPGRAM_FALLBACK_TRANSCRIPTION}:
            return DictateResponse(transcription=transcription)

        success_message = f"🎙️ Deepgram Vocal Transcription Success: {transcription}"
        print(success_message)
        logger.info(success_message)
        return DictateResponse(transcription=transcription)

    except HTTPException:
        raise
    except (HTTPStatusError, TimeoutException, httpx.HTTPError, ValueError, KeyError) as exc:
        sentry_sdk.capture_exception(exc)
        logger.exception("Deepgram dictation failed for file=%s: %s", audio.filename, exc)
        return DictateResponse(transcription=DEEPGRAM_FALLBACK_TRANSCRIPTION)
    except Exception as exc:
        sentry_sdk.capture_exception(exc)
        logger.exception("Unexpected dictation failure for file=%s: %s", audio.filename, exc)
        return DictateResponse(transcription=DEEPGRAM_FALLBACK_TRANSCRIPTION)


@app.get("/api/v1/sentry-debug")
async def sentry_debug() -> dict[str, Any]:
    """Emit a test event to Sentry and return SDK binding diagnostics."""
    return _sentry_diagnostics_status(transmit_test_message=True)


@app.get("/api/v1/observability")
def observability_status() -> dict[str, Any]:
    """Read-only observability binding status for Mission Control telemetry UI."""
    sentry = _sentry_diagnostics_status(transmit_test_message=False)
    return {
        "sentry_configured": sentry.get("sentry_configured", False),
        "sentry_status": sentry.get("status", "unknown"),
        "arize_initialized": _arize_initialized,
    }


@app.get("/api/v1/jobs/{case_id}/state")
def get_case_job_state(case_id: str) -> dict[str, str | None]:
    """Expose Redis job state for Mission Control telemetry dashboards."""
    return {"case_id": case_id, "state": get_job_state(case_id)}


@app.get("/api/v1/cases/{case_id}/lmn.pdf")
def download_case_lmn_pdf(case_id: str) -> Response:
    """Download the ReportLab-generated LMN PDF for a completed case."""
    pdf_bytes = get_case_pdf_bytes(case_id)
    if pdf_bytes is None:
        raise HTTPException(status_code=404, detail=f"No PDF found for case_id={case_id}")
    filename = _lmn_pdf_filename(case_id)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/v1/authorize", response_model=AuthorizeResponse)
def authorize(request: AuthorizeRequest) -> AuthorizeResponse:
    """
    Run the full prior-authorization pipeline:

    clabtoolkit metric extraction → Agent Memory recall → LangCache → Claude LMN →
    Agent Memory commit → Arize telemetry, with Redis PROCESSING → SUCCESS tracking.
    """
    anthropic_key = os.environ.get("ANTHROPIC_API_KEY")
    logger.info(
        "POST /api/v1/authorize | subject=%s carrier=%s force_refresh=%s "
        "anthropic_key_present=%s anthropic_key_length=%s env_debug=%s",
        request.subject_id,
        request.insurance_carrier_target,
        request.force_refresh,
        bool(anthropic_key and anthropic_key.strip()),
        len(anthropic_key.strip()) if anthropic_key else 0,
        _debug_anthropic_key_context(),
    )

    if not request.force_refresh:
        subject_id, carrier, clinical_indication, target_structure, stats_path = _cache_lookup_params(
            request
        )
        cached = get_cached_authorize_response(
            subject_id,
            carrier,
            clinical_indication,
            target_structure,
            stats_path,
        )
        if cached is not None:
            patient = _patient_from_request(request)
            try:
                metrics = extract_structural_metrics(
                    subject_id=request.subject_id,
                    target_structure=request.target_structure,
                    freesurfer_stats_path=request.freesurfer_stats_path,
                )
            except MetricsParseError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            cached["patient_metadata"] = patient.model_dump()
            cached["extracted_medical_necessity_metrics"] = metrics.model_dump()
            if request.job_id:
                cached["case_id"] = request.job_id.strip()

            telemetry = cached.setdefault("compliance_telemetry", {})
            telemetry["pipeline_source"] = "redis_exact"
            telemetry["agentmail_status"] = "skipped_cached_response"
            artifacts_data = cached.get("generated_artifacts") or {}
            if artifacts_data:
                finalized = finalize_generated_artifacts(
                    GeneratedArtifacts(**artifacts_data),
                    case_id=str(cached.get("case_id") or request.job_id or ""),
                    subject_id=request.subject_id,
                    clinical_indication=request.clinical_indication,
                    insurance_carrier=request.insurance_carrier_target,
                    threshold_met=metrics.insurance_threshold_met,
                )
                cached["generated_artifacts"] = finalized.model_dump()
            logger.info(
                "Cache hit for subject=%s carrier=%s — skipping pipeline "
                "(cached letter contains placeholder=%s; use force_refresh=true to regenerate)",
                request.subject_id,
                request.insurance_carrier_target,
                "[Placeholder — configure ANTHROPIC_API_KEY" in cached.get("generated_artifacts", {}).get("letter_body", ""),
            )
            return AuthorizeResponse(**cached)

    return run_authorization_pipeline(request)
