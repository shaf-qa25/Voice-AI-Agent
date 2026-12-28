# LangSmith Cloud Traces — Shramii Voice AI Agent

All trace IDs and URLs below are genuine runs recorded in **LangSmith AWS region** (`https://aws.api.smith.langchain.com`) under project **`shramii-voice-ai-agent`**. No API keys or secrets are included.

---

## 1. Genuine Successful End-to-End Trace (Booking Confirmed & Scheduled)

- **Scenario:** Customer confirms (`1`) and provides complete AC problem, landmark (`City Mall`), and preferred slot (`14:00-16:00`) → `calling → detail → decision` (technician assigned & saved to Neon PostgreSQL + MongoDB Atlas).
- **Trace ID:** `01a2b6c9-29a9-75f8-9c87-4c72b7c71f7a`
- **Run Name:** `shramii-visit-34`
- **Status:** `success` (workflow outcome: `completed`, `scheduling_completed: True`)
- **Total Spans:** `13` (`ChatGoogleGenerativeAI`, `ChatPromptTemplate`, `PydanticOutputParser`, `RunnableSequence`, `__start__`, `_after_calling`, `_after_decision`, `_after_detail`, `_entry_router`, `calling`, `decision`, `detail`, `shramii-visit-34`)
- **Live URL:** [Open Successful Trace in LangSmith](https://aws.smith.langchain.com/o/514439e8-3d45-4014-abb8-2d4d629c1b55/projects/p/00a56aaf-87db-4649-9ad3-49105b9d888f/r/01a2b6c9-29a9-75f8-9c87-4c72b7c71f7a?poll=true)

---

## 2. Genuine Failed-Call / Escalated Trace (TC2 — No Answer × 3)

- **Scenario:** Customer fails to answer 3 consecutive outbound call attempts → retry limit (`max_retries=3`) exhausted → routed cleanly to terminal **`human_handoff`** node.
- **Reason:** `"Calling failed (no_answer) after 3 attempt(s)."`
- **Trace ID:** `01a2b6eb-43a7-7251-bf06-6f031dc9d35b`
- **Run Name:** `shramii-visit-39`
- **Graph Run Status:** `success` *(workflow handled the failed call without crashing and escalated as designed; business outcome: `escalated_human`)*
- **Total Spans:** `6` (`__start__`, `_after_calling`, `_entry_router`, `calling`, `human_handoff`, `shramii-visit-39`)
- **Live URL:** [Open Escalated Trace in LangSmith](https://aws.smith.langchain.com/o/514439e8-3d45-4014-abb8-2d4d629c1b55/projects/p/00a56aaf-87db-4649-9ad3-49105b9d888f/r/01a2b6eb-43a7-7251-bf06-6f031dc9d35b?poll=true)

---

## 3. Recent Verified V2 LangGraph Runs (Dec 28, 2026)

Read back directly from `shramii-voice-ai-agent` (`error=False` on all 15 latest root runs; no uncaught runtime trace failures were present):
- [`01a2be72-ac44-77e3-b236-c0f98f875764`](https://aws.smith.langchain.com/o/514439e8-3d45-4014-abb8-2d4d629c1b55/projects/p/00a56aaf-87db-4649-9ad3-49105b9d888f/r/01a2be72-ac44-77e3-b236-c0f98f875764?trace_id=01a2be72-ac44-77e3-b236-c0f98f875764&start_time=2026-12-28T20:58:35.972144) (`LangGraph`, `2026-12-28 20:58:35 UTC`, `status=success`)
- [`01a2be72-68cd-700d-badf-037f24c80982`](https://aws.smith.langchain.com/o/514439e8-3d45-4014-abb8-2d4d629c1b55/projects/p/00a56aaf-87db-4649-9ad3-49105b9d888f/r/01a2be72-68cd-700d-badf-037f24c80982?trace_id=01a2be72-68cd-700d-badf-037f24c80982&start_time=2026-12-28T20:58:18.701829) (`LangGraph`, `2026-12-28 20:58:18 UTC`, `status=success`)
- [`01a2be72-2365-7404-9dcf-364b27401cd9`](https://aws.smith.langchain.com/o/514439e8-3d45-4014-abb8-2d4d629c1b55/projects/p/00a56aaf-87db-4649-9ad3-49105b9d888f/r/01a2be72-2365-7404-9dcf-364b27401cd9?trace_id=01a2be72-2365-7404-9dcf-364b27401cd9&start_time=2026-12-28T20:58:00.933132) (`LangGraph`, `2026-12-28 20:58:00 UTC`, `status=success`)

*(Note: All traces above are genuine LangSmith links returned by the LangSmith API. Temporary verification records for traces #1 and #2 were cleaned up from Neon PostgreSQL and MongoDB Atlas after capture.)*
