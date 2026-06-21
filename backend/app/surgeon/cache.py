"""Cache layer for the Surgeon's Console backend.

Tries a real local Redis instance first; if unavailable, falls back to an
in-memory fakeredis instance so the API and the /health check behave
identically either way — the rest of the app only needs to know whether a
cache backend is connected, not which one.
"""

import hashlib
import json
import os

REDIS_URL = os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0")
CACHE_TTL_SECONDS = 60 * 60

_client = None
_backend = "disconnected"


def _connect() -> None:
    global _client, _backend
    try:
        import redis

        client = redis.Redis.from_url(REDIS_URL, socket_connect_timeout=0.5, socket_timeout=0.5)
        client.ping()
        _client = client
        _backend = "redis"
        return
    except Exception:
        pass
    try:
        import fakeredis

        _client = fakeredis.FakeStrictRedis()
        _backend = "fakeredis"
    except Exception:
        _client = None
        _backend = "disconnected"


_connect()


def is_connected() -> bool:
    return _client is not None


def backend_name() -> str:
    return _backend


def make_cache_key(payload: dict) -> str:
    relevant = {
        "subject_id": payload.get("subject_id"),
        "clinical_indication": payload.get("clinical_indication"),
        "insurance_carrier_target": payload.get("insurance_carrier_target"),
        "target_structure": payload.get("target_structure"),
        "diagnosis_code": payload.get("diagnosis_code"),
        "urgency_level": payload.get("urgency_level"),
    }
    digest = hashlib.sha256(json.dumps(relevant, sort_keys=True).encode()).hexdigest()
    return f"authneuro:case:{digest}"


def get(key: str) -> dict | None:
    if _client is None:
        return None
    raw = _client.get(key)
    if raw is None:
        return None
    return json.loads(raw)


def set(key: str, value: dict) -> None:
    if _client is None:
        return
    _client.set(key, json.dumps(value), ex=CACHE_TTL_SECONDS)
