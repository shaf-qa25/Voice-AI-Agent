"""Pure-Python multilingual RAG retrieval & context utilities (BM25, RRF, query contextualizer, metadata)."""

from dataclasses import dataclass, field
import math
import re
from typing import Any

from app.rag.knowledge_base import DocumentChunk

# Multilingual aliases mapping English/Hinglish/Hindi terms -> canonical section keywords
_APPLIANCE_ALIASES: dict[str, tuple[str, ...]] = {
    "ac": ("ac", "air conditioner", "split ac", "window ac", "एसी", "cooling", "thanda", "ठंडा", "कूलिंग", "pcb", "capacitor", "gas refill"),
    "washing_machine": ("washing machine", "washer", "spin", "drain", "वॉशिंग मशीन", "वाशिंग मशीन", "कपड़े", "drum", "carbon brush", "inlet valve"),
    "refrigerator": ("refrigerator", "fridge", "freezer", "फ्रिज", "रेफ्रिजरेटर", "defrost", "gasket", "door seal"),
    "microwave": ("microwave", "oven", "माइक्रोवेव", "ओवन", "magnetron", "turntable", "heating", "touchpad"),
    "ro": ("ro", "water purifier", "purifier", "filter", "membrane", "आरओ", "आरो", "प्यूरीफायर", "booster pump", "tds"),
    "geyser": ("geyser", "water heater", "गीज़र", "गीजर", "heating element", "descaling", "pressure release", "safety valve"),
    "dishwasher": ("dishwasher", "dish washer", "डिशवॉशर", "spray arm", "drain pump"),
}

_POLICY_ALIASES: dict[str, tuple[str, ...]] = {
    "hours": ("hours", "slot", "slots", "timing", "time", "morning", "afternoon", "evening", "sunday", "7 days", "समय", "स्लॉट", "बजे", "कब", "खुला"),
    "inspection": ("inspection", "visiting", "visit charge", "diagnosis", "299", "waived", "adjusted", "निरीक्षण", "विजिट", "चेकअप", "जांच"),
    "warranty": ("warranty", "guarantee", "30-day", "90-day", "30 day", "90 day", "spare parts", "labor", "वारंटी", "गारंटी"),
    "cancel": ("cancel", "reschedule", "postpone", "2 hours", "free of charge", "waiting list", "press 2", "press 3", "रद्द", "कैंसल", "कैंसिल", "रीशेड्यूल"),
    "payment": ("payment", "pay", "upi", "phonepe", "google pay", "paytm", "card", "cash", "invoice", "bill", "भुगतान", "पेमेंट", "बिल"),
    "safety": ("burning", "smoke", "spark", "sparks", "shock", "gas leak", "fire", "emergency", "safety", "jalne", "dhuan", "chingari", "current", "आग", "धुआं", "जलने", "चिंगारी", "करंट", "गैस लीक"),
    "languages": ("language", "hindi", "hinglish", "english", "हिंदी", "अंग्रेजी", "हिंग्लिश", "भाषा"),
}

_TOKEN_RE = re.compile(r"[a-zA-Z0-9\u0900-\u097F]+")

# Cross-lingual normalization tokens added into BM25 index (never alter stored chunk text!)
_SECTION_SYNONYMS: dict[str, tuple[str, ...]] = {
    "Service Hours and Time Slots": ("timing", "hours", "slot", "baje", "samay", "kab", "समय", "स्लॉट", "बजे", "morning", "evening", "afternoon"),
    "Inspection and Visiting Charge Policy": ("inspection", "visiting", "visit", "charge", "299", "kitna", "paisa", "fee", "kharcha", "विजिट", "निरीक्षण", "कितना", "पैसे", "चार्ज"),
    "Warranty Policy": ("warranty", "guarantee", "30", "90", "days", "spare", "labor", "वारंटी", "गारंटी", "कितने दिन"),
    "Cancellation and Rescheduling Policy": ("cancel", "reschedule", "radd", "badal", "press", "waitlist", "रद्द", "कैंसल", "कैंसिल", "रीशेड्यूल", "चार्ज", "free"),
    "Payment Modes": ("payment", "upi", "paytm", "phonepe", "gpay", "cash", "card", "invoice", "भुगतान", "पेमेंट", "नकद", "बिल"),
    "Safety and Emergency Policy": ("burning", "smoke", "spark", "shock", "jolt", "jhatka", "gas", "leak", "fire", "jalne", "dhuan", "dhua", "chingari", "आग", "जलने", "धुआं", "धुआ", "चिंगारी", "करंट", "झटका", "गैस लीक", "safety", "emergency"),
    "Supported Languages": ("language", "hindi", "hinglish", "english", "bhasha", "हिंदी", "अंग्रेजी", "भाषा"),
    "AC Repair Price List": ("ac", "air", "conditioner", "split", "window", "cooling", "thanda", "gas", "pcb", "capacitor", "leak", "service", "price", "cost", "kitna", "एसी", "कूलिंग", "ठंडा", "कीमत", "दाम", "खर्चा"),
    "Washing Machine Repair Price List": ("washing", "machine", "washer", "spin", "drain", "pump", "belt", "door", "lock", "carbon", "motor", "inlet", "price", "cost", "kitna", "वॉशिंग", "वाशिंग", "मशीन", "कीमत", "दाम"),
    "Refrigerator Repair Price List": ("refrigerator", "fridge", "freezer", "cooling", "thermostat", "defrost", "gasket", "seal", "gas", "price", "cost", "kitna", "फ्रिज", "रेफ्रिजरेटर", "ठंडा", "कीमत", "दाम"),
    "Microwave Repair Price List": ("microwave", "oven", "heating", "garam", "magnetron", "turntable", "touchpad", "door", "switch", "price", "cost", "kitna", "माइक्रोवेव", "ओवन", "गर्म", "कीमत", "दाम"),
    "RO Water Purifier Price List": ("ro", "water", "purifier", "filter", "sediment", "carbon", "membrane", "booster", "pump", "leak", "slow", "price", "cost", "kitna", "आरओ", "आरो", "प्यूरीफायर", "फिल्टर", "पानी", "कीमत"),
    "Geyser Repair Price List": ("geyser", "heater", "descaling", "element", "thermostat", "safety", "valve", "garam", "price", "cost", "kitna", "गीज़र", "गीजर", "हीटर", "गर्म", "कीमत", "दाम"),
    "Dishwasher Repair Price List": ("dishwasher", "dish", "drain", "filter", "pump", "spray", "arm", "seal", "price", "cost", "kitna", "डिशवॉशर", "बर्तन", "कीमत", "दाम"),
}

# Common STT / user spelling typos normalized before BM25 lookup
_TYPO_MAP: dict[str, str] = {
    "gysr": "geyser",
    "geyzr": "geyser",
    "gizer": "geyser",
    "frige": "fridge",
    "frij": "fridge",
    "refrigirator": "refrigerator",
    "refregerator": "refrigerator",
    "washng": "washing",
    "washingmachin": "washing machine",
    "microwav": "microwave",
    "microvave": "microwave",
    "dishwsher": "dishwasher",
    "waranty": "warranty",
    "warrantty": "warranty",
    "garanty": "warranty",
    "cancle": "cancel",
    "cansel": "cancel",
    "rescedule": "reschedule",
    "reshedule": "reschedule",
    "inspaction": "inspection",
    "paymnt": "payment",
    "membran": "membrane",
    "coolng": "cooling",
    "colling": "cooling",
    "prce": "price",
    "prise": "price",
    "charg": "charge",
}

_PRONOUN_RE = re.compile(
    r"\b(iska|iski|iske|uska|uski|uske|ye|yeh|wo|woh|this|that|it|same|its)\b|इसका|इसकी|इसके|उसका|उसकी|उसके",
    re.IGNORECASE,
)

_HINGLISH_TERM_MAP: dict[str, str] = {
    "कितना": "kitna price charge",
    "कितने": "kitne price charge",
    "पैसे": "price cost charge",
    "पैसा": "price cost charge",
    "खर्चा": "price cost charge",
    "कीमत": "price cost",
    "दाम": "price cost",
    "वारंटी": "warranty",
    "गारंटी": "warranty",
    "एसी": "ac",
    "फ्रिज": "refrigerator fridge",
    "वॉशिंग": "washing",
    "वाशिंग": "washing",
    "मशीन": "machine",
    "गीज़र": "geyser",
    "गीजर": "geyser",
    "माइक्रोवेव": "microwave",
    "डिशवॉशर": "dishwasher",
    "आरओ": "ro water purifier",
    "आरो": "ro water purifier",
    "प्यूरीफायर": "water purifier",
    "फिल्टर": "filter",
    "कैंसल": "cancel",
    "कैंसिल": "cancel",
    "रद्द": "cancel",
    "रीशेड्यूल": "reschedule",
    "स्लॉट": "slot time",
    "समय": "time hours slot",
    "भुगतान": "payment",
    "पेमेंट": "payment",
    "निरीक्षण": "inspection visiting charge 299",
    "विजिट": "visiting inspection charge 299",
    "जलने": "burning smell safety",
    "धुआं": "smoke safety",
    "चिंगारी": "spark safety",
    "करंट": "electric shock safety",
    "आग": "fire safety",
    "गैस": "gas",
    "लीक": "leak",
    "ठंडा": "cooling",
    "कूलिंग": "cooling",
    "गर्म": "heating",
    "हिंदी": "hindi language",
    "अंग्रेजी": "english language",
    "भाषा": "language",
    "भाषाओं": "language",
    "भाषाएँ": "language",
    "भाषाएं": "language",
    "kharcha": "price cost charge",
    "daam": "price cost",
    "paisa": "price cost charge",
    "paise": "price cost charge",
    "kitna": "price cost charge",
    "kitne": "price cost charge",
    "garam": "heating",
    "thanda": "cooling",
    "radd": "cancel",
    "jalne": "burning smell safety",
    "dhuan": "smoke safety",
    "dhua": "smoke safety",
    "jhatka": "electric shock safety",
    "jolt": "electric shock safety",
    "chingari": "spark safety",
    "baje": "time slot hours",
    "samay": "time hours slot",
    "bhasha": "language",
}

_STOP_WORDS = frozenset({
    "the", "is", "are", "a", "an", "of", "for", "to", "in", "on", "at", "and", "or",
    "my", "me", "i", "you", "your", "we", "do", "does", "can", "will", "what", "how",
    "hai", "hain", "ka", "ki", "ke", "ko", "se", "mein", "me", "par", "pe", "kya",
    "है", "हैं", "का", "की", "के", "को", "से", "में", "पर", "क्या", "मेरा", "मेरी", "मेरे",
})


def tokenize(text: str, *, expand: bool = True) -> list[str]:
    """Tokenize EN/HI/Hinglish text with typo correction and optional cross-lingual expansion."""
    raw_tokens = [t.lower() for t in _TOKEN_RE.findall(text or "")]
    out: list[str] = []
    for tok in raw_tokens:
        if tok in _STOP_WORDS:
            continue
        norm = _TYPO_MAP.get(tok, tok)
        out.extend(norm.split())
        if expand and norm in _HINGLISH_TERM_MAP:
            out.extend(_HINGLISH_TERM_MAP[norm].split())
    return out


def infer_chunk_metadata(chunk: DocumentChunk) -> dict[str, Any]:
    """Derive deterministic metadata (appliance, category, aliases) for any chunk."""
    title_low = chunk.section_title.lower()
    appliance: str | None = None
    if "ac " in title_low or title_low.startswith("ac "):
        appliance = "AC"
    elif "washing machine" in title_low:
        appliance = "Washing Machine"
    elif "refrigerator" in title_low:
        appliance = "Refrigerator"
    elif "microwave" in title_low:
        appliance = "Microwave"
    elif "ro " in title_low or "water purifier" in title_low:
        appliance = "RO Water Purifier"
    elif "geyser" in title_low:
        appliance = "Geyser"
    elif "dishwasher" in title_low:
        appliance = "Dishwasher"

    if appliance is not None:
        category = "pricing"
    elif "safety" in title_low or "emergency" in title_low:
        category = "safety"
    elif "warranty" in title_low:
        category = "warranty"
    elif "cancel" in title_low or "reschedul" in title_low:
        category = "cancellation"
    elif "inspection" in title_low or "visiting" in title_low:
        category = "service_charge"
    elif "payment" in title_low:
        category = "payment"
    elif "hour" in title_low or "slot" in title_low:
        category = "hours"
    elif "language" in title_low:
        category = "languages"
    else:
        category = "faq"

    synonyms = _SECTION_SYNONYMS.get(chunk.section_title, ())
    return {
        "appliance": appliance,
        "category": category,
        "synonyms": list(synonyms),
    }


def detect_query_appliance(query: str) -> str | None:
    """Detect explicit appliance mention across EN/HI/Hinglish (with typo tolerance)."""
    tokens = set(tokenize(query, expand=True))
    low = (query or "").lower()
    for key, label in (
        ("washing_machine", "Washing Machine"),
        ("ro", "RO Water Purifier"),
        ("dishwasher", "Dishwasher"),
        ("refrigerator", "Refrigerator"),
        ("microwave", "Microwave"),
        ("geyser", "Geyser"),
        ("ac", "AC"),
    ):
        for alias in _APPLIANCE_ALIASES[key]:
            if alias in low or alias in tokens:
                return label
    return None


def contextualize_query(
    query: str,
    *,
    current_appliance: str | None = None,
    current_issue: str | None = None,
) -> str:
    """Resolve pronoun/omitted-appliance follow-ups using active conversation state."""
    cleaned = (query or "").strip()
    if not cleaned:
        return cleaned

    explicit_appliance = detect_query_appliance(cleaned)
    if explicit_appliance is not None:
        return cleaned

    if current_appliance and (
        _PRONOUN_RE.search(cleaned)
        or len(cleaned.split()) <= 5
        or any(w in cleaned.lower() for w in ("price", "cost", "charge", "kitna", "paisa", "warranty", "repair", "gas", "filter", "कितना", "पैसे", "कीमत"))
    ):
        extras = [current_appliance]
        if current_issue:
            extras.append(current_issue)
        return f"{' '.join(extras)} — {cleaned}"

    return cleaned


@dataclass
class HybridScore:
    chunk_index: int
    section_title: str
    bm25_score: float
    semantic_score: float
    rrf_score: float
    rerank_score: float
    metadata: dict[str, Any] = field(default_factory=dict)


class LocalBM25Index:
    """Lightweight Okapi BM25 index with cross-lingual synonym expansion (zero heavy deps)."""

    def __init__(self, chunks: list[DocumentChunk], *, k1: float = 1.5, b: float = 0.75) -> None:
        self.chunks = chunks
        self.k1 = k1
        self.b = b
        self.metadatas = [infer_chunk_metadata(c) for c in chunks]
        self.doc_tokens: list[list[str]] = []
        self.doc_freqs: dict[str, int] = {}
        self.term_freqs: list[dict[str, int]] = []

        for chunk, meta in zip(chunks, self.metadatas, strict=True):
            toks = tokenize(chunk.content, expand=True) + [s.lower() for s in meta["synonyms"]]
            self.doc_tokens.append(toks)
            tf: dict[str, int] = {}
            for t in toks:
                tf[t] = tf.get(t, 0) + 1
            self.term_freqs.append(tf)
            for t in tf:
                self.doc_freqs[t] = self.doc_freqs.get(t, 0) + 1

        self.n_docs = len(chunks)
        self.avg_dl = (sum(len(d) for d in self.doc_tokens) / self.n_docs) if self.n_docs else 1.0

    def score(self, query: str) -> list[float]:
        q_tokens = tokenize(query, expand=True)
        if not q_tokens or self.n_docs == 0:
            return [0.0] * self.n_docs

        scores = [0.0] * self.n_docs
        for qt in q_tokens:
            df = self.doc_freqs.get(qt, 0)
            if df == 0:
                continue
            idf = math.log((self.n_docs - df + 0.5) / (df + 0.5) + 1.0)
            for i in range(self.n_docs):
                tf = self.term_freqs[i].get(qt, 0)
                if tf == 0:
                    continue
                dl = len(self.doc_tokens[i])
                denom = tf + self.k1 * (1.0 - self.b + self.b * (dl / self.avg_dl))
                scores[i] += idf * (tf * (self.k1 + 1.0)) / denom
        return scores


def reciprocal_rank_fusion(
    *ranked_lists: list[int],
    k: int = 60,
) -> dict[int, float]:
    """Combine multiple ranked doc-index lists using standard Reciprocal Rank Fusion."""
    fused: dict[int, float] = {}
    for ranking in ranked_lists:
        for rank, doc_idx in enumerate(ranking, start=1):
            fused[doc_idx] = fused.get(doc_idx, 0.0) + 1.0 / (k + rank)
    return fused


def hybrid_retrieve_local(
    index: LocalBM25Index,
    query: str,
    *,
    semantic_scores: list[float] | None = None,
    top_k: int = 5,
    current_appliance: str | None = None,
    current_issue: str | None = None,
) -> list[HybridScore]:
    """Run contextualized BM25 + optional semantic RRF fusion + lightweight metadata reranking."""
    ctx_query = contextualize_query(
        query,
        current_appliance=current_appliance,
        current_issue=current_issue,
    )
    bm25_scores = index.score(ctx_query)
    n = index.n_docs
    sem_scores = semantic_scores if (semantic_scores is not None and len(semantic_scores) == n) else [0.0] * n

    bm25_ranked = sorted(range(n), key=lambda i: bm25_scores[i], reverse=True)
    bm25_nonzero = [i for i in bm25_ranked if bm25_scores[i] > 0.0]

    if semantic_scores is not None:
        sem_ranked = sorted(range(n), key=lambda i: sem_scores[i], reverse=True)
        fused = reciprocal_rank_fusion(bm25_nonzero, sem_ranked)
    else:
        fused = reciprocal_rank_fusion(bm25_nonzero)

    target_appliance = detect_query_appliance(ctx_query)
    q_low = ctx_query.lower()

    results: list[HybridScore] = []
    for i in range(n):
        meta = index.metadatas[i]
        base_rrf = fused.get(i, 0.0)
        boost = 0.0
        if target_appliance and meta.get("appliance") == target_appliance:
            boost += 0.015
        if meta.get("category") == "safety" and any(w in q_low for w in ("burning", "smoke", "spark", "shock", "gas leak", "fire", "jalne", "dhuan", "आग", "धुआं", "जलने", "चिंगारी", "करंट")):
            boost += 0.02
        # Penalize pricing mismatch when user explicitly asks for another appliance's price
        if target_appliance and meta.get("appliance") and meta["appliance"] != target_appliance:
            boost -= 0.008

        rerank_score = round(base_rrf + boost, 6)
        results.append(
            HybridScore(
                chunk_index=index.chunks[i].chunk_index,
                section_title=index.chunks[i].section_title,
                bm25_score=round(bm25_scores[i], 4),
                semantic_score=round(sem_scores[i], 4),
                rrf_score=round(base_rrf, 6),
                rerank_score=rerank_score,
                metadata=meta,
            )
        )

    results.sort(key=lambda r: (r.rerank_score, r.bm25_score, r.semantic_score), reverse=True)
    return results[:top_k]
