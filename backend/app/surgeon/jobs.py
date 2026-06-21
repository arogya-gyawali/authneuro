"""In-memory job-state registry for live status polling.

The authorize endpoint is synchronous, but it updates this registry as it
progresses through cache-check / LLM-call / letter-build stages so a client
can poll GET /api/v1/jobs/{job_id}/state from a background thread to show
live progress while the main request is still in flight.
"""

import time

_jobs: dict[str, dict] = {}
_MAX_JOBS = 500


def set_state(job_id: str, state: str) -> None:
    _jobs[job_id] = {"state": state, "updated_at": time.time()}
    if len(_jobs) > _MAX_JOBS:
        oldest = sorted(_jobs.items(), key=lambda kv: kv[1]["updated_at"])[: len(_jobs) - _MAX_JOBS]
        for key, _ in oldest:
            _jobs.pop(key, None)


def get_state(job_id: str) -> dict | None:
    return _jobs.get(job_id)
