"""Independent offline retrieval evaluator: Baseline vs Improved Hybrid RAG (no live API calls)."""

from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import re
import time

from app.rag.hybrid import LocalBM25Index, hybrid_retrieve_local
from app.rag.knowledge_base import split_markdown_by_section

KB_PATH = Path("data/faq_and_pricing.md")
MAIN_PATH = Path("data/rag_eval_dataset.jsonl")
HOLDOUT_PATH = Path("data/rag_eval_holdout.jsonl")

_BASIC_WORD_RE = re.compile(r"[a-zA-Z0-9\u0900-\u097F]+")


def _naive_retrieve(chunks, query: str, top_k: int = 10) -> list[str]:
    q_words = set(w.lower() for w in _BASIC_WORD_RE.findall(query))
    scored = []
    for c in chunks:
        c_words = set(w.lower() for w in _BASIC_WORD_RE.findall(c.content))
        overlap = len(q_words & c_words)
        scored.append((overlap, c.chunk_index, c.section_title))
    scored.sort(key=lambda x: (x[0], -x[1]), reverse=True)
    return [s[2] for s in scored[:top_k]]


def _dcg(rels: list[int]) -> float:
    return sum(r / math.log2(i + 2) for i, r in enumerate(rels))


def _evaluate(cases: list[dict], chunks, index: LocalBM25Index, *, mode: str) -> dict:
    answerable = [c for c in cases if c["answerable"]]
    recalls_5: list[float] = []
    recalls_10: list[float] = []
    mrrs: list[float] = []
    ndcgs_5: list[float] = []
    precisions_5: list[float] = []
    latencies_ms: list[float] = []
    by_lang: dict[str, list[float]] = defaultdict(list)
    failures: list[dict] = []

    for c in answerable:
        expected = set(c["expected_sections"])
        t0 = time.perf_counter()
        if mode == "baseline":
            ranked = _naive_retrieve(chunks, c["query"], top_k=10)
        else:
            hits = hybrid_retrieve_local(
                index,
                c["query"],
                top_k=10,
                current_appliance=c.get("current_appliance"),
                current_issue=c.get("current_issue"),
            )
            ranked = [h.section_title for h in hits]
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        top5 = ranked[:5]
        top10 = ranked[:10]
        r5 = len(expected & set(top5)) / len(expected)
        r10 = len(expected & set(top10)) / len(expected)
        recalls_5.append(r5)
        recalls_10.append(r10)
        by_lang[c["language"]].append(r5)

        rr = 0.0
        for idx, sec in enumerate(ranked, start=1):
            if sec in expected:
                rr = 1.0 / idx
                break
        mrrs.append(rr)

        rels = [1 if sec in expected else 0 for sec in top5]
        ideal = [1] * min(len(expected), 5)
        ndcg = _dcg(rels) / _dcg(ideal) if _dcg(ideal) > 0 else 0.0
        ndcgs_5.append(ndcg)
        precisions_5.append(sum(rels) / 5.0)

        if r5 < 1.0:
            failures.append({
                "id": c["id"],
                "lang": c["language"],
                "structure": c["structure"],
                "query": c["query"],
                "expected": sorted(expected),
                "got_top5": top5,
            })

    avg = lambda xs: round(sum(xs) / len(xs), 4) if xs else 0.0
    return {
        "mode": mode,
        "answerable_count": len(answerable),
        "unanswerable_count": len(cases) - len(answerable),
        "recall_at_5": avg(recalls_5),
        "recall_at_10": avg(recalls_10),
        "mrr": avg(mrrs),
        "ndcg_at_5": avg(ndcgs_5),
        "context_precision_at_5": avg(precisions_5),
        "avg_latency_ms": round(avg(latencies_ms), 3),
        "by_lang_recall_5": {k: avg(v) for k, v in sorted(by_lang.items())},
        "failure_count": len(failures),
        "sample_failures": failures[:10],
    }


def main() -> None:
    chunks = split_markdown_by_section(KB_PATH)
    index = LocalBM25Index(chunks)
    main_cases = [json.loads(l) for l in MAIN_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    holdout_cases = [json.loads(l) for l in HOLDOUT_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]

    lang_dist = Counter(c["language"] for c in main_cases + holdout_cases)
    print(f"CHUNKS={len(chunks)} MAIN={len(main_cases)} HOLDOUT={len(holdout_cases)} TOTAL={len(main_cases)+len(holdout_cases)}")
    print(f"LANG_DIST={dict(lang_dist)}")
    print("\n--- BASELINE (MAIN) ---")
    print(json.dumps(_evaluate(main_cases, chunks, index, mode="baseline"), ensure_ascii=False, indent=2))
    print("\n--- HYBRID IMPROVED (MAIN) ---")
    print(json.dumps(_evaluate(main_cases, chunks, index, mode="hybrid"), ensure_ascii=False, indent=2))
    print("\n--- BASELINE (HOLDOUT) ---")
    print(json.dumps(_evaluate(holdout_cases, chunks, index, mode="baseline"), ensure_ascii=False, indent=2))
    print("\n--- HYBRID IMPROVED (HOLDOUT) ---")
    print(json.dumps(_evaluate(holdout_cases, chunks, index, mode="hybrid"), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
