"""Fresh conversational intake flow (no pre-seeded booking or preselected appliance).

Handles natural open-ended customer conversations:
  greeting -> appliance/problem extraction -> explicit issue confirmation
           -> explicit booking consent -> step-by-step detail collection
While preserving safety escalation, DNC priority, grounded RAG FAQs,
and mid-conversation appliance/problem switching across turns.
"""

from dataclasses import dataclass, field
from datetime import date
import re
import threading
from typing import Any

from app.rag.service import RAGService
from app.schemas.rag import RagQueryInput
from app.services.calling_intent import _detect_language, _match_dnc, _match_faq
from app.services.detail_extractor import (
    detect_safety_hazard,
    extract_address_area,
    extract_address_landmark,
    extract_appliance_problem,
    extract_appliance_type,
    extract_preferred_date,
    extract_preferred_time_slot,
)
from app.services.detail_service import _problem_clarification_question

_GREETING_RE = re.compile(
    r"^\s*(?:hello|hi|hey|good morning|good afternoon|good evening|namaste|नमस्ते|हेलो|हैलो)\b|"
    r"awaaz aa rahi|awaz aa rahi|can you hear me|आवाज़ आ रही|आवाज आ रही",
    re.IGNORECASE,
)

_YES_RE = re.compile(
    r"^\s*(?:yes|yeah|yep|yup|sure|correct|right|exactly|true|ok|okay|please|book it|go ahead|"
    r"haan|haa|han|ha|haan ji|han ji|ha ji|sahi|sahi hai|theek hai|thik hai|bilkul|pakka|zaroor|"
    r"हाँ|हां|जी|सही|सही है|ठीक है|बिल्कुल|बुक कर दो|कर दो)\b|"
    r"\b(?:yes please|that is correct|that's correct|sounds right|book a technician|book it|please book|"
    r"want to book|need a booking|book kar do|book karna hai|technician bhej do)\b",
    re.IGNORECASE,
)

_NO_RE = re.compile(
    r"^\s*(?:no|nope|nah|wrong|incorrect|not now|no thanks|skip|cancel|"
    r"nahi|na|nahin|galat|abhi nahi|mat karo|rehne do|"
    r"नहीं|ना|गलत|अभी नहीं|मत करो|रहने दो)\b|"
    r"\b(?:just asking|only asking|just wanted info|don't want to book|dont want to book|"
    r"do not want to book|not looking to book|no booking|sirf pooch|sirf jankari)\b",
    re.IGNORECASE,
)

_BOOKING_REQUEST_RE = re.compile(
    r"\b(?:book|booking|schedule|appointment|technician visit|send a technician|"
    r"book kar do|book karna hai|visit book|technician bhej)\b|"
    r"बुक|अपॉइंटमेंट|टेक्नीशियन भेज",
    re.IGNORECASE,
)


def _format_problem_phrase(problem: str, language: str) -> str:
    low = problem.strip().lower()
    if language == "hindi":
        mapping = {
            "not cooling": "कूलिंग नहीं होने की",
            "water leaking": "पानी लीक होने की",
            "not turning on": "चालू नहीं होने की",
            "not heating": "गर्म नहीं होने की",
            "not spinning": "स्पिन नहीं होने की",
            "not draining": "पानी नहीं निकलने की",
            "loud noise or vibration": "आवाज़ या वाइब्रेशन की",
        }
        return mapping.get(low, low)
    if language == "hinglish":
        mapping = {
            "not cooling": "cooling",
            "water leaking": "water leaking",
            "not turning on": "power / turning on",
            "not heating": "heating",
            "not spinning": "spinning",
            "not draining": "draining",
            "loud noise or vibration": "noise / vibration",
        }
        return mapping.get(low, low)
    return low


@dataclass
class IntakeSession:
    session_id: str
    stage: str = "greeting"  # greeting | clarify_issue | confirm_issue | ask_booking | collecting_details | declined | escalated | stopped_dnc | completed
    language: str = "english"
    appliance_type: str | None = None
    appliance_problem: str | None = None
    ambiguous_problem: str | None = None
    issue_confirmed: bool = False
    booking_consented: bool = False
    address_area: str | None = None
    address_landmark: str | None = None
    preferred_date: date | None = None
    preferred_time_slot: str | None = None
    last_asked_field: str | None = None
    dnc_requested: bool = False
    urgency_flag: bool = False
    requires_human_review: bool = False
    escalation_reason: str | None = None
    history: list[dict[str, str]] = field(default_factory=list)

    def extracted_summary(self) -> dict[str, Any]:
        return {
            "appliance_type": self.appliance_type,
            "appliance_problem": self.appliance_problem,
            "issue_confirmed": self.issue_confirmed,
            "booking_consented": self.booking_consented,
            "address_area": self.address_area,
            "address_landmark": self.address_landmark,
            "preferred_date": self.preferred_date.isoformat() if self.preferred_date else None,
            "preferred_time_slot": self.preferred_time_slot,
        }


class IntakeSessionManager:
    """Thread-safe in-memory session store for fresh, no-preselected-booking conversations."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, IntakeSession] = {}

    def get_or_create(self, session_id: str) -> IntakeSession:
        with self._lock:
            sess = self._sessions.get(session_id)
            if sess is None:
                sess = IntakeSession(session_id=session_id)
                self._sessions[session_id] = sess
            return sess

    def reset(self, session_id: str) -> None:
        with self._lock:
            self._sessions.pop(session_id, None)


_manager_singleton: IntakeSessionManager | None = None


def get_intake_session_manager() -> IntakeSessionManager:
    global _manager_singleton
    if _manager_singleton is None:
        _manager_singleton = IntakeSessionManager()
    return _manager_singleton


def _response_dict(
    sess: IntakeSession,
    *,
    current_stage: str,
    status: str,
    awaiting: bool,
    message: str,
    rag_result: dict[str, Any] | None = None,
    decision_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "session_id": sess.session_id,
        "visit_id": None,
        "current_stage": current_stage,
        "status": status,
        "awaiting_customer_input": awaiting,
        "dnc_requested": sess.dnc_requested,
        "urgency_flag": sess.urgency_flag,
        "requires_human_review": sess.requires_human_review,
        "escalation_reason": sess.escalation_reason,
        "response_message": message,
        "calling_result": None,
        "detail_result": {
            "details": sess.extracted_summary(),
            "intake_stage": sess.stage,
            "rag_result": rag_result,
        },
        "decision_result": decision_result,
        "warnings": [],
    }


def _confirm_issue_prompt(appliance: str, problem: str, language: str) -> str:
    phrased = _format_problem_phrase(problem, language)
    if language == "hindi":
        return f"ठीक है, आपके {appliance} में {phrased} समस्या आ रही है। क्या यह सही है?"
    if language == "hinglish":
        return f"Theek hai, aapke {appliance} mein {phrased} issue aa raha hai. Kya yeh sahi hai?"
    return f"Okay, you're facing a {phrased} issue with your {appliance}. Is that correct?"


def _ask_booking_prompt(language: str) -> str:
    if language == "hindi":
        return "क्या आप टेक्नीशियन विजिट बुक करने के लिए मेरी मदद चाहते हैं?"
    if language == "hinglish":
        return "Kya aap technician visit book karne mein meri madad chahenge?"
    return "Would you like me to help you book a technician visit?"


def _next_detail_prompt(sess: IntakeSession) -> tuple[str | None, str]:
    lang = sess.language
    if not sess.address_area:
        sess.last_asked_field = "address_area"
        if lang == "hindi":
            return "address_area", "कृपया अपना एरिया या पूरा पता बता दें।"
        if lang == "hinglish":
            return "address_area", "Kripya apna area ya poora address bata dein."
        return "address_area", "Could you share your area or service address?"

    if not sess.address_landmark:
        sess.last_asked_field = "address_landmark"
        if lang == "hindi":
            return "address_landmark", "कृपया पास का कोई लैंडमार्क बता दें।"
        if lang == "hinglish":
            return "address_landmark", "Kripya paas ka koi landmark bata dein."
        return "address_landmark", "Could you share a nearby landmark?"

    if not sess.preferred_date:
        sess.last_asked_field = "preferred_date"
        if lang == "hindi":
            return "preferred_date", "विजिट के लिए कौन सी तारीख ठीक रहेगी (आज, कल, परसों या YYYY-MM-DD)?"
        if lang == "hinglish":
            return "preferred_date", "Visit ke liye kaunsi date theek rahegi (aaj, kal, parso, ya YYYY-MM-DD)?"
        return "preferred_date", "Which date would you prefer for the visit (today, tomorrow, or YYYY-MM-DD)?"

    if not sess.preferred_time_slot:
        sess.last_asked_field = "preferred_time_slot"
        if lang == "hindi":
            return "preferred_time_slot", "कौन सा समय स्लॉट ठीक रहेगा: 09:00-11:00, 11:00-13:00, 14:00-16:00, या 16:00-18:00?"
        if lang == "hinglish":
            return "preferred_time_slot", "Kaunsa time slot theek rahega: 09:00-11:00, 11:00-13:00, 14:00-16:00, ya 16:00-18:00?"
        return "preferred_time_slot", "Which time slot works best: 09:00-11:00, 11:00-13:00, 14:00-16:00, or 16:00-18:00?"

    sess.last_asked_field = None
    return None, ""


def _answer_faq_with_context(
    sess: IntakeSession,
    question: str,
    *,
    rag_service: RAGService | None,
    db_session: Any | None,
) -> tuple[str, bool, dict[str, Any] | None]:
    if rag_service is None or db_session is None:
        msg = (
            "I don't have access to our pricing and policy knowledge base right now. "
            "I'm escalating your question to a human coordinator."
        )
        return msg, True, None

    try:
        res = rag_service.answer_question(
            db_session,
            RagQueryInput(question=question, language=sess.language),
        )
        dump = res.model_dump(mode="json")
        return res.answer, bool(res.needs_human_escalation or not res.answered_from_context), dump
    except Exception:
        msg = (
            "I could not verify that information right now. "
            "I'm escalating your question to a human coordinator."
        )
        return msg, True, None


def run_intake_turn(
    sess: IntakeSession,
    *,
    raw_message: str | None,
    reference_date: date | None = None,
    rag_service: RAGService | None = None,
    db_session: Any | None = None,
) -> dict[str, Any]:
    """Process one conversational intake turn without any pre-seeded booking."""
    ref_date = reference_date or date.today()
    text = (raw_message or "").strip()

    if sess.dnc_requested:
        return _response_dict(
            sess,
            current_stage="done",
            status="stopped_dnc",
            awaiting=False,
            message="You are on our Do-Not-Call list. We will not contact you again.",
        )

    if text:
        sess.language = _detect_language(text, sess.language)
        sess.history.append({"role": "user", "content": text})

    # 1. DNC ALWAYS wins
    if text and _match_dnc(text):
        sess.dnc_requested = True
        sess.stage = "stopped_dnc"
        msg = (
            "Understood. We have noted your Do-Not-Call request and will not contact you again."
            if sess.language == "english"
            else "Samajh gaya. Humne aapka Do-Not-Call request note kar liya hai aur dobara contact nahi karenge."
        )
        return _response_dict(sess, current_stage="done", status="stopped_dnc", awaiting=False, message=msg)

    # 2. Safety hazard ALWAYS escalates immediately
    if text:
        hazard = detect_safety_hazard(text)
        if hazard:
            sess.urgency_flag = True
            sess.requires_human_review = True
            sess.escalation_reason = hazard
            sess.stage = "escalated"
            msg = (
                f"Safety Alert: Please stop using the appliance and turn off the power or gas supply only if safe. "
                f"{hazard} I am escalating this to a human specialist immediately."
            )
            return _response_dict(
                sess,
                current_stage="human_escalation",
                status="escalated_human",
                awaiting=False,
                message=msg,
            )

    # 3. Empty message / initial greeting
    if not text or (sess.stage == "greeting" and _GREETING_RE.search(text)):
        sess.stage = "greeting"
        if sess.language == "hindi":
            msg = "नमस्ते! मैं शमी वॉइस एआई असिस्टेंट हूँ। बताइए, आज मैं आपकी क्या मदद कर सकती हूँ?"
        elif sess.language == "hinglish":
            msg = "Namaste! Main Shramii Voice AI hoon. Bataiye, aaj main aapki kya madad karoon?"
        else:
            msg = "Hello! I'm Shramii Voice AI. How can I help you today?"
        return _response_dict(sess, current_stage="greeting", status="awaiting_input", awaiting=True, message=msg)

    # 4. Extract appliance / problem on ANY turn (supports changing appliance/problem midway!)
    new_appliance = extract_appliance_type(text)
    new_problem, vague_problem = extract_appliance_problem(text)

    if new_appliance and new_appliance != sess.appliance_type:
        # Customer switched appliances — reset old problem & confirmation cleanly
        sess.appliance_type = new_appliance
        sess.appliance_problem = new_problem
        sess.ambiguous_problem = vague_problem if not new_problem else None
        sess.issue_confirmed = False
        sess.booking_consented = False
        sess.address_area = None
        sess.address_landmark = None
        sess.preferred_date = None
        sess.preferred_time_slot = None
    else:
        if new_problem and new_problem != sess.appliance_problem:
            sess.appliance_problem = new_problem
            sess.ambiguous_problem = None
            if sess.stage not in ("greeting", "clarify_issue"):
                sess.issue_confirmed = False
        elif vague_problem and not sess.appliance_problem:
            sess.ambiguous_problem = vague_problem

    # 5. FAQ / Pricing / Warranty questions are answered anytime without forcing booking
    if _match_faq(text):
        answer, needs_esc, rag_dump = _answer_faq_with_context(
            sess, text, rag_service=rag_service, db_session=db_session
        )
        if needs_esc:
            sess.requires_human_review = True
            sess.escalation_reason = (rag_dump or {}).get("reason") or "Information unavailable in knowledge base."
            return _response_dict(
                sess,
                current_stage="human_escalation",
                status="escalated_human",
                awaiting=False,
                message=answer,
                rag_result=rag_dump,
            )
        return _response_dict(
            sess,
            current_stage=sess.stage,
            status="awaiting_input",
            awaiting=True,
            message=answer,
            rag_result=rag_dump,
        )

    # 6. Explicit issue confirmation step
    if sess.stage == "confirm_issue" and not new_appliance and not new_problem:
        if _YES_RE.search(text):
            sess.issue_confirmed = True
            sess.stage = "ask_booking"
            return _response_dict(
                sess,
                current_stage="ask_booking",
                status="awaiting_input",
                awaiting=True,
                message=_ask_booking_prompt(sess.language),
            )
        if _NO_RE.search(text):
            sess.appliance_problem = None
            sess.issue_confirmed = False
            sess.stage = "clarify_issue"
            msg = (
                "Got it — could you please tell me which appliance has the issue and what exact problem you're noticing?"
                if sess.language == "english"
                else "Samajh gaya — kripya bataiye kis appliance mein kya exact problem aa rahi hai?"
            )
            return _response_dict(sess, current_stage="clarify_issue", status="awaiting_input", awaiting=True, message=msg)

    # 7. Explicit booking consent step
    if sess.stage == "ask_booking" and not new_appliance and not new_problem:
        if _YES_RE.search(text) or _BOOKING_REQUEST_RE.search(text):
            sess.booking_consented = True
            sess.stage = "collecting_details"
            _field, prompt = _next_detail_prompt(sess)
            return _response_dict(
                sess,
                current_stage="detail",
                status="awaiting_input",
                awaiting=True,
                message=prompt,
            )
        if _NO_RE.search(text):
            sess.booking_consented = False
            sess.stage = "declined"
            msg = (
                "No problem! I won't start a booking. Let me know if you have any questions about pricing, warranty, or service timings."
                if sess.language == "english"
                else "Koi baat nahi! Main booking start nahi kar raha hoon. Agar pricing, warranty, ya timing ka koi sawal ho toh pooch sakte hain."
            )
            return _response_dict(sess, current_stage="greeting", status="awaiting_input", awaiting=True, message=msg)

    # 8. Step-by-step detail collection (ONLY after booking consent!)
    if sess.stage == "collecting_details" and sess.booking_consented:
        from app.schemas.detail import DetailField

        last_df = DetailField.ADDRESS_AREA if sess.last_asked_field == "address_area" else (
            DetailField.ADDRESS_LANDMARK if sess.last_asked_field == "address_landmark" else None
        )
        area = extract_address_area(text, last_asked_field=last_df)
        landmark = extract_address_landmark(text)
        pref_date, _vague_date = extract_preferred_date(text, reference_date=ref_date)
        slot, _vague_slot = extract_preferred_time_slot(text)

        if area:
            if sess.address_area and area.lower() not in sess.address_area.lower():
                sess.address_area = f"{area}, {sess.address_area}"
            elif not sess.address_area:
                sess.address_area = area
        if landmark:
            sess.address_landmark = landmark
        if pref_date:
            sess.preferred_date = pref_date
        if slot:
            sess.preferred_time_slot = slot

        field_name, next_prompt = _next_detail_prompt(sess)
        if field_name is not None:
            return _response_dict(
                sess,
                current_stage="detail",
                status="awaiting_input",
                awaiting=True,
                message=next_prompt,
            )

        # All details collected — present honest summary (never fabricate a fake DB booking!)
        sess.stage = "completed"
        summary_msg = (
            f"Thanks! I have collected your {sess.appliance_type} ({sess.appliance_problem}) repair request "
            f"for {sess.address_area} (landmark: {sess.address_landmark}) on {sess.preferred_date.isoformat()} "
            f"during {sess.preferred_time_slot}. Our team can now confirm technician assignment."
        )
        return _response_dict(
            sess,
            current_stage="done",
            status="completed",
            awaiting=False,
            message=summary_msg,
            decision_result={
                "decision": "intake_ready",
                "scheduled_date": sess.preferred_date.isoformat(),
                "requested_slot": sess.preferred_time_slot,
                "reason": "All repair request details collected from customer; awaiting technician assignment.",
            },
        )

    # 9. Fresh appliance/problem confirmation or clarification
    if sess.appliance_type and sess.appliance_problem and not sess.issue_confirmed:
        sess.stage = "confirm_issue"
        return _response_dict(
            sess,
            current_stage="confirm_issue",
            status="awaiting_input",
            awaiting=True,
            message=_confirm_issue_prompt(sess.appliance_type, sess.appliance_problem, sess.language),
        )

    if sess.appliance_type and not sess.appliance_problem:
        sess.stage = "clarify_issue"
        return _response_dict(
            sess,
            current_stage="clarify_issue",
            status="awaiting_input",
            awaiting=True,
            message=_problem_clarification_question(sess.appliance_type, sess.language),
        )

    if sess.appliance_problem and not sess.appliance_type:
        sess.stage = "clarify_issue"
        msg = (
            f"I understand you're facing a {sess.appliance_problem.lower()} issue. Which appliance is this for?"
            if sess.language == "english"
            else f"Samajh gaya, {sess.appliance_problem.lower()} issue hai. Yeh kis appliance ke liye hai?"
        )
        return _response_dict(sess, current_stage="clarify_issue", status="awaiting_input", awaiting=True, message=msg)

    # 10. Friendly open-ended fallback
    msg = (
        "How can I help you today? You can tell me about an appliance issue, or ask about pricing, warranty, or service timings."
        if sess.language == "english"
        else "Main aapki kya madad karoon? Aap apni appliance problem bata sakte hain, ya pricing, warranty, ya timing ke baare mein pooch sakte hain."
    )
    return _response_dict(sess, current_stage="greeting", status="awaiting_input", awaiting=True, message=msg)
