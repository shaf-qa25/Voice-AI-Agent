# Integration Design — Shramii Voice AI Agent (V2)

This document explains how **FastAPI, LangGraph V2, Google Gemini, pgvector RAG, PostgreSQL, MongoDB, Sarvam AI, LangSmith, and the React frontend** work together.

---

## 1. End-to-End Architecture

```text
React + TypeScript + Vite Frontend (/ and /demo)
  ├── Text / Quick Actions ──────► POST /api/v2/workflow/turn
  └── Browser MediaRecorder Mic ─► POST /api/v2/voice/turn (multipart/form-data)
                                        │
                                        ▼
                            FastAPI Voice & Workflow Layer
                              ├── 1. Sarvam STT (audio -> transcript)
                              ├── 2. LangGraph VoiceAgentV2Workflow
                              │      ├── CallingMemoryService (B1: intent/DTMF/retries/DNC)
                              │      ├── RAGService (FAQ/pricing · Neon pgvector)
                              │      ├── DetailMemoryService (B2: EN/HI/Hinglish + safety)
                              │      └── DecisionMemoryService (B3: deterministic scheduling)
                              └── 3. Sarvam TTS (response_message -> WAV base64, optional)
                                        │
                 ┌──────────────────────┼──────────────────────┐
                 ▼                      ▼                      ▼
         Neon PostgreSQL          MongoDB Atlas           LangSmith Cloud
   (ACID + pgvector + Ckpts)   (Transcripts + Logs)    (Traces & Latencies)
```

---

## 2. Component Responsibilities

| Component | Role in System |
|---|---|
| **Frontend (`/demo`)** | Captures text, quick actions (`Confirm`, `Cancel`, `Reschedule`, `No Answer`), or `MediaRecorder` audio; persists `session_id` in `localStorage`; plays returned base64 WAV audio via browser `Audio` API; degrades cleanly to text when `tts_available=false`. |
| **FastAPI (`app/api/workflow_v2.py`, `app/api/voice.py`)** | Thin HTTP layer validating inputs (MIME type, 10 MB chunked upload cap, `session_id`, `visit_id`), injecting DB/workflow/Sarvam dependencies, and sanitizing errors (`SQLAlchemyError`, `PyMongoError`, `SarvamVoiceError`). |
| **Sarvam AI (`app/services/sarvam_voice.py`)** | Async `httpx` client handling STT (`saarika:v2.5`) and TTS (`bulbul:v3` recommended / `priya` voice). Uses explicit timeouts, up to 2 retries on `429`/`5xx`/timeouts, zero retries on `401`/`403`, and never logs API keys or audio bytes. |
| **LangGraph V2 (`app/graph/workflow_v2.py`)** | Orchestrates B1 → RAG / B2 → B3 with `PostgresSaver` checkpointing. Handles safety escalation on every turn, helpful repeat/greeting prompts without burning retries, and escaping `detail` on cancel/reschedule/FAQ/DNC. |
| **Google Gemini (`langchain-google-genai`)** | Used in RAG (`ChatGoogleGenerativeAI` with `GroundedRagResponse` structured output) and embeddings (`gemini-embedding-001`, 3072-dim). B1 intent, B2 rule extraction, and B3 scheduling remain deterministic for predictability and low latency. |
| **RAG (`app/rag/service.py`)** | Splits `data/faq_and_pricing.md` by `##` section with SHA-256 deduplication, stores vectors in `knowledge_chunks` (`HALFVEC(3072)` + HNSW cosine index), enforces `min_similarity = 0.55`, and escalates unknown pricing instead of hallucinating. |
| **Neon PostgreSQL** | System of record for `customers`, `technicians`, `visits`, `waiting_list`, `call_responses`, `final_schedule` (including `UNIQUE (technician_id, scheduled_date, time_slot)`), `knowledge_chunks`, and LangGraph checkpoint tables. |
| **MongoDB Atlas** | Stores flexible JSON audit history: `call_transcripts`, `extracted_details`, and `agent_decision_logs`. |
| **LangSmith** | Automatically captures LangGraph node transitions, latencies, inputs/outputs, and failures under project `shramii-voice-ai-agent`. |

---

## 3. Data & Turn Flow (`POST /api/v2/voice/turn`)

1. Client uploads recorded audio + `session_id` + `visit_id` (`multipart/form-data`).
2. `app/api/voice.py` validates MIME type, reads in 1 MB chunks (10 MB cap), and closes the upload in `finally`.
3. `SarvamVoiceService.transcribe_audio()` returns `SttTranscriptResponse` (`transcript`, `language_code`).
4. `VoiceAgentV2Workflow.run_turn()` resumes checkpointed state via `thread_id = session_id`, persists outcomes to PostgreSQL + MongoDB, and traces to LangSmith.
5. `SarvamVoiceService.synthesize_speech()` converts `response_message` into base64 WAV audio. If TTS fails, the endpoint **still returns HTTP `200`** with `transcript`, full `workflow_response`, `audio=null`, `tts_available=false`, and a safe warning.

---

## 4. Reliability, Security & Boundaries
- **Secrets management:** All credentials loaded via `app/config.py` (`Settings` from environment/`.env`). Never logged or returned in API responses.
- **Safety priority:** Burning smell, smoke, sparks, electric shock, gas leak, and fire escalate immediately on any turn.
- **DNC priority:** Opt-out phrases override DTMF, FAQ, and booking actions.
- **Live telephony boundary:** Exotel PSTN outbound calling (Phase C2) is paused pending KYC, ExoPhone Caller ID, and active Voicebot Flow setup; the core assignment runs completely over the deployed web interface + Sarvam voice APIs.
