# Shramii Voice AI Agent

A bilingual (**English, Hindi, and Hinglish**) AI voice assistant for home appliance repair bookings in India — built with **FastAPI, LangGraph v2, Sarvam AI STT/TTS, Google Gemini, Neon PostgreSQL (`pgvector` `halfvec(3072)`), MongoDB Atlas, LangSmith, and React + TypeScript + Vite**.

---

## Project Overview

Shramii automates pre-visit confirmation calls for home appliance repairs:
- Confirms, cancels, or reschedules scheduled visits via natural Hindi/Hinglish/English speech, text, or DTMF (`1`, `2`, `3`).
- Collects appliance problem, city/area/address, landmark, preferred date, and canonical time slot across multi-turn conversations.
- Answers verified FAQ & pricing questions from the knowledge base and escalates unknown pricing rather than inventing numbers.
- Detects urgent safety hazards (burning smell, smoke, sparks, electric shock, gas leak, fire) on **any** turn and escalates immediately to a human coordinator.
- Enforces Do-Not-Call (DNC) requests with highest priority.
- Uses deterministic scheduling rules to match skill-compatible technicians, prevent double-bookings, suggest alternative slots, and manage waiting-list backfill.

---

## Architecture & Core Features

- **Agent 1 — Calling Agent (B1)** ([app/services/calling_service.py](app/services/calling_service.py), [app/services/calling_intent.py](app/services/calling_intent.py)): Deterministic intent classification (EN/HI/Hinglish + Devanagari), DTMF keypad handling (`1`/`2`/`3`/`7`), bounded retries, changed-mind detection, and DNC enforcement.
- **Agent 2 — Detail Agent (B2)** ([app/services/detail_service.py](app/services/detail_service.py), [app/services/detail_extractor.py](app/services/detail_extractor.py)): Multi-turn slot collection with vague-problem clarification before address, generalized Hindi/Hinglish/English city/locality/free-form address extraction, cross-turn detail preservation, vague-time clarification, and deterministic safety-hazard overrides.
- **Agent 3 — Decision Agent (B3)** ([app/services/decision_service.py](app/services/decision_service.py)): Skill/slot matching, DB-level double-booking prevention (`UNIQUE (technician_id, scheduled_date, time_slot)`), waitlist position & alternative-slot suggestions, cancellation backfill recommendations, and one-line explanations.
- **RAG Knowledge System** ([app/rag/service.py](app/rag/service.py), [data/faq_and_pricing.md](data/faq_and_pricing.md)): Section-chunked markdown ingested with SHA-256 idempotency, `gemini-embedding-001` (`halfvec(3072)` + HNSW cosine index on Neon PostgreSQL), `min_similarity = 0.55`, and strict grounding (`GroundedRagResponse`).
- **LangGraph V2 Orchestrator** ([app/graph/workflow_v2.py](app/graph/workflow_v2.py)): Stateful `StateGraph` with `PostgresSaver` checkpointing, entry safety/repeat/greeting/issue routing, mid-detail escape for cancel/reschedule/FAQ/DNC, RAG node, and terminal `human_escalation`.
- **Sarvam Voice Service** ([app/services/sarvam_voice.py](app/services/sarvam_voice.py), [app/api/voice.py](app/api/voice.py)): Async `httpx` client for Sarvam STT (`POST /api/voice/stt`), TTS (`POST /api/voice/tts`), and combined voice turns (`POST /api/v2/voice/turn`) with timeouts, bounded retries on `429`/`5xx`, chunked upload validation, and graceful text fallback if TTS fails.
- **Frontend (B4 + B5)** (`frontend/src/components/shramii/`): Shramii landing page (`/`) and dedicated Live Demo page (`/demo`) featuring browser `MediaRecorder` voice input, audio reply playback, quick actions (`Confirm`, `Cancel`, `Reschedule`, `No Answer`), live conversation status, and booking update cards.

---

## Tech Stack

| Layer | Technology |
|---|---|
| Backend API | Python 3.12 (`>=3.12,<3.13`), FastAPI, Uvicorn, Pydantic v2, `httpx`, `python-multipart` |
| Orchestration | LangGraph (`StateGraph` + `PostgresSaver`), LangChain Core |
| LLM & Embeddings | Google Gemini (`gemini-3.5-flash-lite`, `gemini-embedding-001` 3072-dim) |
| Voice (STT / TTS) | Sarvam AI (`saarika:v2.5` STT, `bulbul:v3` TTS recommended — see Known Limitations) |
| Databases | Neon PostgreSQL (`pgvector` `halfvec(3072)` + HNSW) & MongoDB Atlas |
| Observability | LangSmith Cloud Tracing |
| Frontend | React 18, TypeScript, Vite 6, Tailwind CSS v4, Lucide Icons (`pnpm`) |
| Testing | `pytest` (`334` passing tests), Vite / TypeScript production build |

---

## Prerequisites

- **Python** `3.12.x` (and `uv` recommended)
- **Node.js** `20+` and **`pnpm`**
- **Neon PostgreSQL** database with `pgvector` extension enabled
- **MongoDB Atlas** M0 cluster (or compatible MongoDB instance)
- **Google AI Studio** API key (`GOOGLE_API_KEY`)
- **Sarvam AI** API key (`SARVAM_API_KEY`)
- **LangSmith** API key (`LANGSMITH_API_KEY`, free Developer plan)

---

## Local Installation & Setup

### 1. Environment Variables
Copy [.env.example](.env.example) to `.env` (never commit `.env`):
```powershell
copy .env.example .env
```

Required variable names from `.env.example` (never share secret values):
- **App & CORS:** `APP_NAME`, `APP_ENV`, `DEBUG`, `HOST`, `PORT`, `CORS_ORIGINS`, `CORS_ORIGIN_REGEX`
- **Google Gemini:** `GOOGLE_API_KEY`, `GEMINI_MODEL`, `GEMINI_EMBEDDING_MODEL`, `EMBEDDING_DIM`
- **Sarvam Voice:** `SARVAM_API_KEY`, `SARVAM_STT_MODEL`, `SARVAM_TTS_MODEL`, `SARVAM_TTS_VOICE`
- **Databases:** `DATABASE_URL`, `MONGODB_URI`, `MONGODB_DB_NAME`
- **LangSmith:** `LANGSMITH_TRACING`, `LANGSMITH_PROJECT`, `LANGSMITH_ENDPOINT`, `LANGSMITH_WORKSPACE_ID`, `LANGSMITH_API_KEY` (legacy optional: `LANGCHAIN_TRACING_V2`, `LANGCHAIN_PROJECT`)
- **Frontend (`frontend/.env.example`):** `VITE_API_BASE_URL` (leave empty locally to use Vite's `/api` proxy to `http://127.0.0.1:8000`)

### 2. Backend Setup
```powershell
uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe -e .
.venv\Scripts\python.exe -m app.db.seed
.venv\Scripts\python.exe -m app.rag.ingest
.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000
```
OpenAPI docs: `http://127.0.0.1:8000/docs`

### 3. Frontend Setup
```powershell
cd frontend
pnpm install
pnpm dev
```
Open `http://127.0.0.1:5173/` (Landing page) and `http://127.0.0.1:5173/demo` (Live Demo).

---

## Key API Endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/`, `/health` | Lightweight liveness checks |
| `GET` | `/api/health` | Deep readiness check (DB, checkpointer, Gemini, Sarvam, LangSmith) |
| `POST` | `/api/v2/workflow/turn` | Execute one stateful turn of the v2 LangGraph workflow |
| `POST` | `/api/v2/voice/turn` | Multipart audio upload → Sarvam STT → LangGraph V2 → Sarvam TTS |
| `POST` | `/api/voice/stt` | Standalone Sarvam STT transcription |
| `POST` | `/api/voice/tts` | Standalone Sarvam TTS synthesis |
| `POST` | `/api/rag/query` | Standalone grounded FAQ / pricing query |
| `GET` / `PATCH` | `/api/visits`, `/api/visits/{id}` | List, inspect, and update repair visits |
| `GET` / `PATCH` | `/api/customers`, `/api/customers/{id}` | Customer lookup and updates |
| `GET` | `/api/technicians`, `/api/technicians/{id}/availability` | Technician skills & slot availability |
| `GET` / `PATCH` | `/api/waiting-list` | Waiting-list management |
| `GET` / `POST` | `/api/schedule`, `/api/schedule/build` | Schedule inspection & batch building |
| `GET` / `POST` | `/api/human-review`, `/api/human-review/{visit_id}/resolve` | Human escalation queue |

*(Legacy `/api/workflow/turn` remains available for backward compatibility.)*

---

## Database Integration (Polyglot Persistence)

- **Neon PostgreSQL:** Operational relational schema with ACID constraints (`customers`, `technicians`, `visits`, `waiting_list`, `call_responses`, `final_schedule`), RAG vectors (`knowledge_chunks` using `HALFVEC(3072)` + HNSW cosine index), and LangGraph `PostgresSaver` checkpoint tables (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations`).
- **MongoDB Atlas:** Flexible conversation transcripts, detail snapshots, and decision audit logs (`call_transcripts`, `extracted_details`, `agent_decision_logs`).

---

## LangSmith Observability

Set `LANGSMITH_TRACING=true`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT="shramii-voice-ai-agent"`, and `LANGSMITH_ENDPOINT` (e.g., `https://aws.api.smith.langchain.com` for AWS region). Every LangGraph node transition and LLM invocation streams to LangSmith. Verified traces are documented in [docs/langsmith_traces.md](docs/langsmith_traces.md).

---

## Testing Instructions

```powershell
# Full backend test suite (mocked, zero live DB/API mutations)
.venv\Scripts\pytest.exe -q

# Focused v2 & voice regression suites
.venv\Scripts\pytest.exe tests\test_langgraph_v2.py tests\test_workflow_v2_rag.py tests\test_voice_api.py tests\test_sarvam_voice.py tests\test_voice_conversation_fixes.py tests\test_detail_question_order.py tests\test_address_extraction.py -v

# Frontend TypeScript & Vite production build
cd frontend
pnpm build

# Whitespace / formatting check
git diff --check
```

---

## Deployment Information

- **Backend (Render):** `https://voice-ai-agent-1jcx.onrender.com` — build: `pip install --upgrade pip && pip install .`, start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`, health check: `/health`.
- **Frontend (Vercel):** `https://voice-ai-agent-blond.vercel.app/` — root dir: `frontend`, build: `pnpm build`, output: `dist`, env var: `VITE_API_BASE_URL` set to the Render backend URL (no trailing slash).
- Set `CORS_ORIGINS` on Render to the exact Vercel origin (no `*`).

---

## Documentation & Submission Deliverables

- [Agent Flow Diagram (Mermaid)](docs/agent_flow_diagram.md)
- [Integration Design Document](docs/integration_design.md)
- [Mandatory Test Case Results](docs/test_case_results.md)
- [LangSmith Cloud Traces](docs/langsmith_traces.md)
- [10 JSONL Training Examples](data/training_examples.jsonl)
- [FAQ & Repair Price List Knowledge Base](data/faq_and_pricing.md)
- [3-Minute Demo Video Script & Recording Checklist](docs/demo_video_script.md)

---

## Known Limitations

- **Sarvam TTS model deprecation:** Render production logs confirmed Sarvam deprecated `bulbul:v2` (returning HTTP `400`). Set `SARVAM_TTS_MODEL=bulbul:v3` and `SARVAM_TTS_VOICE=priya` in Render environment variables (live-verified `HTTP 200 OK`) — `bulbul:v2` may still appear in `.env.example` until the next config sync commit.
- **Sarvam STT deprecation notice:** Sarvam docs recommend migrating from `saarika:v2.5` to `saaras:v4` with `mode="transcribe"`; `saarika:v2.5` continues working for now.
- **Browser chat transcript on refresh:** Visible chat bubbles are stored in React state, so refreshing `/demo` clears the visual history even though `session_id` and updated DB booking statuses persist.
- **Live telephony paused:** Browser microphone + Sarvam STT/TTS is active on `/demo`. Exotel PSTN outbound calling is intentionally paused pending account KYC, ExoPhone Caller ID, and active Voicebot Flow setup.
- **No end-user authentication:** Intentionally omitted for this assignment prototype.
- **Demo video:** Script and checklist are ready in [docs/demo_video_script.md](docs/demo_video_script.md); the video file itself has **not** been recorded yet.
