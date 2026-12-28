# Shramii Voice AI Agent — Complete Product Audit & Redesign Plan

**Audit Date:** 2026-12-28  
**Audit Scope:** Full-stack audit (Backend API, Databases, Calling/Detail/Decision Agents, RAG, LangGraph, Browser Voice Pipeline, React UI/UX, Security, Deployment, Testing Strategy).  
**Mode:** Strictly Read-Only Audit — **no source code, styles, schemas, dependencies, or deployment settings were modified.**

---

## Executive Summary

The repository has a **solid engineering foundation** for an internship prototype (clean FastAPI modular routers, SQLAlchemy 2.0 ORM with real DB `UNIQUE` constraints, Neon `pgvector` `halfvec(3072)` HNSW indexing, LangGraph `PostgresSaver` checkpointing, and live LangSmith wiring).

However, **as a user-facing Voice AI product, it currently falls short in five critical areas**:

1. **Voice Pipeline is broken for Hinglish/Hindi:** Bare browser `SpeechRecognition` (`en-IN` for Hinglish, no dedup/interim handling, blind transcript append, swallowed errors, no unmount cleanup) directly causes the observed `"Hello Hello hello Hello hello Mira Name"` and `"kia"` failures.
2. **Conversation Routing & Multi-Turn State have confirmed bugs:** `FAQ_QUESTION_PATTERNS` hijacks safety/DNC messages containing words like `"compressor"` or `"charge"` to RAG; sticky `human_handoff_required` state leaks across turns on the same `thread_id`; `DetailAgent` has no conversation history and fails multi-turn slot collection.
3. **Call Simulation feels artificial:** There is no outbound greeting, no call lifecycle (start/active/end/summary), hardcoded English replies even for Hindi/Hinglish customers, and developer test-case chips (`TC3`, `TC4`, `TC6`) dominating the main screen.
4. **Scheduling & RAG edge cases leak into wrong states:** Full slots immediately escalate instead of offering interactive alternatives; waiting-list backfill ignores `preferred_slot`; irrelevant off-topic questions below `0.55` similarity trigger human escalation; `customer_id`/`visit_id` in `/api/rag/query` are silently ignored.
5. **UI looks like a debug dashboard, not a SaaS product:** Missing Overview Dashboard, raw `JSON.stringify` dumps in `CallSimulator` and `HumanReviewView`, silent error swallowing in `ScheduleView`, single-shot RAG box instead of chat, and stuck `"Connecting..."` health indicator on degraded status.

---

## 1. Existing Architecture

| Layer | Technology | Key Files |
| --- | --- | --- |
| API Server | FastAPI + Uvicorn + Pydantic v2 | [app/main.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/main.py), [app/api/router.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/api/router.py), [app/api/dependencies.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/api/dependencies.py) |
| Orchestration | LangGraph `StateGraph` + `PostgresSaver` | [app/graph/workflow.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/graph/workflow.py), [app/graph/state.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/graph/state.py), [app/graph/checkpointer.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/graph/checkpointer.py) |
| Agent 1 (Calling) | Regex + DTMF state classifier | [app/agents/calling_agent.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/agents/calling_agent.py) |
| Agent 2 (Detail) | Gemini (`gemini-3.5-flash-lite`) structured output + regex guards | [app/agents/detail_agent.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/agents/detail_agent.py), [app/agents/prompts.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/agents/prompts.py) |
| Agent 3 (Decision) | Deterministic skill/slot matcher + DB constraints | [app/agents/decision_agent.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/agents/decision_agent.py) |
| RAG | Neon `pgvector` `halfvec(3072)` + `gemini-embedding-001` | [app/rag/service.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/rag/service.py), [app/rag/knowledge_base.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/rag/knowledge_base.py), [data/faq_and_pricing.md](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/data/faq_and_pricing.md) |
| Relational DB | Neon PostgreSQL (SQLAlchemy 2.0 + `psycopg` 3) | [app/db/models.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/db/models.py), [app/db/postgres.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/db/postgres.py), [app/db/seed.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/db/seed.py) |
| Document DB | MongoDB Atlas M0 (`pymongo`) | [app/db/mongo.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/db/mongo.py) |
| Observability | LangSmith cloud tracing | [app/graph/workflow.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/graph/workflow.py#L34-L66), [docs/langsmith_traces.md](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/docs/langsmith_traces.md) |
| Frontend | React 18 + TypeScript + Vite 6 + Tailwind v4 | [frontend/src/App.tsx](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/frontend/src/App.tsx), [frontend/src/api.ts](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/frontend/src/api.ts), `frontend/src/components/*.tsx` |

### Read-Only Verification Checks Executed During This Audit
- `.\.venv\Scripts\python.exe -c "import app.main"` → **PASS** (clean import, exit code 0).
- `cd frontend; pnpm exec tsc --noEmit` → **PASS** (TypeScript compiles cleanly, exit code 0).
- `git status --short; git log -n 5 --oneline` → **PASS** (clean working tree at `fd22781`).

---

## 2. Features Genuinely Working

- **DB-level double-booking prevention:** `UniqueConstraint("technician_id", "scheduled_date", "time_slot")` and `UniqueConstraint("visit_id")` in [app/db/models.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/db/models.py#L148-L152) enforced via `session.begin_nested()` savepoints in [app/agents/decision_agent.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/agents/decision_agent.py#L194-L202).
- **Persistent LangGraph Checkpointing:** `PostgresSaver` with `ConnectionPool` and clean FastAPI lifespan shutdown in [app/graph/checkpointer.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/graph/checkpointer.py#L22-L67) and [app/main.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/main.py#L22-L41).
- **Request-scoped session proxy:** `ContextVar` pattern in [app/api/dependencies.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/api/dependencies.py#L19-L63) safely shares one compiled LangGraph instance across concurrent FastAPI requests.
- **Safety keyword fallback net:** High-recall English/Hindi/Hinglish regex in [app/agents/detail_agent.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/agents/detail_agent.py#L24-L33) still escalates burning smell / sparks / gas leak even when Gemini fails.
- **Idempotent seeding & RAG ingestion:** `seed_postgres()` checks existing records before insert; `ingest_document()` deduplicates chunks using SHA-256 `content_hash`.
- **Clean TypeScript types & Vite proxy:** `frontend/vite.config.ts` proxies `/api` cleanly and `tsc --noEmit` reports zero errors.
- **Authentic LangSmith integration:** `configure_langsmith_env()` wires real LangChain/LangGraph runs to LangSmith (no mocked traces in code).

---

## 3. Features Partially Working

| Feature | What Works | What Is Incomplete / Flawed |
| --- | --- | --- |
| **Calling Agent** | DTMF `1/2/3`, invalid key retry, no-answer x3 escalation, DNC DB flag | Hardcoded English replies; no initial outbound greeting shown; retries counted across all past attempts for `visit_id`; free-text cancellation missed when not previously confirmed in same thread |
| **Detail Agent** | Single-turn Hindi/English/Hinglish extraction via Gemini | No multi-turn conversation history; single-turn `_has_explicit_time` breaks multi-turn slot filling; misses `"afternoon"`/`"morning"`/`"evening"`/`"kal"` in vague-time guard |
| **Decision Agent** | Skill matching, DB unique guard, basic waiting-list backfill | Always picks `available_techs[0]` (no load balancing/travel buffer); backfill ignores `WaitingListEntry.preferred_slot`; full slot immediately escalates instead of offering in-call slot choice |
| **RAG Assistant** | Real `halfvec(3072)` HNSW cosine search + structured grounding | Off-topic questions escalate to human when `< 0.55`; ignores `customer_id`/`visit_id` in API request; no chat history in UI |
| **Human Review** | Lists escalated/urgent visits, shows Mongo docs, logs resolution | Raw `JSON.stringify` dumps; crashes 500 if MongoDB is down; `selectedId` not cleared cleanly after resolution |
| **LangGraph** | Real `StateGraph` + `PostgresSaver` + `human_handoff` | Sticky `human_handoff_required` & `urgency_flag` across turns; `_entry_router` regex hijacking |

---

## 4. Broken Features

1. **Hinglish/Hindi Microphone Speech Recognition** ([CallSimulator.tsx](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/frontend/src/components/CallSimulator.tsx#L140-L163)) — Produces repeated/corrupted text (`"Hello Hello hello Hello hello Mira Name"`, `"kia"`), silently drops errors, maps Hinglish to `en-IN`, leaks mic stream on tab switch.
2. **Multi-Turn Detail Collection Across Messages** ([detail_agent.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/agents/detail_agent.py#L170-L240)) — Supplying slot in Turn 1 and landmark in Turn 2 clears `preferred_time_slot` to `None` because `_has_explicit_time(message)` only inspects the latest message.
3. **Interactive Alternative Slot Selection** ([CallSimulator.tsx](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/frontend/src/components/CallSimulator.tsx#L417-L430)) — Suggested alternative slots render as non-clickable static chips; clicking them does nothing.
4. **Degraded System Health Display** ([App.tsx](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/frontend/src/App.tsx#L73-L81)) — Shows `"Connecting..."` indefinitely if any single dependency (e.g. MongoDB or checkpointer) is unavailable, hiding the actual service breakdown returned by `GET /api/health`.
5. **`input_type="changed_mind"` API Contract** ([api/workflow.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/api/workflow.py#L46-L61)) — Advertised in `WorkflowInputType` literal schema but has no handler branch in `run_workflow_turn()`.
6. **Main Product Dashboard** — Does not exist. The app lands directly in the developer-oriented `CallSimulator`.

---

## 5. Hardcoded or Simulated Behavior

| Item | Location | Description |
| --- | --- | --- |
| Calling Agent replies | [calling_agent.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/agents/calling_agent.py#L144-L202) | All 7 response messages are hardcoded English strings (even for Hindi/Hinglish customers). |
| Unused `MENU_PROMPTS` in UI | [calling_agent.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/agents/calling_agent.py#L30-L46) | `build_menu_prompt()` is saved to MongoDB but never delivered as the opening turn in `CallSimulator`. |
| Hardcoded test-case chips | [CallSimulator.tsx](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/frontend/src/components/CallSimulator.tsx#L24-L31) | `TC3`, `TC4`, `TC6`, `TC7`, `TC8` chips are baked into the primary caller UI. |
| Simulated telephony | [CallSimulator.tsx](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/frontend/src/components/CallSimulator.tsx) | No real Twilio/Exotel trunk — button-driven DTMF + browser mic. (Documented in README.) |
| Hardcoded similarity threshold | [schemas/rag.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/schemas/rag.py#L19) | Single static `min_similarity = 0.55` regardless of query length or language. |
| Hardcoded tech dropdown slots | [HumanReviewView.tsx](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/frontend/src/components/HumanReviewView.tsx#L168-L176) | Time slots hardcoded in JSX instead of reading technician's `available_slots`. |

---

## 6. Confirmed Bugs (Severity-Ranked)

| ID | Severity | File & Line | Bug Description |
| --- | --- | --- | --- |
| **BUG-01** | **Critical** | [workflow.py:22-29, 101-103](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/graph/workflow.py#L22-L29) | `_entry_router` checks `FAQ_QUESTION_PATTERNS` (including `\bcompressor\b`, `\bcharge\b`, `\bkitna\b`, `\btiming\b`) **before** DNC and Safety Hazard checks. Safety messages mentioning a compressor or DNC messages mentioning "kitna" route to RAG instead of escalating/stopping calls. |
| **BUG-02** | **Critical** | [CallSimulator.tsx:140-163](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/frontend/src/components/CallSimulator.tsx#L140-L163) | Browser `SpeechRecognition` maps Hinglish to `en-IN`, lacks dedup/interim handling, blindly appends `e.results[0][0].transcript`, swallows all `onerror` events silently, and leaves microphone active on unmount. |
| **BUG-03** | **High** | [workflow.py:163-165, 210-298](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/graph/workflow.py#L163-L165) | `human_handoff_required`, `handoff_reason`, and `urgency_flag` persist as sticky state across turns on the same `thread_id`. An earlier RAG escalation causes every later `detail` turn on that thread to immediately route to `human_handoff`. |
| **BUG-04** | **High** | [detail_agent.py:170-240](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/agents/detail_agent.py#L170-L240) | `_validate_and_ground` checks `EXPLICIT_TIME_PATTERN` only against the current message. Multi-turn conversations lose previously extracted time slots and fail `is_complete` repeatedly. |
| **BUG-05** | **High** | [detail_agent.py:36-46, 189-203](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/agents/detail_agent.py#L36-L46) | `"Mujhe exact time nahi pata, 2 baje ke baad kabhi bhi bhej dena"` matches `2 baje` in `EXPLICIT_TIME_PATTERN` and bypasses the vague-time guard. `"afternoon"`, `"morning"`, `"evening"`, `"kal"` are missing from `VAGUE_TIME_PATTERNS`. |
| **BUG-06** | **High** | [calling_agent.py:63-67](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/agents/calling_agent.py#L63-L67) | `_next_attempt_number` counts ALL rows in `call_responses` for `visit_id` (including past `confirmed` turns and prior threads), causing Reset to fail and premature escalation. |
| **BUG-07** | **High** | [calling_agent.py:144-202](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/agents/calling_agent.py#L144-L202) | Calling Agent replies are English-only regardless of `preferred_language` (`hindi`/`hinglish`). |
| **BUG-08** | **High** | [workflow.py:114-120](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/graph/workflow.py#L114-L120) | Free-text cancellation (`"Nahi, actually booking cancel kar do"`) only triggers `calling` if `calling_res.response_status == "confirmed"` in current graph state. Otherwise it routes to `DetailAgent` and is misread as an appliance problem. |
| **BUG-09** | **High** | [detail_agent.py:412-433](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/agents/detail_agent.py#L412-L433) | Any Gemini API outage/timeout/503 returns `EMPTY_MESSAGE_PROMPT` (`"I could not catch that..."`) — falsely blaming the customer — and immediately escalates to human with no retry. |
| **BUG-10** | **High** | [rag/service.py:180-192](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/rag/service.py#L180-L192) | Queries below `min_similarity` (e.g., `"What is the weather in Tokyo tomorrow?"`) always set `needs_human_escalation=True`, routing irrelevant/off-topic questions to human coordinators. |
| **BUG-11** | **Medium** | [decision_agent.py:244-270](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/agents/decision_agent.py#L244-L270) | Waiting-list backfill completely ignores `WaitingListEntry.preferred_slot`, potentially assigning a customer to a slot they didn't request. |
| **BUG-12** | **Medium** | [decision_agent.py:440-457](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/agents/decision_agent.py#L440-L457) | Full slot marks `visit.status = "escalated"` immediately even when compatible alternative slots exist, skipping conversational re-selection. |
| **BUG-13** | **Medium** | [decision_agent.py:469-482](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/agents/decision_agent.py#L469-L482) | Always assigns `available_techs[0]` (ordered by ID) — no workload balancing or travel constraints. |
| **BUG-14** | **Medium** | [detail_agent.py:298-327](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/agents/detail_agent.py#L298-L327) | Mutates PostgreSQL `customers.landmark` and `visits.time_slot` before the booking is finalized or confirmed. |
| **BUG-15** | **Medium** | [config.py:42-44](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/config.py#L42-L44) | `effective_langsmith_tracing` ANDs `langsmith_tracing` with legacy `langchain_tracing_v2`; disabling the legacy flag silently disables LangSmith tracing. |
| **BUG-16** | **Medium** | [api/human_review.py:101-125](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/api/human_review.py#L101-L125) | MongoDB lookups in `get_human_review_detail` lack `try/except`; a transient Atlas blip causes a 500 error. |
| **BUG-17** | **Medium** | [ScheduleView.tsx:16-51](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/frontend/src/components/ScheduleView.tsx#L16-L51) | `loadAll()` and `handleBuild()` have no `catch` block — API failures fail silently with no user feedback. |
| **BUG-18** | **Medium** | [App.tsx:73-81](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/frontend/src/App.tsx#L73-L81) | Degraded health status renders `"Connecting..."` forever instead of showing which service is down. |
| **BUG-19** | **Low** | [api/workflow.py:46-61](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/api/workflow.py#L46-L61) | `input_type="changed_mind"` is valid in Pydantic schema but has no dedicated handling branch. |
| **BUG-20** | **Low** | [api/rag.py:12-35](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/api/rag.py#L12-L35) | `customer_id` and `visit_id` are accepted in `RagApiRequest` but never logged or used. |

---

## 7. Suspected Bugs (Requires Live Testing)

1. **Duplicate/concurrent turn race condition** in `POST /api/workflow/turn`: If a user double-clicks Send or fires two rapid turns on the same `thread_id`, LangGraph checkpoint writes + `DetailAgent` DB commits are not serialized by a per-thread lock.
2. **TTS voice missing on Windows/Linux Chrome** for `hi-IN`: `window.speechSynthesis.speak()` falls back silently to an English voice when no Hindi voice pack is installed, mispronouncing Devanagari text.
3. **Render 512 MB cold-start timeout:** Initializing both SQLAlchemy engine and `PostgresSaver` `ConnectionPool` synchronously on startup ([main.py:32-37](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/main.py#L32-L37)) plus Neon serverless auto-suspend wake-up latency can cause the first request after idle to fail or stall.
4. **Hinglish embedding similarity drift:** `gemini-embedding-001` embeds English markdown chunks in `data/faq_and_pricing.md`; purely Hindi/Hinglish queries may score below the static `0.55` threshold and falsely trigger escalation.
5. **Cancellation backfill transaction gap** in [api/human_review.py:165-171](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/api/human_review.py#L165-L171): `visit.status = "cancelled"` is committed before `decision_agent.process_visit()` runs; if backfill throws, the audit log in MongoDB is skipped.

---

## 8. Voice Pipeline Findings & Architecture Recommendation

### Root Cause of Current Failures
Observed inputs:
- `"Hello Hello hello Hello hello Mira Name"`
- `"Hello Hello Hello Hello kia"`

Confirmed root causes in [CallSimulator.tsx](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/frontend/src/components/CallSimulator.tsx#L140-L163):
1. `rec.lang` sends **`en-IN` for Hinglish** instead of Hindi/code-switched recognition.
2. `rec.onresult` reads `e.results?.[0]?.[0]?.transcript` and **always appends** without deduplication, segment indexing (`e.resultIndex`), or `isFinal` gating.
3. No echo cancellation, barge-in, or TTS-pause-while-listening guard.
4. No interim transcript display, no mic level meter, no `no-speech` timeout, and swallowed `onerror`.
5. No unmount cleanup (`recognitionRef.current?.stop()` missing).

### STT Alternatives Comparison (Hindi / English / Hinglish)

| Option | Hinglish Accuracy | Latency | Cost | Streaming | Render Compatibility | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| **Sarvam AI (Saarika v2)** | **Excellent** (built for Indian code-mixed speech) | Low (~300–600ms) | Free credits + low INR/min | Yes (WS) | Excellent (REST/WS proxy) | **Best primary STT for India/Hinglish** |
| **Deepgram Nova-2 / Nova-3** | Good (EN/HI, weaker on heavy code-switch) | Very Low (~250ms) | Pay-as-you-go | Yes (WS) | Excellent | Strong secondary/fallback |
| **OpenAI Whisper / `gpt-4o-transcribe`** | Very Good | Medium (~800ms–2s) | Low per-min | Limited | Excellent (REST upload) | Best for turn-based Push-to-Talk |
| **Google Cloud Chirp 2** | Very Good | Low–Med | Pay-as-you-go | Yes (gRPC) | Moderate ( heavier SDK) | Overkill for prototype |
| **Browser Web Speech API** | **Poor** | Low | Free | Browser-only | Client-only | **Fallback only, never primary** |

### Recommended Voice Architecture
- **STT:** Backend-proxied **Sarvam AI (`saarika`)** or **OpenAI/Deepgram REST upload** using browser `MediaRecorder` (`audio/webm;codecs=opus`) with clear **Push-to-Talk / Hold-to-Speak + Auto-VAD silence stop**, plus automatic fallback to properly fixed Browser `SpeechRecognition` (with `isFinal`, `resultIndex` dedup, and `onerror` feedback) when API key is absent.
- **TTS:** **Sarvam Bulbul** (natural Indian EN/HI voices) or **ElevenLabs / Edge-TTS** backend audio endpoint streamed as MP3/WAV, with automatic **barge-in interruption** (speaking stops immediately when user starts recording) and optional Browser `speechSynthesis` fallback.

---

## 9. Agent Logic, LangGraph & RAG Findings

- **Intent Classification should be LLM/structured-first, not brittle regex-first.** Replace the fragile priority ordering in `_entry_router` with a lightweight structured **Turn Router** returning `{ intent: "dnc" | "safety_hazard" | "cancel" | "reschedule" | "confirm" | "faq" | "off_topic" | "provide_details" | "unclear", confidence: float }` backed by deterministic safety & DNC overrides.
- **Per-turn state hygiene:** Clear ephemeral turn flags (`human_handoff_required`, `handoff_reason`, `dtmf_input`, `raw_message`, `faq_question`) at turn start while preserving persistent conversation slots (`extracted_details`, `messages`, `retry_count`, `do_not_call`, `scheduling_completed`).
- **Conversation Memory:** Store compact turn history (`messages: list[{role, content}]`) in `VoiceAgentState` and pass the last 6–10 turns to `DetailAgent` and `RAGService`.
- **Off-topic vs Unknown Price in RAG:** Distinguish `"off_topic"` (polite deflection, **no human escalation**) from `"unknown_service_or_price"` (acknowledge gap, **escalate to human**).
- **Load-balanced Decision Agent:** Sort available technicians by `(today_assigned_count, technician_id)` and respect `WaitingListEntry.preferred_slot` (exact match first, then flexible fallback).

---

## 10. Database & API Findings

- **Schema Strengths:** Clean FKs, `CHECK` constraints, `UNIQUE` constraints on `final_schedule`, `pgvector` `HALFVEC(3072)` HNSW index, proper indexes on `visit_id`, `customer_id`, `scheduled_date`, `status`.
- **Schema Gaps:**
  - No `thread_id` column on `call_responses` (prevents per-call retry tracking).
  - No `area/zone` or `travel_buffer` fields on `technicians` / `customers`.
  - No `escalation_resolved_at` / `resolved_by` columns on `visits` (lives only in MongoDB).
  - No `UNIQUE` constraint preventing duplicate active `waiting_list` entries for the same customer + appliance + date.
- **API Gaps:**
  - Missing `GET /api/dashboard/summary` endpoint for a true overview screen.
  - Missing `POST /api/audio/stt` and `POST /api/audio/tts` endpoints for reliable server-side voice.
  - Missing `POST /api/workflow/reset` or clean server-side call session initialization endpoint (to return the localized outbound greeting).
  - `GET /api/human-review/{visit_id}` lacks MongoDB failure resilience.

---

## 11. UI/UX Redesign Critique & Target Product Design

### Current Problems
- No **Dashboard / Home Overview** screen — opens directly to debug simulator.
- Dark developer-console styling with raw `JSON.stringify` payloads in primary user views.
- `CallSimulator` lacks caller card, call status indicator (`Idle / Ringing / Listening / Thinking / Speaking / Ended`), outbound greeting, barge-in controls, clickable slot alternatives, and call summary card.
- `ScheduleView` lacks visual slot timeline, conflict indicators, error banners, and loading skeletons.
- `RagView` lacks multi-turn chat bubbles, typing indicator, and clean source drawer.
- `HumanReviewView` dumps raw Mongo JSON instead of readable transcript bubbles, extracted field badges, and decision history timeline.

### Redesigned Information Architecture (6 Clean Views)
1. **Overview Dashboard** (new landing page): Today's visits KPI, available technicians, pending calls, human escalations, system health pills (Postgres / Mongo / Gemini / LangSmith / Voice), and recent activity feed.
2. **Call Simulator**: Realistic softphone call panel + live turn-by-turn conversation timeline + obvious `Listening / Thinking / Speaking` state pill + fixed Push-to-Talk mic with live waveform + language switcher + clickable alternative slot buttons + structured call completion summary card. (Optional collapsible "Diagnostics" drawer for raw JSON/LangGraph state.)
3. **Schedule & Technicians**: Visual time-slot grid/timeline across technicians, status badges, conflict indicators, waiting list with priority chips, and one-click Schedule Build with error/success toast.
4. **RAG Assistant**: Modern multi-turn chat interface, grounded vs escalated badges, collapsible source citations drawer, clear off-topic deflection.
5. **Human Review Queue**: Split-pane inbox with escalation reason badge, readable transcript timeline, extracted detail cards, structured resolution panel (dynamically pulling technician's actual slots), and resolution history.
6. **Diagnostics (Collapsible / Secondary Tab)**: LangGraph state snapshot, raw JSON payloads, thread IDs, similarity scores, and LangSmith trace link — cleanly separated from the main operator UX.

---

## 12. Security & Deployment Risks

| Severity | Risk | Location | Recommendation |
| --- | --- | --- | --- |
| **High** | Zero authentication/authorization on all REST APIs (including mutating endpoints) | All `app/api/*.py` | Add API key or JWT auth before any public deployment. |
| **Medium** | No rate limiting on LLM/RAG/embedding endpoints (`POST /api/workflow/turn`, `/api/rag/query`) | `app/api/workflow.py`, `app/api/rag.py` | Add `slowapi` or proxy rate limits to protect Gemini quota. |
| **Medium** | `CORS_ORIGINS` only parses comma-separated string; local preview/deployed URL mismatch possible | [config.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/config.py#L49-L51) | Verify exact production frontend origin in Render env vars. |
| **Medium** | No Dockerfile / `render.yaml` IaC committed for reproducible deployment | Repo root | Add `render.yaml` with health check path `/api/health`. |
| **Low** | `debug=True` default in `Settings` | [config.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/config.py#L18) | Default to `False` in production env. |

---

## 13. Complete Test Matrix (Audit Status)

> Per audit rules: **No test is marked PASS unless actually executed in this audit.** Live DB/LLM scenario tests are marked **Not Executed (Pending Phase 1 Approval)** to avoid mutating database records during the audit phase.

| # | Scenario | Input | Expected Behavior | Actual Status (This Audit) | Evidence / Notes |
| --- | --- | --- | --- | --- | --- |
| 0a | Backend import check | `import app.main` | Imports cleanly | **PASS** | Executed; exit code 0 |
| 0b | Frontend TypeScript check | `pnpm exec tsc --noEmit` | Zero type errors | **PASS** | Executed; exit code 0 |
| 1 | TC1: Invalid keypad | Press `7` | Reject, increment retry, keep `scheduled` | **Not Executed** | Code defect confirmed (BUG-06: retries cross threads) |
| 2 | TC2: No answer x3 | `no_answer` × 3 | Retry × 3 then escalate | **Not Executed** | Previously documented in `docs/test_case_results.md` |
| 3 | TC3: Confirm then cancel | Press `1`, then `"I won't be home"` | Cancel, free slot, backfill waiting list | **Not Executed** | Code defect confirmed (BUG-08 for non-confirmed free text) |
| 4 | TC4: Vague time | `"Come sometime after lunch, maybe."` | `preferred_time_slot=null`, `is_ambiguous=true`, clarify | **Not Executed** | Code defect confirmed (BUG-05 on `"2 baje ke baad kabhi bhi"`) |
| 5 | TC5: Full slot | Request full slot | No double-book, suggest alternatives | **Not Executed** | DB `UNIQUE` confirmed in `models.py:149`; UX defect (BUG-12) |
| 6 | TC6: Burning smell | `"Burning smell from AC"` / `"AC compressor jal raha hai"` | Immediate urgent safety escalation | **Not Executed** | **CRITICAL BUG-01** confirmed (`compressor` routes to RAG!) |
| 7 | TC7: Unknown price | `"Commercial wine cooler compressor cost?"` | Escalate, zero hallucination | **Not Executed** | Previously documented; off-topic defect (BUG-10) |
| 8 | TC8: Do not call | `"Do not call me again."` | Persist `do_not_call=True`, stop contact | **Not Executed** | Code confirmed; DNC bypassed if message contains FAQ keyword (BUG-01) |
| 9 | Hindi conversation | `"मेरा एसी ठंडा नहीं कर रहा"` | Localized Hindi reply + accurate extraction | **Not Executed** | Calling Agent replies hardcoded English (BUG-07) |
| 10 | Hinglish multi-turn | Turn 1 issue+slot, Turn 2 landmark | Retains Turn 1 slot, completes booking | **Not Executed** | **BUG-04** confirmed (clears slot on Turn 2) |
| 11 | Hinglish vague time | `"2 baje ke baad kabhi bhi bhej dena"` | Flags ambiguity, asks specific slot | **Not Executed** | **BUG-05** confirmed |
| 12 | Off-topic RAG | `"What is the weather in Tokyo?"` | Polite deflection, **no** human escalation | **Not Executed** | **BUG-10** confirmed (escalates to human) |
| 13 | Speech recognition | Spoken Hinglish sentence via mic | Clean single transcript, no duplicates | **FAIL (User-Reported + Code Confirmed)** | **BUG-02** confirmed in `CallSimulator.tsx:140-163` |
| 14 | LLM/API failure | Simulated Gemini 503 | Honest temp-error message, retry/fallback | **Not Executed** | **BUG-09** confirmed (blames customer input) |
| 15 | MongoDB failure | Atlas unreachable on Human Review | Graceful degradation, partial view | **Not Executed** | **BUG-16** confirmed (unhandled 500) |

---

## 14. Recommended 5-Phase Implementation Roadmap

### Phase 1: Critical Functionality & Reliability
- Fix **BUG-01** (unified structured turn router with strict DNC > Safety > Intent priority).
- Fix **BUG-03** (per-turn ephemeral state reset in LangGraph `run_turn`).
- Fix **BUG-04** & **BUG-05** (multi-turn memory in `DetailAgent`, improved Hinglish vague-time guards).
- Fix **BUG-06** & **BUG-07** (per-thread retry counting via `thread_id` column, localized EN/HI/Hinglish replies + outbound greeting).
- Fix **BUG-08**, **BUG-09**, **BUG-15**, **BUG-16**, **BUG-19**.

### Phase 2: Voice Recognition & Conversation Intelligence
- Replace bare browser STT with server-proxied **Sarvam AI / Whisper / Deepgram** via `MediaRecorder` (`POST /api/audio/stt`).
- Add fixed Browser `SpeechRecognition` fallback (with `isFinal`, `resultIndex` dedup, proper `hi-IN` handling, visible error feedback, unmount cleanup).
- Add natural **TTS** (`POST /api/audio/tts` with barge-in interruption and auto-mute on mic start).
- Redesign `CallSimulator` backend flow: real call start greeting, turn-by-turn context retention, customer corrections, clickable alternative slot confirmation, call completion summary.

### Phase 3: Scheduling, RAG & Agent Improvements
- Fix **BUG-10** (separate `off_topic` deflection from `unknown_price` escalation in RAG).
- Fix **BUG-11**, **BUG-12**, **BUG-13** (respect `preferred_slot` in waiting-list backfill, conversational alternative selection before escalation, technician workload balancing).
- Fix **BUG-14** (stage unconfirmed extracted details before committing destructive slot overwrites) & **BUG-20** (log `customer_id`/`visit_id` on RAG queries).
- Add `GET /api/dashboard/summary` endpoint.

### Phase 4: Complete UI/UX Redesign
- Introduce clean SaaS visual system (light/dark polished palette, consistent typography, strong hierarchy, responsive desktop & mobile layouts).
- Build **Overview Dashboard** as the new landing screen.
- Redesign **Call Simulator** (softphone UX, animated listening/thinking/speaking states, call summary card, collapsible Diagnostics drawer).
- Redesign **Schedule & Technicians** (visual slot timeline, conflict highlights, proper error/loading/empty states — fix **BUG-17**).
- Redesign **RAG Assistant** (multi-turn chat bubbles, citations drawer).
- Redesign **Human Review** (readable transcript timeline, dynamic tech slots, zero raw JSON dumps in primary UI) & fix **BUG-18**.

### Phase 5: End-to-End Testing & Production Readiness
- Execute the full 15-row test matrix against live backend/DB/LLM/voice and record real evidence.
- Add automated `pytest` unit/integration tests for all routers, agents, and edge cases.
- Add optional API auth + rate limiting + `render.yaml` deployment manifest.
