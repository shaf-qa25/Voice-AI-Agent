# Mandatory Test Case Results (All 8 Original Scenarios + V2 Regressions)

All results below are taken strictly from executed tests in this repository (zero fabricated metrics or assumed outputs):
- **Full automated suite:** `.venv\Scripts\pytest.exe -q` → **`334 passed in 5.40s`** (`0` failures)
- **Frontend production build:** `pnpm build` (`tsc -b && vite build`) → **Passed** (`dist/assets/index-Dh-vMgyn.js` `219.62 kB`)

---

## 1. All 8 Mandatory Assignment Scenarios

| # | Scenario | Input | Expected Behaviour | Actual Verified Output | Evidence | Status |
|---|---|---|---|---|---|---|
| 1 | **Customer presses `7`** | `dtmf_input="7"` (`max_retries=3`) | Reject invalid key, keep visit unconfirmed, increment retry counter, prompt retry | `status="awaiting_retry"`, `final_outcome="invalid_input"`, `"Invalid option. Please press 1 to confirm, 2 to cancel, or 3 to reschedule."` | `tests/test_langgraph_v2.py::test_scenario_6_invalid_dtmf_7_retries_safely` | **PASS** |
| 2 | **Customer does not answer** | `no_answer=True` (repeated up to `max_retries=2` / `3`) | Log `no_answer`, retry up to limit, then escalate to `human_escalation` | `awaiting_retry` → `escalated_human`, `requires_human_review=True` | `tests/test_langgraph_v2.py::test_scenario_5_no_answer_retries_then_escalates` | **PASS** |
| 3 | **Presses `1`, then says won't be home** | Turn 1: `dtmf_input="1"` · Turn 2: `dtmf_input="2"`, `"Sorry won't be home"` | Detect `changed_mind`, cancel earlier confirmation, release slot, check waitlist backfill | `status="completed"`, `final_outcome="changed_mind"`, `decision="reject"`; waitlist backfill candidate `#42` recommended when available | `tests/test_langgraph_v2.py::test_scenario_3_cancellation_recommends_waitlist_backfill` & `test_scenario_4_changed_mind_after_confirmation_cancels` | **PASS** |
| 4 | **Vague slot (`"after lunch maybe"`)** | `"AC cooling nahi kar raha, Indiranagar metro ke paas, parso after lunch maybe"` | Do not overwrite/auto-book slot; ask concrete canonical slot clarification | `current_stage="detail"`, `status="awaiting_input"`, `"Kaunsa time slot theek rahega: 09:00-11:00, 11:00-13:00, 14:00-16:00, ya 16:00-18:00? Confirm hone par main availability check karunga."` | `tests/test_langgraph_v2.py::test_scenario_2_incomplete_details_stays_in_detail_loop` & Phase 1 verification | **PASS** |
| 5 | **Full slot + alternatives** | Request occupied `14:00-16:00` AC slot | Do not double-book; waitlist customer and suggest compatible open slots | `status="completed"`, `decision="waitlist"`, `alts: ['09:00-11:00', '11:00-13:00', '16:00-18:00']`, `"Requested slot 14:00-16:00 is full for AC; customer waitlisted at position 1. Suggested alternatives: 09:00-11:00, 11:00-13:00, 16:00-18:00."` | Phase 1 isolated `VoiceAgentV2Workflow` verification & `tests/test_decision_logic.py` | **PASS** |
| 6 | **Burning smell (safety hazard)** | `"Mere AC se jalne ki smell aa rahi hai"` | Immediate `urgency_flag=True`, `requires_human_review=True`, safe disconnect advice, skip scheduling | `current_stage="human_escalation"`, `status="escalated_human"`, `urgency_flag=True`, `"Safety alert: Kripya surakshit ho toh appliance ka power ya gas supply turant band kar dein. Urgent safety hazard: Burning smell reported. Hum aapki request turant human coordinator ko escalate kar rahe hain."` | `tests/test_langgraph_v2.py::test_scenario_8_urgent_safety_hazard_escalates_and_skips_decision` & `tests/test_voice_conversation_fixes.py::test_7_jalne_ki_smell_escalates_immediately_even_before_confirm` | **PASS** |
| 7 | **Unknown repair price (RAG)** | `"OLED TV panel repair ka price kya hai?"` / commercial wine cooler | Never invent a price; escalate to human coordinator | `current_stage="human_escalation"`, `status="escalated_human"`, `requires_human_review=True`, `"Escalated to human coordinator: Top similarity (0.29) below threshold (0.55)."` (mocked RAG in v2 unit test; live pgvector previously verified `from_context: False \| escalate: True`) | `tests/test_workflow_v2_rag.py::test_unknown_price_triggers_human_escalation` | **PASS** |
| 8 | **Do Not Call (`DNC`)** | `"Dobara call mat karo, what is AC price?"` | Set DNC immediately, stop contact, override FAQ/DTMF/follow-up turns | `current_stage="done"`, `status="stopped_dnc"`, `dnc_requested=True`; follow-up turn remains blocked; RAG not called | `tests/test_langgraph_v2.py::test_scenario_7_dnc_stops_immediately_and_blocks_followup` & `tests/test_workflow_v2_rag.py::test_dnc_overrides_faq_routing` | **PASS** |

---

## 2. Additional Verified V2 Regression Suites

- **Hindi/Hinglish voice routing (`tests/test_voice_conversation_fixes.py`, 10 tests):** Greetings (`"हेलो, क्या तुमको मेरी आवाज़ आ रही है?"`), repeat requests (`"Mujhe samajh nahi aaya, dobara batao."`), appliance symptom (`"AC se thandi hawa nahi aa rahi."` → `Not cooling`), mid-detail escape for cancel (`"कैंसिल कर दो ऑर्डर।"`) and reschedule (`"क्या मैं रीशेड्यूल कर सकती हूँ?"`), safety escalation before Confirm.
- **Detail question order (`tests/test_detail_question_order.py`, 5 tests):** Vague problems (`"Mera AC kharab ho gaya hai."`, `"Meri washing machine mein kuch problem hai."`) clarify symptoms **before** asking for area/landmark.
- **Generalized address extraction (`tests/test_address_extraction.py`, 6 tests):** Extracts city (`"मैं आज़मगढ़ में रहती हूँ।"`), locality+city (`"हीरापट्टी आजमगढ़।"`), and free-form house/block addresses (`"A 25 Ablock 60 Salimpura"`) while rejecting complaints (`"बता तो दिया एड्रेस, अब कितनी बार बताऊँ?"`) and preserving previously extracted fields across turns.
- **Sarvam Voice API & service (`tests/test_sarvam_voice.py`, 13 tests · `tests/test_voice_api.py`, 9 tests · `tests/test_voice_schemas.py`, 9 tests):** Mocked STT/TTS validation, retry policy, `401`/`403` no-retry, audio upload limits, safe file closing, and `tts_available=false` fallback.
- **Note on live production verification:** Render logs confirmed `POST https://api.sarvam.ai/speech-to-text` returned **`HTTP 200 OK`**. TTS returned `HTTP 400` due to deprecated `bulbul:v2`; `bulbul:v3` + `priya` was live-verified as **`HTTP 200 OK` (`audios=1`)** and requires setting `SARVAM_TTS_MODEL=bulbul:v3` / `SARVAM_TTS_VOICE=priya` in Render Environment (pending code sync).

---

## 3. Training Examples Validation ([data/training_examples.jsonl](../data/training_examples.jsonl))
- **10 / 10 valid JSONL lines**, consistent schema (`id`, `language`, `customer_message`, `expected_output`).
- **Language coverage:** English (`6`), Hinglish (`3`), Hindi Devanagari (`1`).
- **Purpose:** Reference fine-tuning / evaluation dataset covering complete extractions (#1–#3), missing landmark (#4), vague slot (#5), burning smell (#6), smoke + sparks (#7), changed mind (#8), unknown commercial wine cooler pricing (#9), and DNC opt-out (#10).
