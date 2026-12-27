# One-Page Production Integration Design — Shramii Voice AI Agent

## 1. Current Prototype vs Production Telephony
This prototype uses **FastAPI + React + Browser Web Speech API** to simulate inbound/outbound voice calls end-to-end with zero paid telephony costs. To move to live phone calls in India, only the **edge transport layer** changes — the LangGraph agents, RAG service, PostgreSQL schema, and MongoDB audit logs stay intact.

```text
Customer Phone  <-->  Telephony Provider (Exotel / Twilio / Plivo)
                          │  (Webhook: DTMF / Speech STT / Call Status)
                          ▼
                  FastAPI Webhook Layer  (Auth + Signature Verification)
                          │
                          ▼
                LangGraph VoiceAgentWorkflow  (PostgresSaver on Neon)
                   ├── CallingAgent (IVR / DNC / Retries)
                   ├── DetailAgent  (Gemini EN/HI/Hinglish + Safety Guard)
                   ├── RAGService   (Neon pgvector halfvec(3072) + HNSW)
                   └── DecisionAgent (Skill/Slot + Waiting List + UNIQUE)
                          │
             ┌────────────┴────────────┐
             ▼                         ▼
     Neon PostgreSQL             MongoDB Atlas
  (Operational + Vectors)   (Transcripts + Logs)
```

## 2. Telephony & Speech Integration Plan
- **Outbound dialing:** Triggered by a scheduled job (Celery/Redis or cron worker) the evening before service day for all `status = 'scheduled'` visits.
- **IVR & DTMF:** Provider sends `Digits` (`1`/`2`/`3`/`7`) or `CallStatus` (`no-answer`/`busy`) to `POST /api/workflow/turn` using `CallSid` as the LangGraph `thread_id`.
- **Speech-to-Text (STT):** Indian-accent multilingual STT (e.g., Deepgram Nova / Sarvam AI / Google Chirp) supporting English, Hindi, and Hinglish code-mixing.
- **Text-to-Speech (TTS):** Low-latency streaming TTS matching `customer.preferred_language` (`hi-IN` / `en-IN`).

## 3. Reliability, Security & Free-Tier Caveats
- **Authentication:** Intentionally omitted in the prototype. Production requires JWT/API-key auth on admin routes and HMAC webhook signature validation from the telephony provider.
- **Idempotency:** Repeated webhook deliveries with the same `thread_id` are protected by `PostgresSaver` checkpoints, the `scheduling_completed` state flag, and PostgreSQL `UNIQUE (technician_id, scheduled_date, time_slot)` (`uq_technician_date_slot`).
- **Hosting note:** Render's 512 MB free instance is suitable only for lightweight prototype demos (no local PyTorch/ChromaDB). Production hosting should use dedicated always-on containers, pooled Postgres connections, and paid Gemini/Atlas/Neon tiers with SLAs and strict data-privacy agreements.
- **Observability:** LangSmith (`https://aws.api.smith.langchain.com`) traces every graph node, LLM call, and retry latency; alert on elevated `human_handoff` rates, Gemini `429`/`503` errors, and unscheduled urgent cases.
