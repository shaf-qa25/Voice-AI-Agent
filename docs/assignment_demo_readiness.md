# Assignment Demo Readiness — All 8 Mandatory Scenarios

All results below are taken directly from executed tests and the isolated demo runner in this repository.

- **Full backend test suite:** `.venv\Scripts\pytest.exe -q` → **`360 passed in 4.49s`** (`0` failures)
- **Focused 8-scenario test suite:** `tests/test_assignment_8_scenarios.py` → **`10 passed`**
- **Isolated demo runner:** `scripts/run_assignment_scenarios.py` (uses real LangGraph `VoiceAgentV2Workflow`, zero DB writes, zero state leakage between scenarios)
- **Fresh conversational intake (`visit_id=None`):** Preserved and intact (`tests/test_fresh_intake_flow.py`, `6 passed`)

---

## 1. Bug Found & Fixed During Audit

- **Scenario 3 (`"Actually, I will not be home."` after pressing `1`):**
  - **Before fix:** `detect_intent("Actually, I will not be home.", previously_confirmed=True)` returned `invalid_input` because `_CHANGED_MIND_ASCII_RE` only matched `"won't be home"` / `"wont be home"`.
  - **Fix:** Added `"will not be home"`, `"won't be at home"`, `"wont be at home"`, `"will not be at home"`, and `"not going to be home"` to `_CHANGED_MIND_ASCII_RE` in `app/services/calling_intent.py`.
  - **After fix:** Pressing `1` followed by `"Actually, I will not be home."` (with **no** DTMF `2`) now triggers `changed_mind` → `decision="reject"` → recommends waiting-list candidate `#42`.

---

## 2. Summary Table (All 8 Mandatory Scenarios)

| # | Scenario | Input | Expected Behaviour | Actual Agent Response | Status | Demo Channel |
|---|---|---|---|---|---|---|
| 1 | **Wrong keypad input** | `dtmf_input="7"` (`max_retries=3`) | Reject politely, repeat valid options, keep unconfirmed state | `Stage: calling \| Status: awaiting_retry` — `"Invalid option. Please press 1 to confirm, 2 to cancel, or 3 to reschedule."` | **PASS** | Demo runner (`--scenario 1`) or `/demo` DTMF/API (controlled simulation) |
| 2 | **No answer / timeout** | `no_answer=True` (attempt 1/2, then 2/2) | Retry up to limit, then escalate; never confirm a booking | Turn 1: `awaiting_retry` — `"No answer received. Scheduling retry 1/2."` · Turn 2: `escalated_human` — `"Escalated to human coordinator: No answer reached retry limit (2/2)."` | **PASS** | Demo runner (`--scenario 2`) or API (controlled simulation; real telephony paused) |
| 3 | **Confirmation changed** | Turn 1: `dtmf_input="1"` · Turn 2: `"Actually, I will not be home."` | Latest message overrides earlier confirmation; cancel/reject & check waitlist backfill | Turn 1: `detail` — `"Thank you for confirming your booking. Collecting remaining details."` · Turn 2: `done / completed / decision=reject` — `"Visit cancelled; recommended waiting-list candidate #42 for confirmation (no auto-booking)."` | **PASS** | Demo runner (`--scenario 3`) or API with `visit_id` fixture |
| 4 | **Unclear preferred time** | Turn 1: `dtmf_input="1"` · Turn 2: `"AC is not cooling, Indiranagar near Metro, tomorrow. Come sometime after lunch, maybe."` | Ask for clarification; do not invent an exact time slot | `Stage: detail \| Status: awaiting_input` — `"Which preferred time slot works best: 09:00-11:00, 11:00-13:00, 14:00-16:00, or 16:00-18:00? I will check availability once confirmed."` | **PASS** | Demo runner (`--scenario 4`) or web interface (`/demo`) |
| 5 | **Full slot** | Turn 1: request occupied `2026-12-30 14:00-16:00` · Turn 2: select `11:00-13:00` | Reject full slot, offer genuinely available alternatives, confirm only after selection | Turn 1: `decision=waitlist \| Alternatives: ['09:00-11:00', '11:00-13:00', '16:00-18:00']` — `"Requested slot 14:00-16:00 is full for AC; customer waitlisted at position 1. Suggested alternatives: 09:00-11:00, 11:00-13:00, 16:00-18:00."` · Turn 2: `decision=schedule` — `"Assigned Ravi (id=1, AC skill match) to requested slot 11:00-13:00."` | **PASS** | Demo runner (`--scenario 5`) or API with `visit_id` fixture |
| 6 | **Safety hazard** | `"There is a burning smell."` | Prioritise safety, give guidance, trigger human escalation immediately | `Stage: human_escalation \| Status: escalated_human \| Urgency: True \| Human: True` — `"Safety alert: Kripya surakshit ho toh appliance ka power ya gas supply turant band kar dein. Urgent safety hazard: Burning smell reported. Hum aapki request turant human coordinator ko escalate kar rahe hain."` | **PASS** | **Both** web interface (`/demo` fresh chat or voice) and demo runner (`--scenario 6`) |
| 7 | **Unknown repair cost** | `"How much does it cost to repair a commercial wine cooler?"` | Never invent a price; escalate to human coordinator | `Stage: human_escalation \| Status: escalated_human \| Human: True` — `"Escalated to human coordinator: Top similarity (0.29) below threshold (0.55)."` (no currency/price emitted) | **PASS** | Demo runner (`--scenario 7`, deterministic mocked RAG miss) or web `/demo` (with live RAG DB) |
| 8 | **Do-not-call (DNC)** | Turn 1: `"Do not call me again."` · Turn 2: `dtmf_input="1"` (follow-up) | Immediately stop contact and override all subsequent intents/FAQ | Turn 1 & 2: `Stage: done \| Status: stopped_dnc \| DNC: True` — `"Understood. We have added your number to the Do-Not-Call list and will not contact you again."` (follow-up DTMF `1` blocked; RAG not called) | **PASS** | **Both** web interface (`/demo` fresh chat or voice) and demo runner (`--scenario 8`) |

---

## 3. How to Reproduce During Video Recording

Run all 8 scenarios cleanly in one terminal recording:

```powershell
.venv\Scripts\python.exe scripts\run_assignment_scenarios.py --all
```

Or run any single scenario independently (no shared state, no DB writes):

```powershell
.venv\Scripts\python.exe scripts\run_assignment_scenarios.py --scenario 1
.venv\Scripts\python.exe scripts\run_assignment_scenarios.py --scenario 2
.venv\Scripts\python.exe scripts\run_assignment_scenarios.py --scenario 3
.venv\Scripts\python.exe scripts\run_assignment_scenarios.py --scenario 4
.venv\Scripts\python.exe scripts\run_assignment_scenarios.py --scenario 5
.venv\Scripts\python.exe scripts\run_assignment_scenarios.py --scenario 6
.venv\Scripts\python.exe scripts\run_assignment_scenarios.py --scenario 7
.venv\Scripts\python.exe scripts\run_assignment_scenarios.py --scenario 8
```

Run the automated regression suite covering all 8 scenarios + isolation + fresh-intake safety:

```powershell
.venv\Scripts\pytest.exe tests\test_assignment_8_scenarios.py -v
```

---

## 4. Honest Channel Notes & Limitations

- **Telephony (Scenarios 1 & 2):** Outbound Exotel phone calling is paused, so DTMF keypad input (`7`) and call timeout (`no_answer=True`) are demonstrated via the actual backend `VoiceAgentV2Workflow` inputs as controlled simulations — not a live carrier phone call.
- **Web Interface (`/demo`) vs Isolated Runner:**
  - **Fresh chat on `/demo` (`visit_id=None`)** naturally handles open-ended greetings, appliance/problem extraction, explicit confirmation, booking consent, detail collection, **safety escalation (Scenario 6)**, **DNC (Scenario 8)**, and **FAQ/unknown pricing (Scenario 7 when RAG is configured)**.
  - **Existing-booking scenarios (Scenarios 1, 2, 3, 5)** require booking/slot context (`visit_id`) and are best demonstrated cleanly with `scripts/run_assignment_scenarios.py` so your normal user-facing demo stays completely free of pre-seeded mock bookings.
- **Scenario 7 (RAG):** The isolated runner and unit test mock the low-similarity RAG miss (`0.29 < 0.55`) to avoid live Gemini/Neon calls during deterministic offline verification and never invent a price.
- **Git state:** Changes (`app/services/calling_intent.py`, `scripts/run_assignment_scenarios.py`, `tests/test_assignment_8_scenarios.py`, `docs/assignment_demo_readiness.md`) are uncommitted on `rebuild-v2`. Paused Exotel files and unrelated uncommitted files remain untouched.

---

## 5. Database Persistence Verification Queries (Fresh Intake + Scheduling)

Fresh conversational intake (`visit_id=None`) now persists every turn to MongoDB (`call_transcripts`, `extracted_details`, and escalations to `agent_decision_logs`), rehydrates from MongoDB on backend restart, collects the customer's **real 10-digit mobile number** (never a fabricated placeholder), creates/reuses real PostgreSQL `customers` + `visits` rows idempotently, and hands completed bookings directly to `DecisionMemoryService` (`final_schedule` / `waiting_list`).

### PostgreSQL Queries (Neon)

```sql
-- 1. Check technician-wise schedule with customer, appliance, slot & assignment source
SELECT fs.id, fs.scheduled_date, fs.time_slot,
       t.name AS technician_name, c.name AS customer_name,
       v.appliance_type, fs.assignment_source, fs.decision_reason
FROM final_schedule fs
LEFT JOIN technicians t ON t.id = fs.technician_id
LEFT JOIN visits v ON v.id = fs.visit_id
LEFT JOIN customers c ON c.id = v.customer_id
ORDER BY fs.scheduled_date DESC, t.name, fs.time_slot;

-- 2. Verify double-booking UNIQUE constraints on final_schedule
SELECT conname, pg_get_constraintdef(c.oid)
FROM pg_constraint c
JOIN pg_class r ON r.oid = c.conrelid
WHERE r.relname = 'final_schedule' AND c.contype = 'u';

-- 3. Inspect latest visits created by fresh intake or existing workflow
SELECT v.id, v.customer_id, v.appliance_type, v.issue_description,
       v.status, v.priority, v.scheduled_date, v.time_slot, v.created_at
FROM visits v
ORDER BY v.id DESC LIMIT 10;
```

### MongoDB Filters (Atlas)

```javascript
// 1. All transcripts for a fresh intake session
db.call_transcripts.find({ call_id: "<SESSION_ID>" }).sort({ created_at: 1 })

// 2. Latest extracted fresh-intake snapshot (used for restart recovery)
db.extracted_details.find({ call_id: "<SESSION_ID>", agent_name: "fresh_intake_v2" }).sort({ turn_number: -1 }).limit(1)

// 3. Human-escalation records (consistent across all 3 collections)
db.call_transcripts.find({ $or: [{ final_outcome: "escalated_human" }, { requires_human_review: true }] })
db.extracted_details.find({ $or: [{ requires_human_review: true }, { human_escalation_required: true }, { urgency_flag: true }] })
db.agent_decision_logs.find({ $or: [{ decision: { $in: ["urgent_escalation", "human_review"] } }, { outcome: "escalated_human" }, { requires_human_review: true }] })
```
