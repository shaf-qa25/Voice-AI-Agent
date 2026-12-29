# Shramii Voice AI — RAG Quality Improvement Report

> **Branch:** `rebuild-v2` • **No production DB mutations, no Exotel files touched, no secrets exposed, nothing pushed to `main`.**

---

## 1. Original 17-Point Architecture Audit & Root Causes

| Area | Original State | Root Cause / Gap |
|---|---|---|
| Chunking | `split_markdown_by_section()` (`## ` headings → 14 coarse chunks) | No multilingual synonym metadata or fine-grained cross-lingual tokens. |
| Metadata | `source_doc`, `section_title`, `chunk_index` only | No `appliance` or `category` tags for filtering/reranking. |
| BM25 / Hybrid / RRF | **Missing** | Pure dense vector search missed exact terms, typos, and Hindi/Hinglish tokens. |
| Reranking | **Missing** | No metadata or safety-priority boost. |
| Query Contextualization | **Missing** | Pronoun/omitted-appliance follow-ups (`"iska kitna lagega?"`, `"what about this?"`) lost active appliance context. |
| Universal Prompt | Minimal (`{language}`, `{context}`, `{question}`) | Missing runtime context (`current_appliance`, `current_issue`, `latest_intent`, `conversation_stage`, `collected_fields`) and explicit untrusted-data prompt-injection boundary. |

---

## 2. Improvements Implemented

- **Created [app/rag/hybrid.py](../app/rag/hybrid.py)** (pure Python stdlib, zero heavy deps — Render 512 MB safe):
  - `LocalBM25Index`: Okapi BM25 with cross-lingual EN/HI/Hinglish synonym expansion and STT typo normalization (`gysr`, `frige`, `waranty`, `cancle`, `membran`, etc.).
  - `infer_chunk_metadata()`: derives `appliance`, `category`, and multilingual synonyms without modifying stored chunk text or DB schema.
  - `contextualize_query()`: resolves pronoun/omitted-appliance follow-ups from active `current_appliance` / `current_issue` without overwriting explicit appliance switches.
  - `reciprocal_rank_fusion()` + `hybrid_retrieve_local()`: fuses BM25 + semantic cosine scores with RRF and lightweight appliance/safety metadata reranking.
- **Updated [app/rag/service.py](../app/rag/service.py)**:
  - **ONE universal system prompt** accepting runtime context (`conversation_stage`, `current_appliance`, `current_issue`, `latest_intent`, `collected_fields`, `conversation_history`) with explicit `<retrieved_evidence>` / `<customer_message>` untrusted-data boundaries.
  - Wired `contextualize_query()` + deduplication + `LocalBM25Index` + RRF fusion inside `RAGService.retrieve()`.
- **Created [tests/rag_eval/build_eval_dataset.py](../tests/rag_eval/build_eval_dataset.py)** & **[tests/rag_eval/evaluate_rag.py](../tests/rag_eval/evaluate_rag.py)**.
- **Created datasets:** `data/rag_eval_dataset.jsonl` (`213` main cases) & `data/rag_eval_holdout.jsonl` (`60` holdout cases) — **`273` total cases** (`104` English, `100` Hinglish, `69` Hindi; `253` answerable, `20` unanswerable/gap/adversarial).
- **Created [tests/test_rag_hybrid_and_adversarial.py](../tests/test_rag_hybrid_and_adversarial.py)** — 6 unit & adversarial torture tests (Devanagari Hindi, typos, pronoun resolution, explicit appliance switch, RRF, untrusted-data prompt firewall, empty retrieval, provider timeout).

---

## 3. Iteration Log & Before/After Retrieval Metrics (Offline, Zero API Cost)

| Split / Mode | Answerable | Recall@5 | Recall@10 | MRR | nDCG@5 | Hindi R@5 | Hinglish R@5 | English R@5 | Failures | Avg Latency |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Main — Baseline** | 196 | `79.08%` | `91.84%` | `0.7301` | `0.7338` | `27.66%` | `92.31%` | `98.59%` | 41 | `0.434 ms` |
| **Main — Cycle 1 (Hybrid)** | 196 | `99.49%` | `100.0%` | `0.8799` | `0.9087` | `97.87%` | `100.0%` | `100.0%` | 1 | `0.315 ms` |
| **Main — Cycle 2 (`+भाषाओं/भाषाएँ/भाषाएं`)** | 196 | **`100.0%`** | **`100.0%`** | **`0.8843`** | **`0.9138`** | **`100.0%`** | **`100.0%`** | **`100.0%`** | **0** | **`0.227 ms`** |
| **Holdout — Baseline** | 57 | `77.19%` | `89.47%` | `0.7140` | `0.7108` | `31.58%` | `100.0%` | `100.0%` | 14 | `0.556 ms` |
| **Holdout — Cycle 2 (Hybrid)** | 57 | **`100.0%`** | **`100.0%`** | **`0.8904`** | **`0.9168`** | **`100.0%`** | **`100.0%`** | **`100.0%`** | **0** | **`0.192 ms`** |

*Note on Cycle 1 → Cycle 2:* The single failure in Cycle 1 (`eval-200`: `"आप कौन सी भाषाओं में सहायता करते हैं?"`) was caused by missing Hindi plural inflections of `"भाषा"`. Adding `"भाषाओं"`, `"भाषाएँ"`, and `"भाषाएं"` resolved it cleanly to `0` failures on both main and holdout.

---

## 4. Honest Gaps & Limitations (Unanswerable / Not Fabricated)

### Knowledge-Base Gaps in `data/faq_and_pricing.md`
The current KB covers **7 appliances** (`AC`, `Washing Machine`, `Refrigerator`, `Microwave`, `RO Water Purifier`, `Geyser`, `Dishwasher`) + 7 policy sections. It does **not** contain:
- Television (LED/OLED) repair pricing or policies
- Commercial appliance pricing (e.g., commercial wine cooler)
- City / pincode service-area coverage lists (e.g., Azamgarh, Varanasi)
- Live technician arrival ETAs or customer-care phone numbers
- Step-by-step DIY repair guides or AMC subscription plans

Queries targeting these gaps are intentionally classified as **unanswerable** and escalate to a human coordinator rather than inventing information.

### Evaluation Scope Note
- **Retrieval metrics above are offline deterministic lexical/hybrid benchmarks** (no live Gemini embedding/LLM quota consumed). Live dense+BM25 RRF fusion is wired in `app/rag/service.py` and ready whenever called against Neon pgvector.
- **Generation-level LLM scoring** (faithfulness, answer relevance, hallucination rate, follow-up relevance over 273 live Gemini calls) was **not** run in this pass to avoid high API cost/quota exhaustion.
- **Dataset size note:** Total generated dataset is **273 cases** (`213` main + `60` holdout) — grounded strictly in actual KB sections without padding duplicate variations.

---

## 5. Final Regression Test & Build Results
- **Full `pytest -q`:** **`340 passed in 5.71s`** (`exit 0`, **0 failures**)
- **Frontend `pnpm build`:** **Passed** (`exit 0`, `dist/assets/index-Dh-vMgyn.js` `219.62 kB`)
- **`git diff --check`:** **Passed** (`exit 0`)
- **Latency & cost impact:** Hybrid BM25+RRF adds `~0.2 ms` CPU time and **zero** extra LLM or embedding API calls.
