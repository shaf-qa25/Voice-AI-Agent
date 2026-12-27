# LangGraph Agent Flow Diagram

Matches the exact compiled `StateGraph` in [app/graph/workflow.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/graph/workflow.py) with `PostgresSaver` checkpointing.

```mermaid
flowchart TD
    START([START]) --> Router{entry_router}

    Router -->|"do_not_call == True"| END_NODE([END])
    Router -->|"FAQ / price question"| RAG["rag\n(RAGService · Neon pgvector)"]
    Router -->|"DTMF / no_answer / changed mind / DNC"| CALL["calling\n(CallingAgent · Agent 1)"]
    Router -->|"Free-text details"| DETAIL["detail\n(DetailAgent · Agent 2)"]

    CALL -->|"retry_call (retry_count < max_retries)"| END_NODE
    CALL -->|"do_not_call / stop_contact"| END_NODE
    CALL -->|"escalate_human / retries exhausted"| HANDOFF["human_handoff\n(Terminal Escalation Node)"]
    CALL -->|"reallocate_slot (cancel / changed mind)"| DECISION["decision\n(DecisionAgent · Agent 3)"]
    CALL -->|"collect_details (raw_message present)"| DETAIL
    CALL -->|"collect_details (awaiting input)"| END_NODE

    DETAIL -->|"urgency_flag or escalation_required"| HANDOFF
    DETAIL -->|"incomplete or ambiguous"| END_NODE
    DETAIL -->|"complete & not scheduling_completed"| DECISION
    DETAIL -->|"already scheduled (resume guard)"| END_NODE

    RAG -->|"needs_human_escalation == True"| HANDOFF
    RAG -->|"grounded answer"| END_NODE

    DECISION -->|"urgent / full slot / skill mismatch"| HANDOFF
    DECISION -->|"assigned / waiting_list_assigned / cancelled"| END_NODE

    HANDOFF --> END_NODE
```

## Key Control Mechanisms
- **Checkpointer:** `PostgresSaver` backed by Neon PostgreSQL (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations`).
- **Loop Prevention:** `retry_count` vs `max_retries = 3` guarantees bounded retries before `human_handoff`.
- **Duplicate-Scheduling Prevention:** `scheduling_completed` guard in state + database-level `UNIQUE (technician_id, scheduled_date, time_slot)` constraint on `final_schedule`.
- **Safety Priority:** Burning smell, smoke, sparks, electric shock, and gas leak trigger deterministic safety overrides in both `DetailAgent` and `DecisionAgent`.
