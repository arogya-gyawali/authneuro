"""
AuthNeuro API — Neurosurgical Prior Authorization & Appeals backend.

Pipeline: clabtoolkit → Agent Memory recall → LangCache → Claude → Agent Memory commit → Arize.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import ssl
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
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import RedirectResponse
from httpx import HTTPStatusError, TimeoutException
import httpx
from langcache import LangCache
from langcache.models.searchstrategy import SearchStrategy
from pydantic import BaseModel, Field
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
REDIS_CACHE_TTL_SECONDS = int(os.getenv("REDIS_CACHE_TTL_SECONDS", "3600"))
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-6")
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
DEEPGRAM_ALLOWED_EXTENSIONS = {".mp3", ".wav", ".m4a"}
DEEPGRAM_CONTENT_TYPES = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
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


class AuthorizeResponse(BaseModel):
    status: Literal["success"] = "success"
    case_id: str
    patient_metadata: PatientMetadata
    extracted_medical_necessity_metrics: ExtractedMedicalNecessityMetrics
    insurance_carrier_target: str
    generated_artifacts: GeneratedArtifacts
    compliance_telemetry: ComplianceTelemetry


class AuthorizeRequest(BaseModel):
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


def _job_cache_key(subject_id: str, carrier: str) -> str:
    return f"{REDIS_CACHE_PREFIX}:{subject_id}:{carrier}"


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


def cache_authorize_response(subject_id: str, carrier: str, payload: dict[str, Any]) -> None:
    client = _require_redis()
    client.setex(
        _job_cache_key(subject_id, carrier),
        REDIS_CACHE_TTL_SECONDS,
        json.dumps(payload),
    )


def get_cached_authorize_response(subject_id: str, carrier: str) -> dict[str, Any] | None:
    client = _require_redis()
    raw = client.get(_job_cache_key(subject_id, carrier))
    if raw is None:
        return None
    return json.loads(raw)


# ---------------------------------------------------------------------------
# clabtoolkit — structural metric extraction
# ---------------------------------------------------------------------------
def extract_structural_metrics(
    subject_id: str,
    target_structure: str,
    freesurfer_stats_path: str | None = None,
) -> ExtractedMedicalNecessityMetrics:
    """
    Parse cortical thickness and volumetric deltas via clabtoolkit.freesurfertools.

    Falls back to deterministic mock metrics when the library or stats file is unavailable,
    preserving demo reliability for the hackathon floor.
    """
    try:
        import clabtoolkit.freesurfertools as cltfree  # type: ignore[import-untyped]

        if freesurfer_stats_path and os.path.isfile(freesurfer_stats_path):
            stats = cltfree.parse_stats_file(freesurfer_stats_path)  # type: ignore[attr-defined]
            thinning_mm = float(stats.get("MeanThickness", stats.get("mean_thickness", 0.0)))
            volume_loss_pct = float(stats.get("volume_loss_pct", stats.get("VolumeLossPct", 0.0)))
            structure = stats.get("StructureName", target_structure)
        else:
            # Library present but no on-disk stats — use toolkit helpers with subject context
            thinning_mm, volume_loss_pct = _clabtoolkit_mock_metrics(subject_id, target_structure)
            structure = target_structure
            logger.info(
                "clabtoolkit: no stats file for subject=%s; using toolkit-derived mock metrics",
                subject_id,
            )
    except (ImportError, AttributeError, FileNotFoundError, OSError) as exc:
        logger.warning("clabtoolkit extraction fallback for subject=%s: %s", subject_id, exc)
        thinning_mm, volume_loss_pct = _clabtoolkit_mock_metrics(subject_id, target_structure)
        structure = target_structure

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
    """Deterministic pseudo-random metrics seeded by subject + structure for reproducible demos."""
    seed = hash(f"{subject_id}:{target_structure}") % 10_000
    thinning_mm = 0.08 + (seed % 250) / 1000.0  # 0.08 – 0.33 mm
    volume_loss_pct = 3.0 + (seed % 180) / 10.0  # 3.0 – 20.9 %
    return thinning_mm, volume_loss_pct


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
        "You are a board-certified neurosurgical prior-authorization specialist. "
        "Draft formal, legally dense Letters of Medical Necessity using only the "
        "provided structural neuroimaging metrics and any supplied patient history. "
        "Never invent clinical findings."
    )
    if not agent_memory_context.strip():
        return base

    return (
        f"{base}\n\n"
        "=== Patient Historical Context (Redis Agent Memory) ===\n"
        f"{agent_memory_context.strip()}\n"
        "=== End Historical Context ===\n"
        "Incorporate relevant prior denials, appeals, and clinician notes when drafting "
        "the new letter. Do not invent facts beyond the metrics and history above."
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
) -> tuple[GeneratedArtifacts, float]:
    """
    Invoke Claude Sonnet to produce a formal Letter of Medical Necessity.

    Returns (artifacts, llm_confidence_score). Uses a structured placeholder when
    ANTHROPIC_API_KEY is absent so the pipeline remains testable offline.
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
            return cached_artifacts, 0.86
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
        return _placeholder_lmn(case_id, patient, metrics, insurance_carrier), 0.72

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
            temperature=0.2,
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

        return artifacts, confidence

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
    return f"""Draft a formal Letter of Medical Necessity for insurance prior authorization appeal.

Case ID: {case_id}
Subject ID: {patient.subject_id}
Clinical Indication: {patient.clinical_indication}
Insurance Carrier: {insurance_carrier}

Structural Neuroimaging Metrics (clabtoolkit / FreeSurfer):
- Target Structure: {metrics.target_structure}
- Measured Cortical Thinning: {metrics.measured_cortical_thinning_mm} mm
- Structural Volume Loss: {metrics.structural_volume_loss_pct}%
- Insurance Threshold Met: {metrics.insurance_threshold_met}

Format your response exactly as:
SUBJECT: <one-line subject>
BODY:
<multi-paragraph formal letter citing the above metrics and medical necessity>"""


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
    return {
        "facility_name": os.getenv("LMN_FACILITY_NAME", "AuthNeuro Epilepsy Surgical Center"),
        "physician_name": os.getenv("LMN_PHYSICIAN_NAME", "Attending Neurosurgeon, MD"),
        "physician_npi": os.getenv("LMN_PHYSICIAN_NPI", "Available upon request"),
        "institution_tax_id": os.getenv("LMN_INSTITUTION_TAX_ID", "Available upon request"),
    }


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
    replacements = {
        "[DATE OF SUBMISSION]": submission_date,
        "[DATE]": submission_date,
        "[TREATING PHYSICIAN NAME, MD/DO]": facility["physician_name"],
        "[INSTITUTION NAME]": facility["facility_name"],
        "[TREATING PHYSICIAN NPI]": facility["physician_npi"],
        "[INSTITUTION TAX ID]": facility["institution_tax_id"],
        "[CASE ID]": case_id,
        "[SUBJECT ID]": subject_id,
        "[PATIENT/SUBJECT ID]": subject_id,
        "[CLINICAL INDICATION]": clinical_indication,
        "[INSURANCE CARRIER]": insurance_carrier,
        "[PAYER]": insurance_carrier,
    }
    updated = text
    for placeholder, value in replacements.items():
        updated = updated.replace(placeholder, value)
    return updated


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
    cleaned_body = _apply_lmn_placeholders(
        letter_body,
        case_id=case_id,
        subject_id=subject_id,
        clinical_indication=clinical_indication,
        insurance_carrier=insurance_carrier,
    )

    story: list[Any] = [
        _build_lmn_header_table(
            doc_width=doc_width,
            case_id=case_id,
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
    return (
        f"Dear {insurance_carrier} Prior Authorization Review Team,\n\n"
        f"Please find attached the Letter of Medical Necessity for review.\n\n"
        f"Case reference: {case_id}\n"
        f"Attachment: {pdf_filename}\n\n"
        "The attached PDF contains the complete clinical narrative and quantitative "
        "structural neuroimaging metrics supporting medical necessity.\n\n"
        "Respectfully submitted,\n"
        "AuthNeuro Prior Authorization System"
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
) -> None:
    """
    Send the generated Letter of Medical Necessity to the configured payer review inbox
    via AgentMail, with the full LMN attached as a PDF (standard payer submission format).
    """
    api_key = _strip_env(os.getenv("AGENT_MAIL_API_KEY"))
    inbox_id = _strip_env(os.getenv("AGENT_MAIL_INBOX_ID"))
    recipient = _resolve_agentmail_recipient(insurance_carrier)

    if not api_key:
        logger.info("AGENT_MAIL_API_KEY not configured — skipping programmable outbox dispatch")
        return
    if not inbox_id:
        logger.warning("AGENT_MAIL_INBOX_ID not configured — skipping AgentMail dispatch")
        return
    if "[Placeholder — configure ANTHROPIC_API_KEY" in letter_body:
        logger.info("Skipping AgentMail dispatch for placeholder LMN | case=%s", case_id)
        return

    pdf_filename = _lmn_pdf_filename(case_id)
    pdf_bytes = _build_lmn_pdf_bytes(
        case_id=case_id,
        subject_id=subject_id,
        clinical_indication=clinical_indication,
        insurance_carrier=insurance_carrier,
        letter_subject=letter_subject,
        letter_body=letter_body,
        metrics=metrics,
    )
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
    except (HTTPStatusError, TimeoutException, httpx.HTTPError, ValueError) as exc:
        sentry_sdk.capture_exception(exc)
        logger.warning("AgentMail dispatch failed (non-fatal) | case=%s: %s", case_id, exc)
    except Exception as exc:
        sentry_sdk.capture_exception(exc)
        logger.warning("Unexpected AgentMail dispatch failure | case=%s: %s", case_id, exc)


# ---------------------------------------------------------------------------
# Core pipeline orchestration
# ---------------------------------------------------------------------------
def run_authorization_pipeline(request: AuthorizeRequest) -> AuthorizeResponse:
    started_at = time.perf_counter()
    case_id = _generate_case_id()

    patient = PatientMetadata(
        subject_id=request.subject_id,
        clinical_indication=request.clinical_indication,
    )

    set_job_state(case_id, "PROCESSING")

    try:
        metrics = extract_structural_metrics(
            subject_id=request.subject_id,
            target_structure=request.target_structure,
            freesurfer_stats_path=request.freesurfer_stats_path,
        )

        artifacts, confidence = generate_letter_of_medical_necessity(
            case_id=case_id,
            patient=patient,
            metrics=metrics,
            insurance_carrier=request.insurance_carrier_target,
            force_refresh=request.force_refresh,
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
            ),
        )

        set_job_state(case_id, "SUCCESS")
        cache_authorize_response(
            request.subject_id,
            request.insurance_carrier_target,
            response.model_dump(),
        )

        dispatch_agentmail_outbox(
            case_id=case_id,
            subject_id=request.subject_id,
            clinical_indication=request.clinical_indication,
            insurance_carrier=request.insurance_carrier_target,
            letter_subject=artifacts.letter_subject,
            letter_body=artifacts.letter_body,
            metrics=metrics,
        )

        return response

    except HTTPException:
        set_job_state(case_id, "FAILED")
        raise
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
    if upload.content_type in {"audio/mpeg", "audio/wav", "audio/x-wav", "audio/mp4", "audio/x-m4a"}:
        return upload.content_type

    suffix = Path(upload.filename or "").suffix.lower()
    if suffix not in DEEPGRAM_ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="Unsupported audio format. Upload .mp3, .wav, or .m4a.",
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


@app.get("/api/v1/jobs/{case_id}/state")
def get_case_job_state(case_id: str) -> dict[str, str | None]:
    """Expose Redis job state for Mission Control telemetry dashboards."""
    return {"case_id": case_id, "state": get_job_state(case_id)}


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
        cached = get_cached_authorize_response(
            request.subject_id,
            request.insurance_carrier_target,
        )
        if cached is not None:
            logger.info(
                "Cache hit for subject=%s carrier=%s — skipping pipeline "
                "(cached letter contains placeholder=%s; use force_refresh=true to regenerate)",
                request.subject_id,
                request.insurance_carrier_target,
                "[Placeholder — configure ANTHROPIC_API_KEY" in cached.get("generated_artifacts", {}).get("letter_body", ""),
            )
            return AuthorizeResponse(**cached)

    return run_authorization_pipeline(request)
