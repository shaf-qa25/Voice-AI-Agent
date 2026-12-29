# RAG Cycle 4 — Live Retrieval + Multi-turn Conversation Stress Test Report

> **Branch:** `rebuild-v2` • **Zero production DB writes (read-only Neon queries only), zero Exotel edits, nothing committed or pushed to `main`.**

---

## 1. Test Methodology (Live vs. Offline Distinction)

1. **Offline Retrieval Benchmark (`UNSEEN_105` = `108` cases):**
   - 108 genuinely unseen paraphrases across all 7 appliances + 7 policy sections (English, Hindi Devanagari, Hinglish, idioms, STT noise, indirect phrasing).
   - Evaluated via pure-Python `LocalBM25Index` + cross-lingual synonym expansion + typo normalization + RRF + metadata reranking.
2. **Live Read-Only Neon `pgvector` + BM25 + RRF Benchmark (`25` hardest unseen paraphrases):**
   - Read-only `SELECT` against Neon PostgreSQL `knowledge_chunks` (`14` rows verified, `chunk_id=1..14`).
   - Calls real `RAGService.retrieve()` using live `gemini-embedding-001` embeddings + Neon `HALFVEC(3072)` HNSW cosine search + BM25 RRF fusion.
3. **20 Multi-Turn Conversation Stress Tests (`57` total turns):**
   - Isolated `VoiceAgentV2Workflow` with mocked Postgres/Mongo memory and grounded RAG stub (zero real bookings mutated).

---

## 2. Retrieval Metrics — Live Neon vs. Offline

| Benchmark | Mode | Queries | Recall@5 | Recall@10 | MRR | nDCG@5 | Avg Latency | P95 Latency | Failures |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **108 Unseen Paraphrases** | **Offline** (BM25+RRF) | 108 | `98.15%` | `99.07%` | `0.8410` | `0.8754` | `0.19 ms` | `0.34 ms` | 2 |
| **25 Hardest Paraphrases** | **Live Neon** (`pgvector`+BM25+RRF) | 25 | **`100.0%`** | **`100.0%`** | **`0.8240`** | **`0.8674`** | `1,611.24 ms` | `1,563.03 ms` | **0** |

**Key proof of hybrid value:** The offline miss `"How late in the day does the last repair appointment run?"` **succeeded live** on Neon `pgvector` + BM25 RRF (`0` failures on live Neon, `0` errors).

**2 Offline-only misses:**
1. `"Indoor unit dripping moisture onto wall, rough repair fee?"` → `AC Repair Price List` (ranked `RO Water Purifier` first due to `"water"`-like lexical drift).
2. `"How late in the day does the last repair appointment run?"` → `Service Hours and Time Slots` (passed live via dense embedding).

---

## 3. Multi-Turn Stress Test Results (`20` Conversations, `57` Turns)
- **Before Cycle 4 fixes:** `16 / 20` conversations passed (`repeated_question_rate = 8.77%`, `avg_turn_latency = 11.38 ms`, `p95 = 15.51 ms`).
- **4 flagged conversations inspected:**
  - **`C01` (Fridge vague → pricing → booking) — CONFIRMED BUG:** After answering `"Kitna paisa lagega?"` mid-detail, `_rag_node` hardcoded `current_stage="calling"`, trapping subsequent address replies (`"A 25 Ablock 60 Salimpura"`, `"City Hospital ke paas"`) in `calling` (`"Invalid option..."`) until `3/3` retry escalation.
  - **`C02` (AC issue → warranty → booking) — SAME CONFIRMED BUG:** Same `_rag_node` hardcoded stage reset after `"Warranty kitne din ki hoti hai?"`.
  - **`C19` (Unsupported AMC question) — CONFIRMED BUG:** `"Do you offer annual AMC subscription plans?"` missed `_FAQ_ASCII_RE`, replying `"Invalid option..."` instead of routing to `rag` → safe human escalation.
  - **`C04` (Azamgarh → Heerapatti → Salimpura → complaint):** Hit `max_detail_turns=5/5` accurately as designed with `missing_fields: address_landmark, preferred_time_slot` while **preserving** the captured address.

### Sample Actual Transcripts (from `data/rag_cycle4_results.json`)
- **`C01` (Before fix):**
  - T1 `"Fridge kharab ho gaya hai"` → `detail` (asks fridge symptom clarification)
  - T2 `"Cooling nahi kar raha"` → `detail` (asks address/landmark)
  - T3 `"Kitna paisa lagega?"` → `calling` (returns `₹299` inspection charge)
  - T4 `"A 25 Ablock 60 Salimpura"` → **BUG:** `calling` (`"Invalid option. Please press 1..."`)
- **`C02` (Before fix):**
  - T1 `"AC se thandi hawa nahi aa rahi"` → `detail`
  - T2 `"Warranty kitne din ki hoti hai?"` → `calling` (returns `30-day labor / 90-day spare parts`)
  - T3 `"Indiranagar metro ke paas"` → **BUG:** `calling` (`"Invalid option. Please press 1..."`)
- **`C07` (Safety):**
  - T1 `"Hello"` → `calling` (natural greeting)
  - T2 `"Mere AC se jalne ki smell aa rahi hai"` → `human_escalation` (`urgency_flag=True`)
- **`C10` (DNC override):**
  - T1 `"Dobara call mat karo, what is AC price?"` → `done` (`stopped_dnc`, RAG skipped)
- **`C19` (Before fix):**
  - T1 `"Do you offer annual AMC subscription plans?"` → **BUG:** `calling` (`"Invalid option..."`)

---

## 4. Confirmed Fixes Applied in Cycle 4
1. **[app/graph/workflow_v2.py](../app/graph/workflow_v2.py)** — `_rag_node` now restores `current_stage = "detail"` whenever `detail_state` is active and `detail_handoff` is not yet complete, so mid-detail FAQ interruptions resume detail collection seamlessly.
2. **[app/services/calling_intent.py](../app/services/calling_intent.py)** — added `amc`, `subscription`, `plan`/`plans`, `pincode`/`pin code`, `service area`, `toll free`, `customer care` to `_FAQ_ASCII_RE` so unsupported policy/service queries escalate cleanly via `rag` instead of failing as invalid input.
3. **[tests/test_cycle4_multiturn_fixes.py](../tests/test_cycle4_multiturn_fixes.py)** — added regression tests for both confirmed bugs.

---

## 5. Verdict — Controlled Demo Readiness
- **Ready for a controlled demo?** **Yes** — live Neon `pgvector` + BM25 RRF achieved **`100%` Recall@5 (`0.8674` nDCG@5)** on the 25 hardest unseen paraphrases, zero fabricated prices across Cycle 3 (`0/48`), and both multi-turn bugs found in Cycle 4 are now fixed and regression-tested.
- **Not claimed as 100% production-ready** until:
  1. Gemini free-tier latency spikes (~35s on rare calls) and `~1.6s` embedding latency are budgeted for / upgraded.
  2. Business KB gaps (TV pricing, commercial appliances, service pincodes, AMC plans, drain pump replacement vs fix wording) are populated from official data.
  3. Render env has `SARVAM_TTS_MODEL=bulbul:v3` & `SARVAM_TTS_VOICE=priya` active.
