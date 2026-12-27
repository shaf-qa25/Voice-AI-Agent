# LangSmith Cloud Traces — Shramii Voice AI Agent

Both traces below were uploaded to and read back from **LangSmith AWS region** (`https://aws.api.smith.langchain.com`) under project **`shramii-voice-ai-agent`**.

No API keys or secrets are included.

---

## 1. Successful End-to-End Execution Trace

- **Scenario:** Customer presses `1` to confirm and provides complete AC problem, landmark (`City Mall`), and preferred slot (`14:00-16:00`) → `calling → detail → decision` (technician assigned & saved to Neon PostgreSQL + MongoDB Atlas).
- **Trace ID:** `01a2b6c9-29a9-75f8-9c87-4c72b7c71f7a`
- **Run Name:** `shramii-visit-34`
- **Status:** `success` (workflow outcome: `completed`, `scheduling_completed: True`)
- **Total Spans:** `13`
- **Captured Spans:** `ChatGoogleGenerativeAI`, `ChatPromptTemplate`, `PydanticOutputParser`, `RunnableSequence`, `__start__`, `_after_calling`, `_after_decision`, `_after_detail`, `_entry_router`, `calling`, `decision`, `detail`, `shramii-visit-34`
- **Live URL:** [Open Successful Trace in LangSmith](https://aws.smith.langchain.com/o/514439e8-3d45-4014-abb8-2d4d629c1b55/projects/p/00a56aaf-87db-4649-9ad3-49105b9d888f/r/01a2b6c9-29a9-75f8-9c87-4c72b7c71f7a?poll=true)

---

## 2. Failed-Call / Escalated Execution Trace (TC2 — No Answer × 3)

- **Scenario:** Customer fails to answer 3 consecutive outbound call attempts → retry limit (`max_retries=3`) exhausted → routed cleanly to terminal **`human_handoff`** node.
- **Reason:** `"Calling failed (no_answer) after 3 attempt(s)."`
- **Trace ID:** `01a2b6eb-43a7-7251-bf06-6f031dc9d35b`
- **Run Name:** `shramii-visit-39`
- **Graph Run Status:** `success` *(workflow executed cleanly without crashing and escalated as designed; business outcome: `escalated_human`)*
- **Total Spans:** `6`
- **Captured Spans:** `__start__`, `_after_calling`, `_entry_router`, `calling`, `human_handoff`, `shramii-visit-39`
- **Live URL:** [Open Escalated Trace in LangSmith](https://aws.smith.langchain.com/o/514439e8-3d45-4014-abb8-2d4d629c1b55/projects/p/00a56aaf-87db-4649-9ad3-49105b9d888f/r/01a2b6eb-43a7-7251-bf06-6f031dc9d35b?poll=true)

---

## Notes
- In addition to the two traces above, all live runs through `POST /api/workflow/turn` stream to the same `shramii-voice-ai-agent` LangSmith project when `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` are configured.
- Both temporary test records used to generate these traces were cleaned up from Neon PostgreSQL (`checkpoints` + `visits` + `customers` + `final_schedule`) and MongoDB Atlas; original seed counts remained unchanged (`14` customers, `3` technicians, `10` visits, `4` waiting-list entries).
