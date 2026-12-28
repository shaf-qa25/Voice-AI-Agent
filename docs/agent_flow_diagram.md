# LangGraph V2 Agent Flow Diagram

Matches the exact compiled `StateGraph` in [app/graph/workflow_v2.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/graph/workflow_v2.py) with `PostgresSaver` checkpointing, Sarvam STT/TTS voice transport, and `RAGService`.

```mermaid
flowchart TD
    USER([Customer · Browser Mic / Text / DTMF]) -->|"Audio upload (multipart/form-data)"| STT["Sarvam STT\n(POST /api/v2/voice/turn)"]
    STT -->|"transcript"| START([START])
    USER -->|"Text / DTMF (POST /api/v2/workflow/turn)"| START

    START --> Router{"_entry_router"}

    Router -->|"dnc_requested == True"| END_NODE([END])
    Router -->|"New DNC phrase"| CALL["calling\n(CallingMemoryService · B1)"]
    Router -->|"Safety hazard detected"| SAFETY["safety_escalation\n(Urgent Override)"]
    Router -->|"Repeat / clarification request"| REPEAT["repeat_prompt\n(No retry consumed)"]
    Router -->|"Greeting (hello / आवाज़ आ रही)"| GREET["greeting_prompt\n(Natural reply)"]
    Router -->|"Mid-detail cancel / reschedule / FAQ"| CALL
    Router -->|"Detail stage or appliance/problem hint"| DETAIL["detail\n(DetailMemoryService · B2)"]
    Router -->|"Default / DTMF / no_answer"| CALL

    CALL -->|"DNC / DO_NOT_CALL"| END_NODE
    CALL -->|"CANCEL / CHANGED_MIND"| DECISION["decision\n(DecisionMemoryService · B3)"]
    CALL -->|"ESCALATED_HUMAN / retries exhausted"| HANDOFF["human_escalation\n(Terminal Escalation)"]
    CALL -->|"FAQ_QUESTION / ANSWER_FAQ"| RAG["rag\n(RAGService · Neon pgvector)"]
    CALL -->|"NO_ANSWER / INVALID_INPUT (retry < max)"| END_NODE
    CALL -->|"CONFIRMED (with text) / RESCHEDULE (with detail hint)"| DETAIL
    CALL -->|"CONFIRMED / RESCHEDULE (awaiting details)"| END_NODE

    RAG -->|"Missing context / low score / error"| HANDOFF
    RAG -->|"Grounded answer (stays in calling)"| END_NODE

    DETAIL -->|"urgency_flag / human_escalation_required"| HANDOFF
    DETAIL -->|"detail_handoff ready"| DECISION
    DETAIL -->|"Still collecting (symptom -> area -> landmark -> date -> slot)"| END_NODE

    DECISION -->|"URGENT_ESCALATION / HUMAN_REVIEW"| HANDOFF
    DECISION -->|"SCHEDULE / WAITLIST / REJECT"| END_NODE

    SAFETY --> END_NODE
    REPEAT --> END_NODE
    GREET --> END_NODE
    HANDOFF --> END_NODE

    END_NODE -->|"response_message"| TTS["Sarvam TTS (Optional)\n(Fallback to text if TTS fails)"]
    TTS --> OUT([Frontend /demo UI])
```

## Key Control Mechanisms
- **Checkpointer:** `PostgresSaver` backed by Neon PostgreSQL keeps multi-turn state isolated per `session_id` (`thread_id`).
- **Priority Ordering:** `DNC` always overrides everything; `safety_escalation` runs on **every** turn (even before Confirm) for burning smell, smoke, sparks, electric shock, gas leak, and fire.
- **Detail Escape:** Inside `detail`, saying cancel, reschedule, FAQ, or DNC escapes cleanly back to `calling` instead of looping until `max_detail_turns`.
- **Detail Collection Order:** `appliance_type` → `appliance_problem` (with appliance-aware clarification for vague phrases) → `address_area` (city/locality/free-form preserved across turns) → `address_landmark` → `preferred_date` → `preferred_time_slot`.
- **Double-Booking Protection:** Deterministic `DecisionService` + PostgreSQL `UNIQUE (technician_id, scheduled_date, time_slot)`.
- **Graceful TTS Fallback:** If Sarvam TTS fails, `POST /api/v2/voice/turn` still returns HTTP `200` with `transcript`, full `workflow_response`, `audio: null`, `tts_available: false`, and a safe warning.
