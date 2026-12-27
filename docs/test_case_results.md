# Mandatory Test Case Results (All 8 Scenarios)

All results below are taken directly from actual executed tests against the project's live LangGraph workflow (`app/graph/verify_graph.py`), live API verification (`app/api/verify_api.py`), live RAG verification (`app/rag/verify.py`), and live browser verification (`http://127.0.0.1:5173` → `http://127.0.0.1:8000`).

No fabricated metrics or assumed results are included.

---

| # | Mandatory Scenario | Layer Verified | Expected Behaviour | Actual Verified Output | Status |
| --- | --- | --- | --- | --- | --- |
| 1 | Customer presses `7` | Calling Agent, LangGraph, Live Browser | Reject invalid key, keep visit `scheduled`, prompt retry, increment retry counter | `TC1 (press 7): calling \| status: awaiting_input \| retries: 1` · Browser reply: `"Invalid option '7'. Please press 1 to confirm, 2 to cancel, or 3 to reschedule."` | **PASS** |
| 2 | Customer does not answer | Calling Agent, LangGraph | Log `no_answer`, retry up to `max_retries=3`, then escalate to `human_handoff` | `TC2 (no answer x3): human_handoff \| status: escalated_human \| reason: Calling failed (no_answer) after 3 attempt(s).` | **PASS** |
| 3 | Customer presses `1`, then says they will not be home | Calling Agent, LangGraph, Decision Agent | Detect changed mind, cancel earlier confirmation, release slot, backfill from waiting list | `TC3 (1 -> not home): awaiting_input -> waiting_list_assigned \| repl: 30` (PostgreSQL `final_schedule` row created with `assignment_source='waiting_list'`) | **PASS** |
| 4 | Customer says `"Come sometime after lunch, maybe."` | Detail Agent (anti-hallucination guard), LangGraph | Mark `is_ambiguous=True`, leave `preferred_time_slot=null`, do not overwrite existing slot, ask concrete slot clarification | `TC4 (vague): detail \| status: awaiting_input \| awaiting: True` · Anti-hallucination test output: `{"appliance_type": null, "appliance_problem": "AC not cooling properly", "address_landmark": null, "preferred_time_slot": null, "is_complete": false, "is_ambiguous": true, "clarification_question": "Kya 14:00-16:00 (2–4 PM) ya 16:00-18:00 (4–6 PM) slot theek rahega?"}` | **PASS** |
| 5 | Customer requests an already-full slot | Decision Agent, LangGraph | Do not double-book; suggest available compatible alternative slots and escalate | `TC5 (full slot): human_handoff \| outcome: full_slot_alternatives \| alts: ['11:00-13:00', '14:00-16:00', '16:00-18:00']` · Explicit DB double-booking attempt blocked by PostgreSQL `UNIQUE` constraint `uq_technician_date_slot` | **PASS** |
| 6 | Customer reports a burning smell | Detail Agent (LLM + deterministic safety net), LangGraph, Live Browser | Flag `urgency_flag=True`, `human_escalation_required=True`, advise safe disconnect, escalate immediately instead of scheduling | `TC6 (burning smell): human_handoff \| status: escalated_human \| urgency: True` · Browser displayed `"Human Escalation Triggered"` banner and `"urgency_flag": true` | **PASS** |
| 7 | Customer asks for an unknown repair price | RAG Service (`Neon pgvector`), FastAPI, LangGraph, Live Browser | Never invent a price; mark `answered_from_context=False`, `escalation_required=True`, escalate to human | Query: `"How much does commercial wine cooler compressor replacement cost?"` → `top_sim: 0.6241 \| from_context: False \| escalate: True` · Graph routed to `human_handoff` · Browser showed `"Escalated to Human (Not in Knowledge Base)"` | **PASS** |
| 8 | Customer says `"Do not call me again."` | Calling Agent, LangGraph | Set `customers.do_not_call=True`, `visits.status='do_not_call'`, stop further contact on subsequent turns | `TC8 (DNC): stopped_dnc \| follow-up blocked: True` | **PASS** |

---

## Additional Verified Scenarios

- **Hinglish Live Extraction (`gemini-3.5-flash-lite`):**
  - Input: `"Mera AC cooling nahi kar raha hai. Landmark City Park ke paas hai. Kal 2 se 4 baje aa sakte ho?"`
  - Output: `{"appliance_type": "AC", "appliance_problem": "AC is not cooling", "address_landmark": "City Park", "preferred_time_slot": "14:00-16:00", "is_complete": true, "is_ambiguous": false, "urgency_flag": false, "clarification_question": null, "human_escalation_required": false}`
- **Known FAQ & Price Retrieval (Live `Neon pgvector` + `halfvec(3072)`):**
  - `"What is your warranty policy for repairs and spare parts?"` → `top_sim: 0.7552`, `from_context: True`, `escalate: False` (30-day labor / 90-day spare parts).
  - `"How much does AC gas refill cost?"` → `top_sim: 0.7238`, `from_context: True`, `escalate: False` (`₹2,499`).
  - `"What is the weather in Tokyo tomorrow?"` → `top_sim: 0.5359` (below `0.55` threshold), blocked without calling LLM.
- **Persistent Checkpointing (`PostgresSaver`):**
  - Checkpoint tables verified in Neon: `checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations`.
  - Restart-and-resume test recovered `retry_count=1` → `2` on the same `thread_id`, kept a second `thread_id` isolated, and prevented duplicate `final_schedule` inserts (`1` row only).
- **Seed Data Integrity (Post-Cleanup):**
  - `{'customers': 14, 'technicians': 3, 'visits': 10, 'waiting_list': 4, 'final_schedule': 0}`.
