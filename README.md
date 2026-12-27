# Shramii Voice AI Agent

An AI-powered **Voice Agent operations prototype** for a home appliance repair service (10 tomorrow visits, 3 technicians, 4 waiting-list customers), built with **LangGraph, LangChain, Google Gemini, Neon PostgreSQL (`pgvector` `halfvec(3072)`), MongoDB Atlas, LangSmith, FastAPI, and React + TypeScript**.

---

## Architecture Overview

- **Agent 1 — Calling Agent** ([app/agents/calling_agent.py](app/agents/calling_agent.py)): Multilingual IVR (`1` confirm, `2` cancel, `3` reschedule), invalid-key & no-answer retry limits, changed-mind cancellation detection, and Do-Not-Call (DNC) enforcement.
- **Agent 2 — Detail Agent** ([app/agents/detail_agent.py](app/agents/detail_agent.py)): English/Hindi/Hinglish structured extraction via Gemini (`gemini-3.5-flash-lite`) with anti-hallucination grounding guardrails, vague-time clarification, and deterministic safety-hazard override.
- **RAG Knowledge System** ([app/rag/service.py](app/rag/service.py)): `gemini-embedding-001` (3072-dim) stored in Neon PostgreSQL using **`halfvec(3072)` + HNSW cosine index** (zero local PyTorch/ChromaDB — lightweight for Render 512 MB). Strictly answers from context and escalates unknown prices.
- **Agent 3 — Decision Agent** ([app/agents/decision_agent.py](app/agents/decision_agent.py)): Skill/slot matching, DB-level double-booking prevention (`UNIQUE (technician_id, scheduled_date, time_slot)`), waiting-list backfill on cancellations, alternative slot suggestions, urgent safety escalation, and one-line explanations.
- **LangGraph Workflow** ([app/graph/workflow.py](app/graph/workflow.py)): Stateful `StateGraph` backed by **`PostgresSaver`** (persistent Neon checkpoints), retry bounds, duplicate-scheduling guard, explicit `human_handoff` terminal node, and live **LangSmith** cloud tracing.
- **FastAPI Backend** ([app/main.py](app/main.py)): Modular `/api/*` REST API with OpenAPI docs at `/docs`.
- **React + TypeScript Dashboard** (`frontend/`): Call Simulator (with Browser Web Speech API `hi-IN`/`en-IN` mic & TTS), Schedule & Technicians Grid, RAG Assistant, and Human Review Escalation Queue.

### Why Two Databases? (Polyglot Persistence)
- **Neon PostgreSQL:** Structured relational data + ACID constraints (`customers`, `technicians`, `visits`, `waiting_list`, `call_responses`, `final_schedule`), **`pgvector` `halfvec(3072)`** (`knowledge_chunks`), and **LangGraph `PostgresSaver`** checkpoint tables.
- **MongoDB Atlas M0:** Flexible JSON documents & audit history (`call_transcripts`, `extracted_details`, `agent_decision_logs`).

---

## Documentation & Submission Artifacts
- [Test Case Results (All 8 Mandatory Scenarios)](docs/test_case_results.md)
- [LangSmith Cloud Traces (Success + Escalated)](docs/langsmith_traces.md)
- [Agent Flow Diagram (Mermaid)](docs/agent_flow_diagram.md)
- [One-Page Integration Design](docs/integration_design.md)
- [10 JSONL Training Examples](data/training_examples.jsonl)
- [FAQ & Repair Price List Knowledge Base](data/faq_and_pricing.md)

---

## Local Setup & Run

### 1. Environment Variables
```powershell
copy .env.example .env
```
Fill in:
- `GOOGLE_API_KEY` (Google AI Studio — model default: `gemini-3.5-flash-lite`, embedding: `gemini-embedding-001`)
- `DATABASE_URL` (Neon PostgreSQL with `pgvector`)
- `MONGODB_URI` (MongoDB Atlas M0)
- `LANGSMITH_API_KEY`, `LANGSMITH_ENDPOINT` (e.g. `https://aws.api.smith.langchain.com` for AWS region)

### 2. Backend Setup (Python 3.12 via `uv`)
```powershell
uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe -e .
.venv\Scripts\python.exe -m app.db.seed
.venv\Scripts\python.exe -m app.rag.ingest
.venv\Scripts\uvicorn.exe app.main:app --reload
```
API docs: `http://127.0.0.1:8000/docs`

### 3. Frontend Setup (`pnpm`)
```powershell
cd frontend
pnpm install
pnpm dev
```
Dashboard: `http://127.0.0.1:5173`

### 4. Verification Scripts
```powershell
.venv\Scripts\python.exe -m app.db.verify
.venv\Scripts\python.exe -m app.rag.verify
.venv\Scripts\python.exe -m app.agents.verify_decision
.venv\Scripts\python.exe -m app.graph.verify_graph
.venv\Scripts\python.exe -m app.graph.verify_persistence
.venv\Scripts\python.exe -m app.api.verify_api
```

---

## Key API Endpoints
- `GET /health` · `GET /api/health`
- `GET /api/customers` · `GET /api/customers/{id}` · `PATCH /api/customers/{id}`
- `GET /api/visits` · `GET /api/visits/{id}` · `PATCH /api/visits/{id}`
- `GET /api/technicians` · `GET /api/technicians/{id}/availability`
- `GET /api/waiting-list` · `PATCH /api/waiting-list/{id}`
- `POST /api/workflow/turn`
- `GET /api/schedule` · `POST /api/schedule/build`
- `POST /api/rag/query`
- `GET /api/human-review` · `GET /api/human-review/{visit_id}` · `POST /api/human-review/{visit_id}/resolve`

---

## Known Prototype Limitations
- **No authentication** on API endpoints (intentionally out of scope for this assignment prototype).
- **Simulated telephony:** Uses UI keypad + Browser Web Speech API instead of a live Exotel/Twilio trunk.
- **Free-tier hosting caveat:** Render's 512 MB free instance is suited only for lightweight prototype demos, not production SLAs.
- **Gemini free-tier quota:** Transient `503` spikes can occur; SDK retry is enabled and deterministic safety fallbacks prevent crashes.

---

## 3-Minute Demo Video Script
1. **0:00–0:30 — Problem & Architecture:** Show the dashboard header (`All Services Live`) and briefly explain the 3 agents + RAG + Neon PostgreSQL (`pgvector` `halfvec(3072)`) + MongoDB Atlas + LangSmith.
2. **0:30–1:15 — Call Simulator:** Select a visit → press `7: Invalid Key` (retry) → send Hinglish message (`"Mera AC cooling nahi kar raha..."`) → show live structured JSON extraction → click `TC6: Burning smell` → show immediate `Human Escalation Triggered` banner.
3. **1:15–1:55 — Schedule & Technicians:** Open **Schedule & Techs**, show 3 technicians + 4 waiting-list customers, click **Build Schedule (Agent 3)**, highlight skill matching & one-line reasons.
4. **1:55–2:30 — RAG Assistant:** Click `"How much does AC gas refill cost?"` (`₹2,499`, grounded) → click `"commercial wine cooler compressor replacement"` (escalated, zero hallucination).
5. **2:30–3:00 — Human Review & LangSmith:** Open **Human Review**, inspect MongoDB transcripts/decision logs, resolve a case, and finish on the live LangSmith cloud trace URL showing every agent span.
