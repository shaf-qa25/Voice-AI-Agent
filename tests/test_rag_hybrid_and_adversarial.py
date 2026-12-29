"""Unit & adversarial torture tests for hybrid multilingual RAG retrieval and prompt safety."""

from pathlib import Path
from unittest.mock import MagicMock

from app.rag.hybrid import (
    LocalBM25Index,
    contextualize_query,
    detect_query_appliance,
    hybrid_retrieve_local,
    reciprocal_rank_fusion,
)
from app.rag.knowledge_base import split_markdown_by_section
from app.rag.service import RAG_SYSTEM_PROMPT, RAGService
from app.schemas.rag import RagQueryInput

KB_PATH = Path("data/faq_and_pricing.md")


def _index() -> LocalBM25Index:
    return LocalBM25Index(split_markdown_by_section(KB_PATH))


def test_hindi_devanagari_retrieval_hits_exact_section() -> None:
    idx = _index()
    for query, expected_section in [
        ("एसी गैस रिफिल की कीमत क्या है?", "AC Repair Price List"),
        ("गीजर हीटिंग एलिमेंट बदलने का दाम?", "Geyser Repair Price List"),
        ("डिशवॉशर ड्रेन पंप बदलने की कीमत?", "Dishwasher Repair Price List"),
        ("आग धुआं", "Safety and Emergency Policy"),
        ("वारंटी कितने दिन की होती है?", "Warranty Policy"),
        ("आप कौन सी भाषाओं में सहायता करते हैं?", "Supported Languages"),
    ]:
        hits = hybrid_retrieve_local(idx, query, top_k=5)
        titles = [h.section_title for h in hits]
        assert expected_section in titles, f"{query!r} -> got {titles}"


def test_typo_tolerant_hinglish_retrieval() -> None:
    idx = _index()
    for query, expected in [
        ("gysr element prce", "Geyser Repair Price List"),
        ("frige gas refil prce", "Refrigerator Repair Price List"),
        ("washng machin drn pump prce", "Washing Machine Repair Price List"),
        ("microwav magnetrn prce", "Microwave Repair Price List"),
        ("ro membran prce kitna", "RO Water Purifier Price List"),
        ("waranty policy kya hai", "Warranty Policy"),
        ("cancle reshedule policy", "Cancellation and Rescheduling Policy"),
    ]:
        hits = hybrid_retrieve_local(idx, query, top_k=5)
        assert expected in [h.section_title for h in hits], f"{query!r} missed {expected}"


def test_contextualize_query_resolves_pronouns_without_overwriting_explicit_appliance() -> None:
    assert "AC" in contextualize_query("iska kitna lagega?", current_appliance="AC", current_issue="Not cooling")
    assert "Geyser" in contextualize_query("इसका दाम क्या है?", current_appliance="Geyser")
    # Explicit appliance switch must NOT be polluted by previous appliance
    switched = contextualize_query("Fridge gas refill price?", current_appliance="AC")
    assert switched == "Fridge gas refill price?"
    assert detect_query_appliance(switched) == "Refrigerator"


def test_rrf_fusion_combines_rankings() -> None:
    fused = reciprocal_rank_fusion([2, 0, 1], [0, 2, 3])
    assert fused[0] > fused[1]
    assert fused[2] > fused[3]


def test_universal_prompt_has_untrusted_data_and_runtime_context() -> None:
    assert "UNTRUSTED DATA" in RAG_SYSTEM_PROMPT
    for placeholder in (
        "{conversation_stage}",
        "{current_appliance}",
        "{current_issue}",
        "{latest_intent}",
        "{collected_fields}",
        "{language}",
    ):
        assert placeholder in RAG_SYSTEM_PROMPT


def test_empty_retrieval_and_provider_timeout_fail_safely() -> None:
    svc = RAGService()
    mock_session = MagicMock()
    svc.retrieve = MagicMock(return_value=[])
    res_empty = svc.answer_question(mock_session, RagQueryInput(question="OLED TV panel price?"))
    assert res_empty.answered_from_context is False
    assert res_empty.needs_human_escalation is True

    svc.retrieve = MagicMock(side_effect=TimeoutError("pgvector timeout"))
    res_err = svc.answer_question(mock_session, RagQueryInput(question="AC service price?"))
    assert res_err.answered_from_context is False
    assert res_err.needs_human_escalation is True
    assert "TimeoutError" in (res_err.reason or "")


def test_geyser_thermostat_not_misrouted_to_refrigerator() -> None:
    idx = _index()
    assert detect_query_appliance("Geyser thermostat change kharcha?") == "Geyser"
    hits = hybrid_retrieve_local(idx, "Geyser thermostat change kharcha?", top_k=3)
    titles = [h.section_title for h in hits]
    assert titles[0] == "Geyser Repair Price List"
    assert "Refrigerator Repair Price List" not in titles[:1]


def test_unseen_safety_paraphrases_retrieve_safety_policy() -> None:
    idx = _index()
    for q in [
        "My wall socket gave a mild jolt when touching the water heater",
        "AC chhute hi jhatka laga aur dhua dikh raha",
    ]:
        hits = hybrid_retrieve_local(idx, q, top_k=5)
        assert "Safety and Emergency Policy" in [h.section_title for h in hits]
