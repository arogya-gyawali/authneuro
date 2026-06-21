# AuthNeuro

**Prior authorization for epilepsy surgery — from FreeSurfer morphometry to a payer-ready Letter of Medical Necessity.**

AuthNeuro is a clinician-facing workflow that reads a patient's FreeSurfer `.stats` morphometry report, extracts quantitative neuroimaging measures (hippocampal volume loss, cortical thinning), combines them with a clinical indication, and drafts a Letter of Medical Necessity (LMN) for prior authorization. The finished letter is emailed to a payer review inbox via AgentMail and available as a PDF for the medical record.

---

## What it does

1. **Upload** a FreeSurfer morphometry report (e.g. `aseg.stats` from `recon-all`)
2. **Review** parsed structural measures with payer-threshold context
3. **Document** the clinical indication (type or dictate)
4. **Attest** to the imaging values that will appear in the letter
5. **Draft** the LMN — Claude synthesizes prose grounded in verified metrics
6. **Submit** — AgentMail dispatches the PDF to the configured payer outbox automatically

Raw MRI, DICOM, and unscanned NIfTI are **not** accepted on the main path. AuthNeuro expects post–`recon-all` text reports such as `aseg.stats`.

---

## Architecture

```mermaid
flowchart LR
  UI[Streamlit Surgeon Console] --> API[FastAPI backend]
  API --> CLAB[clabtoolkit metrics parse]
  API --> MEM[Agent Memory recall]
  API --> LC[LangCache semantic cache]
  API --> CLAUDE[Claude LMN synthesis]
  API --> REDIS[(Redis job state)]
  API --> PDF[ReportLab PDF]
  API --> MAIL[AgentMail outbox]
  API --> ARIZE[Arize AX tracing]
```

| Layer | Role |
|-------|------|
| **Streamlit** | Surgeon's Console — upload, intake, attestation, results |
| **FastAPI** | Metrics extraction, dictation, authorize pipeline, PDF delivery |
| **clabtoolkit** | Parse FreeSurfer `.stats` into structural KPIs |
| **Claude** | Draft LMN from clinical text + authoritative metrics |
| **Redis** | Exact-response cache and live job status polling |
| **LangCache** | Semantic cache for similar prior-auth letters |
| **Agent Memory** | Cross-case recall of payer-specific language (optional) |
| **AgentMail** | Programmable email outbox with PDF attachment |
| **Deepgram** | Clinical dictation transcription (optional) |
| **Arize / Sentry** | Observability and error tracking (optional) |

---

## Quick start

### Prerequisites

- **Python 3.11+** recommended
- **Redis** running locally (default `127.0.0.1:6379`)
- API keys for services you want live (minimum: `ANTHROPIC_API_KEY` for real letter synthesis)

### 1. Clone and install

```bash
git clone <repo-url>
cd authneuro

python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

pip install -r backend/requirements.txt
pip install -r frontend/requirements.txt
```

### 2. Configure environment

```bash
cp backend/.env.example backend/.env
```

Edit `backend/.env` and set at least:

| Variable | Required for | Notes |
|----------|----------------|-------|
| `ANTHROPIC_API_KEY` | Live LMN drafting | Without it, a placeholder letter is returned |
| `ANTHROPIC_MODEL` | Claude model | Default: `claude-opus-4-7` |
| `REDIS_HOST` / `REDIS_PORT` | Job state & cache | Local Redis for development |
| `DEEPGRAM_API_KEY` | Voice dictation | Optional |
| `AGENT_MAIL_API_KEY` / `AGENT_MAIL_INBOX_ID` | Auto email dispatch | Optional; PDF still downloadable |
| `LANGCACHE_*` | Semantic caching | Optional |
| `AGENT_MEMORY_*` | Payer memory recall | Optional |
| `ARIZE_*` / `SENTRY_DSN` | Telemetry | Optional |

Never commit `backend/.env`.

### 3. Start Redis

```bash
# macOS (Homebrew)
brew services start redis

# or Docker
docker run -d -p 6379:6379 redis:7
```

### 4. Run the backend

From the **repository root**:

```bash
uvicorn backend.main:app --reload --port 8001
```

- Health: [http://127.0.0.1:8001/health](http://127.0.0.1:8001/health)
- OpenAPI docs: [http://127.0.0.1:8001/docs](http://127.0.0.1:8001/docs)

### 5. Run the frontend

In a second terminal:

```bash
cd frontend
streamlit run app.py
```

Open the URL Streamlit prints (usually [http://localhost:8501](http://localhost:8501)).

Set `API_BASE_URL=http://127.0.0.1:8001` in `backend/.env` if the API is not on that host/port.

---

## Demo walkthrough

Sample morphometry files live in `sample_data/freesurfer_stats/`.

| File | Suggested MRN | Notes |
|------|---------------|-------|
| `MRN-10482_aseg.stats` | `MRN-10482` | Strong atrophy — good threshold demo |
| `sub-ctl-001_aseg.stats` | `sub-ctl-001` | Milder measures |
| `sub-epi-005_aseg.stats` | `sub-epi-005` | Epilepsy cohort naming |

**Suggested flow:**

1. Upload `MRN-10482_aseg.stats`
2. Enter MRN `MRN-10482`, pick a payer, leave target structure as **left hippocampus**
3. Enter a clinical indication (e.g. refractory left temporal lobe epilepsy, failed AED trials)
4. Check the attestation box confirming imaging values
5. Click **Draft Letter of Medical Necessity**
6. Review the letter, AgentMail status, and download the PDF for the chart
7. Use **New case** to start another patient (avoids duplicate outbox emails)

---

## API overview

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/health` | Service and Redis status |
| `POST` | `/api/v1/metrics/extract` | Parse `.stats` → structural KPIs |
| `POST` | `/api/v1/dictate` | Transcribe clinical audio (Deepgram) |
| `POST` | `/api/v1/authorize` | Full pipeline → LMN + telemetry |
| `GET` | `/api/v1/jobs/{case_id}/state` | Live job status for UI polling |
| `GET` | `/api/v1/cases/{case_id}/lmn.pdf` | Download generated PDF |
| `GET` | `/api/v1/observability` | Sponsor stack status snapshot |

Interactive request/response schemas are in Swagger at `/docs`.

---

## Project structure

```
authneuro/
├── backend/
│   ├── main.py              # FastAPI app & authorize pipeline
│   ├── requirements.txt
│   └── .env.example         # Environment template (copy to .env)
├── frontend/
│   ├── app.py               # Streamlit entry point
│   ├── pages/
│   │   └── surgeon_console.py
│   ├── assets/              # UI media (e.g. loading animation)
│   └── requirements.txt
└── sample_data/
    └── freesurfer_stats/    # Demo .stats files
```

---

## Design notes

- **Metrics are authoritative.** Values in the LMN come from the parsed `.stats` file, not free text in the clinical note. The UI requires explicit physician attestation before drafting.
- **One draft, one outbox send.** Regenerate was removed from the UI because each successful authorize dispatches email via AgentMail. Use **New case** for a fresh submission.
- **Cache behavior.** Identical cases may be served from Redis without re-calling Claude or re-sending email (`skipped_cached_response` in telemetry).
- **Target structures.** Supported regions: left/right hippocampus, left/right amygdala (from `aseg.stats` row names).

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---------|----------------|-----|
| Button does nothing after draft | Backend 422/502; error may have been transient | Refresh; check red banner; see backend logs |
| `Could not locate '…' in …stats` | Target structure not in file | Match structure to report (e.g. left hippocampus) |
| Placeholder letter text | Missing `ANTHROPIC_API_KEY` | Add key to `backend/.env`, restart API |
| `temperature is deprecated` | Old client params | Use current `backend/main.py` (no temperature on Opus 4.7) |
| Email not sent | AgentMail keys missing or cache hit | Configure `AGENT_MAIL_*` or start **New case** |
| `Redis disconnected` | Redis not running | Start Redis; check `REDIS_HOST` / `REDIS_PORT` |

---

## License

Add your license here if open-sourcing.
