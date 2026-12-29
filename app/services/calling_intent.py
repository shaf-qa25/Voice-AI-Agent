"""Deterministic, rule-based intent detection for the Calling Agent (no LLM)."""

import re

from app.schemas.calling import CallIntent, CustomerResponse
from app.schemas.common import Language

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")

# --- ASCII phrase patterns (English & Hinglish, word-boundary matched) ---

_DNC_ASCII_RE = re.compile(
    r"\b("
    r"do not call|don't call|dont call|stop calling|never call|"
    r"remove my number|remove me|unsubscribe|dnc|no more calls|no calls|"
    r"don't contact|dont contact|do not contact|"
    r"call mat karo|call mat karna|dobara call mat|mat call karo|"
    r"phone mat karo|phone mat karna|dobara phone mat|pareshan mat karo|pareshan mat|"
    r"contact mat karo|ab call mat|call mat|number hata do|"
    r"mujhe call nahi chahiye|call nahi chahiye|phone nahi chahiye"
    r")\b",
    re.IGNORECASE,
)

_NEGATED_DNC_ASCII_RE = re.compile(
    r"\b("
    r"don't stop calling|dont stop calling|do not stop calling|"
    r"don't want you to stop calling|dont want you to stop calling|"
    r"do not want you to stop calling"
    r")\b",
    re.IGNORECASE,
)

_NEGATIVE_CONFIRM_ASCII_RE = re.compile(
    r"\b("
    r"don't want to confirm|dont want to confirm|do not want to confirm|"
    r"not confirmed|don't confirm|dont confirm|do not confirm|"
    r"confirm nahi karna|confirm nahi|abhi confirm nahi|cannot confirm|can't confirm|"
    r"confirm mat karna|confirm mat karo|confirm mat"
    r")\b",
    re.IGNORECASE,
)

_NEGATED_RESCHEDULE_ASCII_RE = re.compile(
    r"\b("
    r"don't want to reschedule|dont want to reschedule|do not want to reschedule|"
    r"don't reschedule|dont reschedule|do not reschedule|"
    r"reschedule nahi|reschedule mat"
    r")\b",
    re.IGNORECASE,
)

_NEGATED_CANCEL_ASCII_RE = re.compile(
    r"\b("
    r"don't cancel|dont cancel|do not cancel|"
    r"don't want to cancel|dont want to cancel|do not want to cancel|"
    r"cancel mat karna|cancel mat karo|cancel mat|cancel nahi karna|cancel nahi|"
    r"radd mat karna|radd mat karo|radd mat|radd nahi"
    r")\b",
    re.IGNORECASE,
)

_CONTRADICTION_ASCII_RE = re.compile(
    r"\b("
    r"actually rehne do|rehne do|never mind|nevermind|forget it|leave it"
    r")\b",
    re.IGNORECASE,
)

_LATER_CONFIRM_OVERRIDE_RE = re.compile(
    r"\b("
    r"ab\s+confirm|actually\s+(?:yes\s+)?confirm"
    r")\b",
    re.IGNORECASE,
)

_UNCERTAIN_OR_CONDITIONAL_ASCII_RE = re.compile(
    r"\b("
    r"maybe|perhaps|not sure|unsure|let me check|i'll let you know|will let you know|"
    r"if tomorrow|if morning|if evening|"
    r"shayad|dekhte hain|dekhta hoon|dekhti hoon|soch ke batata|soch ke batati|"
    r"baad mein batata|baad mein batati|agar\b.*\btoh|agar\b.*\bho"
    r")\b",
    re.IGNORECASE,
)

_CHANGED_MIND_ASCII_RE = re.compile(
    r"\b("
    r"changed my mind|change of mind|no longer available|"
    r"not available anymore|won't be home|wont be home|"
    r"will not be home|won't be at home|wont be at home|will not be at home|"
    r"not going to be home|can't make it|cant make it|"
    r"irada badal gaya|plan badal gaya|man badal gaya|"
    r"ab nahi chahiye|ab available nahi"
    r")\b",
    re.IGNORECASE,
)

_RESCHEDULE_ASCII_RE = re.compile(
    r"\b("
    r"reschedule|another time|different time|next week|postpone|"
    r"change time|change slot|change date|move the visit|shift to|"
    r"tomorrow instead|later today|later|not now|"
    r"doosra slot|dusra slot|doosre din|dusre din|baad mein|baad me|"
    r"agle hafte|time badal|slot badal|date badal|time change|slot change|"
    r"kal nahi parso|kal nahi, parso|aaj nahi kal|shift kar do|aage badha do"
    r")\b",
    re.IGNORECASE,
)

_CANCEL_ASCII_RE = re.compile(
    r"\b("
    r"cancel|don't come|dont come|not needed|no longer need|"
    r"not home|not at home|out of town|away|"
    r"radd kar do|radd|nahi chahiye|mat aana|mat aao|"
    r"ghar pe nahi|ghar par nahi|nahi rahunga|nahi rahungi|"
    r"bahar hoon|bahar hu|bahar ja raha|bahar ja rahi|"
    r"nahi ho payega|nahi ho paega"
    r")\b",
    re.IGNORECASE,
)

_FAQ_ASCII_RE = re.compile(
    r"\b("
    r"price|cost|charge|charges|fee|fees|warranty|policy|payment|upi|"
    r"how much|rate|timing|hours|refund|compressor|how long|what time|when will|"
    r"which slot|visit timing|service charge|technician arrive|"
    r"amc|subscription|plans?|pincode|pin code|service area|toll free|customer care|"
    r"kitna|kitne|kharcha|daam|paisa|paise|kitne baje|kab tak|kab aayega|kab aayenge|samay"
    r")\b",
    re.IGNORECASE,
)

_CONFIRM_ASCII_RE = re.compile(
    r"\b("
    r"confirm|confirmed|yes|yeah|yep|sure|sounds good|"
    r"go ahead|i will be home|i'll be home|send technician|please come|"
    r"available|"
    r"haan|haa|ha ji|haan ji|han ji|theek hai|thik hai|pakka|"
    r"sahi hai|done|aa jao|aa jaiye|ghar pe hoon|ghar par hoon|"
    r"confirm kar do|confirm hai|bilkul"
    r")\b",
    re.IGNORECASE,
)

_HINGLISH_MARKERS_RE = re.compile(
    r"\b("
    r"haan|haa|han ji|ha ji|theek|thik|nahi|mat|karo|karna|chahiye|mujhe|"
    r"kal|parso|aaj|baad|mein|ghar|pe|par|hoon|hu|rahunga|rahungi|"
    r"doosra|dusra|badal|kitna|kitne|kharcha|daam|pakka|bilkul|radd|"
    r"dobara|pareshan|jao|jaiye|aana|aao|sahi|abhi|toh|agar|shayad|"
    r"dekhte|acha|accha|bas|baje|kab|samay"
    r")\b",
    re.IGNORECASE,
)

_ENGLISH_MARKERS_RE = re.compile(
    r"\b("
    r"please|confirm|confirmed|cancel|reschedule|booking|visit|tomorrow|"
    r"next|week|don't|dont|do|not|stop|calling|never|again|what|is|the|"
    r"charge|charges|price|cost|how|much|when|timing|thank|thanks|yes|yeah|"
    r"my|will|won't|wont|home|changed|mind|sorry|available|service|technician|"
    r"want|need|can|we|you|me|remove|number|contact|sure|later|another|"
    r"different|time|slot|date|change|maybe|perhaps|unsure"
    r")\b",
    re.IGNORECASE,
)

# --- Devanagari Hindi phrase tuples (substring matched to avoid \b mark issues) ---

_DNC_HINDI_PHRASES: tuple[str, ...] = (
    "कॉल मत करो",
    "कॉल मत करना",
    "दोबारा कॉल मत",
    "अब कॉल मत",
    "फोन मत करो",
    "फ़ोन मत करो",
    "फोन मत करना",
    "फ़ोन मत करना",
    "परेशान मत करो",
    "संपर्क मत करो",
    "नंबर हटा दो",
    "कॉल नहीं चाहिए",
    "फोन नहीं चाहिए",
    "फ़ोन नहीं चाहिए",
)

_NEGATIVE_CONFIRM_HINDI_PHRASES: tuple[str, ...] = (
    "कन्फर्म नहीं",
    "कन्फ़र्म नहीं",
    "कन्फर्म मत",
    "कन्फ़र्म मत",
)

_NEGATED_CANCEL_HINDI_PHRASES: tuple[str, ...] = (
    "रद्द मत",
    "कैंसल मत",
    "कैंसिल मत",
    "रद्द नहीं",
    "कैंसल नहीं",
    "कैंसिल नहीं",
)

_UNCERTAIN_HINDI_PHRASES: tuple[str, ...] = (
    "शायद",
    "देखते हैं",
    "पता नहीं",
    "सोच कर बता",
    "अगर",
)

_CHANGED_MIND_HINDI_PHRASES: tuple[str, ...] = (
    "इरादा बदल गया",
    "प्लान बदल गया",
    "मन बदल गया",
    "अब नहीं चाहिए",
    "अब उपलब्ध नहीं",
)

_RESCHEDULE_HINDI_PHRASES: tuple[str, ...] = (
    "रीशेड्यूल",
    "दूसरा स्लॉट",
    "दूसरे दिन",
    "बाद में",
    "अगले हफ्ते",
    "समय बदल",
    "तारीख बदल",
    "स्लॉट बदल",
    "आगे बढ़ा दो",
)

_CANCEL_HINDI_PHRASES: tuple[str, ...] = (
    "रद्द",
    "कैंसल",
    "कैंसिल",
    "नहीं चाहिए",
    "मत आना",
    "मत आओ",
    "घर पर नहीं",
    "नहीं रहूंगा",
    "नहीं रहूँगी",
    "नहीं रहूंगी",
    "बाहर हूँ",
    "बाहर हूं",
    "बाहर जा रहा",
    "बाहर जा रही",
    "नहीं हो पाएगा",
)

_FAQ_HINDI_PHRASES: tuple[str, ...] = (
    "कितना",
    "कितने",
    "खर्चा",
    "खर्च",
    "दाम",
    "कीमत",
    "वारंटी",
    "चार्ज",
    "शुल्क",
    "भुगतान",
    "पैसे",
    "कितने बजे",
    "कब तक",
    "कब आएगा",
    "कब आएंगे",
    "समय क्या",
)

_CONFIRM_HINDI_PHRASES: tuple[str, ...] = (
    "हाँ",
    "हां",
    "ठीक है",
    "पक्का",
    "सही है",
    "आ जाओ",
    "आ जाइए",
    "घर पर हूँ",
    "घर पर हूं",
    "कन्फ़र्म",
    "कन्फर्म",
    "बिल्कुल",
)


def _contains_any(text: str, phrases: tuple[str, ...]) -> bool:
    return any(phrase in text for phrase in phrases)


def _detect_language(text: str, fallback: Language) -> Language:
    """Deterministically detect English, Hindi (Devanagari), or Hinglish."""
    if not text:
        return fallback
    if _DEVANAGARI_RE.search(text):
        return "hindi"
    if _HINGLISH_MARKERS_RE.search(text):
        return "hinglish"
    if _ENGLISH_MARKERS_RE.search(text):
        return "english"
    return fallback


def _match_negated_dnc(text: str) -> bool:
    return bool(_NEGATED_DNC_ASCII_RE.search(text))


def _match_dnc(text: str) -> bool:
    if _match_negated_dnc(text):
        return False
    return bool(_DNC_ASCII_RE.search(text) or _contains_any(text, _DNC_HINDI_PHRASES))


def _match_negated_reschedule(text: str) -> bool:
    return bool(_NEGATED_RESCHEDULE_ASCII_RE.search(text))


def _match_contradiction(text: str) -> bool:
    return bool(_CONTRADICTION_ASCII_RE.search(text))


def _match_later_confirm_override(text: str) -> bool:
    return bool(_LATER_CONFIRM_OVERRIDE_RE.search(text))


def _match_negative_confirm(text: str) -> bool:
    return bool(
        _NEGATIVE_CONFIRM_ASCII_RE.search(text)
        or _contains_any(text, _NEGATIVE_CONFIRM_HINDI_PHRASES)
    )


def _match_negated_cancel(text: str) -> bool:
    return bool(
        _NEGATED_CANCEL_ASCII_RE.search(text)
        or _contains_any(text, _NEGATED_CANCEL_HINDI_PHRASES)
    )


def _match_uncertain_or_conditional(text: str) -> bool:
    return bool(
        _UNCERTAIN_OR_CONDITIONAL_ASCII_RE.search(text)
        or _contains_any(text, _UNCERTAIN_HINDI_PHRASES)
    )


def _match_changed_mind(text: str) -> bool:
    return bool(
        _CHANGED_MIND_ASCII_RE.search(text)
        or _contains_any(text, _CHANGED_MIND_HINDI_PHRASES)
    )


def _match_reschedule(text: str) -> bool:
    return bool(
        _RESCHEDULE_ASCII_RE.search(text)
        or _contains_any(text, _RESCHEDULE_HINDI_PHRASES)
    )


def _match_cancel(text: str) -> bool:
    return bool(_CANCEL_ASCII_RE.search(text) or _contains_any(text, _CANCEL_HINDI_PHRASES))


def _match_faq(text: str) -> bool:
    return bool(_FAQ_ASCII_RE.search(text) or _contains_any(text, _FAQ_HINDI_PHRASES))


def _match_confirm(text: str) -> bool:
    return bool(_CONFIRM_ASCII_RE.search(text) or _contains_any(text, _CONFIRM_HINDI_PHRASES))


def detect_intent(
    raw_response: str | None = None,
    *,
    dtmf_input: str | None = None,
    no_answer: bool = False,
    preferred_language: Language = "hinglish",
    previously_confirmed: bool = False,
) -> CustomerResponse:
    """Deterministically classify a customer's keypad or text response.

    Priority order:
    1. Do-Not-Call (always overrides DTMF and everything else)
    2. DTMF keypad input ('1' confirm, '2' cancel/changed_mind, '3' reschedule,
       '7' or any other unsupported/malformed key -> invalid_input)
    3. No answer (explicit flag or empty/whitespace text with no DTMF)
    4. Changed mind (explicit phrase)
    5. Reschedule (checked before cancel so "cancel nahi, bas time change" maps cleanly)
    6. Cancel (respects negated cancel like "cancel mat karna"; upgrades to
       changed_mind when ``previously_confirmed`` is True)
    7. FAQ question (checked before confirm so mixed confirm+FAQ routes to FAQ)
    8. Negative confirmation / uncertain or conditional phrasing -> invalid_input
    9. Confirm
    10. Invalid / unclear fallback
    """
    raw = raw_response or ""
    cleaned_text = raw.strip()
    dtmf = dtmf_input.strip() if dtmf_input is not None else None
    if dtmf == "":
        dtmf = None

    language = _detect_language(cleaned_text, preferred_language)

    # 1. DNC safety check (highest priority — overrides DTMF too)
    if cleaned_text and _match_dnc(cleaned_text):
        return CustomerResponse(
            raw_response=raw,
            detected_intent=CallIntent.DO_NOT_CALL,
            language=language,
            confidence=0.98,
            dtmf_input=dtmf,
        )

    # 2. DTMF keypad handling (supported: 1, 2, 3; '7' and any other/multi-key -> INVALID_INPUT)
    if dtmf is not None:
        if dtmf == "1":
            intent = CallIntent.CONFIRM
        elif dtmf == "2":
            intent = CallIntent.CHANGED_MIND if previously_confirmed else CallIntent.CANCEL
        elif dtmf == "3":
            intent = CallIntent.RESCHEDULE
        else:
            intent = CallIntent.INVALID_INPUT
        return CustomerResponse(
            raw_response=raw,
            detected_intent=intent,
            language=language,
            confidence=1.0,
            dtmf_input=dtmf,
        )

    # 3. No answer
    if no_answer or not cleaned_text:
        return CustomerResponse(
            raw_response=raw,
            detected_intent=CallIntent.NO_ANSWER,
            language=language,
            confidence=1.0,
            dtmf_input=None,
        )

    # 4. Changed mind (explicit)
    if _match_changed_mind(cleaned_text):
        return CustomerResponse(
            raw_response=raw,
            detected_intent=CallIntent.CHANGED_MIND,
            language=language,
            confidence=0.92,
            dtmf_input=None,
        )

    # 4b. Negated DNC phrase without another clear intent -> safe INVALID_INPUT
    # (prevents false DNC and avoids inventing a booking action)
    if _match_negated_dnc(cleaned_text):
        return CustomerResponse(
            raw_response=raw,
            detected_intent=CallIntent.INVALID_INPUT,
            language=language,
            confidence=0.0,
            dtmf_input=None,
        )

    # 4c. Retraction / contradiction (e.g., "cancel kar do, actually rehne do")
    if _match_cancel(cleaned_text) and _match_contradiction(cleaned_text):
        return CustomerResponse(
            raw_response=raw,
            detected_intent=CallIntent.INVALID_INPUT,
            language=language,
            confidence=0.0,
            dtmf_input=None,
        )

    # 4d. Explicit pivot to confirm after mentioning cancel (e.g., "pehle cancel bola tha, ab confirm karna hai")
    if (
        _match_later_confirm_override(cleaned_text)
        and not _match_negative_confirm(cleaned_text)
        and not _match_uncertain_or_conditional(cleaned_text)
    ):
        return CustomerResponse(
            raw_response=raw,
            detected_intent=CallIntent.CONFIRM,
            language=language,
            confidence=0.88,
            dtmf_input=None,
        )

    # 5. Reschedule (ignored if negated like "reschedule nahi, cancel karna hai")
    if _match_reschedule(cleaned_text) and not _match_negated_reschedule(cleaned_text):
        return CustomerResponse(
            raw_response=raw,
            detected_intent=CallIntent.RESCHEDULE,
            language=language,
            confidence=0.90,
            dtmf_input=None,
        )

    # 6. Cancel (ignore negated cancel phrases like "cancel mat karna" / "don't cancel")
    if _match_cancel(cleaned_text) and not _match_negated_cancel(cleaned_text):
        return CustomerResponse(
            raw_response=raw,
            detected_intent=CallIntent.CHANGED_MIND if previously_confirmed else CallIntent.CANCEL,
            language=language,
            confidence=0.90,
            dtmf_input=None,
        )

    # 7. FAQ question (checked before confirm so "ok kitna charge hai?" routes to FAQ)
    if _match_faq(cleaned_text):
        return CustomerResponse(
            raw_response=raw,
            detected_intent=CallIntent.FAQ_QUESTION,
            language=language,
            confidence=0.85,
            dtmf_input=None,
        )

    # 8. Negative confirmation or uncertain/conditional statement — never force confirm
    if _match_negative_confirm(cleaned_text) or _match_uncertain_or_conditional(cleaned_text):
        return CustomerResponse(
            raw_response=raw,
            detected_intent=CallIntent.INVALID_INPUT,
            language=language,
            confidence=0.0,
            dtmf_input=None,
        )

    # 9. Confirm
    if _match_confirm(cleaned_text):
        return CustomerResponse(
            raw_response=raw,
            detected_intent=CallIntent.CONFIRM,
            language=language,
            confidence=0.90,
            dtmf_input=None,
        )

    # 10. Invalid / ambiguous fallback — never invent a booking action
    return CustomerResponse(
        raw_response=raw,
        detected_intent=CallIntent.INVALID_INPUT,
        language=language,
        confidence=0.0,
        dtmf_input=None,
    )
