"""Fresh conversational intake flow with PostgreSQL + MongoDB persistence and B3 handoff.

Handles natural open-ended customer conversations (no pre-seeded mock bookings):
  greeting -> appliance/problem extraction -> explicit issue confirmation
           -> explicit booking consent -> step-by-step detail collection
              (area -> landmark -> real phone -> date -> time slot)
           -> idempotent PostgreSQL Customer + Visit creation
           -> existing DecisionMemoryService scheduling handoff

Preserves safety escalation, DNC priority, grounded RAG FAQs, restart recovery
from MongoDB, consistent human-escalation logging across all 3 Mongo collections,
and mid-conversation appliance/problem switching.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
import logging
import re
import threading
from typing import Any

from app.rag.service import RAGService
from app.schemas.detail import (
    CollectedApplianceDetails,
    DetailField,
    DetailHandoffPayload,
    FieldConfidenceSource,
)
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

logger = logging.getLogger("shramii.services.intake_flow")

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

_PHONE_EXTRACT_RE = re.compile(r"(?:\+?91[\s-]?)?([6-9]\d{9})\b")


def extract_indian_phone(text: str) -> str | None:
    """Extract a real 10-digit Indian mobile number normalized to +91XXXXXXXXXX."""
    digits_cleaned = re.sub(r"[\s\-()]+", "", text or "")
    # Match explicit 10-digit Indian mobile starting 6-9, with optional +91/91 prefix
    m = re.search(r"(?:\+?91)?([6-9]\d{9})(?!\d)", digits_cleaned)
    if m:
        return f"+91{m.group(1)}"
    m2 = _PHONE_EXTRACT_RE.search(text or "")
    if m2:
        return f"+91{m2.group(1)}"
    return None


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
    customer_phone: str | None = None
    preferred_date: date | None = None
    preferred_time_slot: str | None = None
    last_asked_field: str | None = None
    detail_turns: int = 0
    turn_number: int = 0
    customer_id: int | None = None
    visit_id: int | None = None
    dnc_requested: bool = False
    urgency_flag: bool = False
    requires_human_review: bool = False
    escalation_reason: str | None = None
    last_decision_result: dict[str, Any] | None = None
    last_message_id: str | None = None
    last_response: dict[str, Any] | None = None
    history: list[dict[str, str]] = field(default_factory=list)

    def extracted_summary(self) -> dict[str, Any]:
        return {
            "appliance_type": self.appliance_type,
            "appliance_problem": self.appliance_problem,
            "issue_confirmed": self.issue_confirmed,
            "booking_consented": self.booking_consented,
            "address_area": self.address_area,
            "address_landmark": self.address_landmark,
            "customer_phone": self.customer_phone,
            "preferred_date": self.preferred_date.isoformat() if self.preferred_date else None,
            "preferred_time_slot": self.preferred_time_slot,
        }


class IntakeSessionManager:
    """Thread-safe in-memory session cache backed by MongoDB restart recovery."""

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


def _rehydrate_from_mongo(sess: IntakeSession, mongo_service: Any | None) -> bool:
    """Restore IntakeSession state from MongoDB when cache is cold (e.g. after restart)."""
    if mongo_service is None or sess.turn_number > 0:
        return False
    getter = getattr(mongo_service, "get_latest_intake_snapshot", None)
    if getter is None:
        return False
    snap = getter(sess.session_id)
    if not isinstance(snap, dict):
        return False

    details = snap.get("details") or {}
    sess.stage = snap.get("intake_stage") or sess.stage
    sess.language = snap.get("language") or sess.language
    sess.appliance_type = details.get("appliance_type")
    sess.appliance_problem = details.get("appliance_problem")
    sess.issue_confirmed = bool(details.get("issue_confirmed", False))
    sess.booking_consented = bool(details.get("booking_consented", False))
    sess.address_area = details.get("address_area")
    sess.address_landmark = details.get("address_landmark")
    sess.customer_phone = details.get("customer_phone")
    raw_date = details.get("preferred_date")
    if isinstance(raw_date, str) and raw_date:
        try:
            sess.preferred_date = date.fromisoformat(raw_date)
        except ValueError:
            sess.preferred_date = None
    sess.preferred_time_slot = details.get("preferred_time_slot")
    sess.last_asked_field = snap.get("last_asked_field")
    sess.detail_turns = int(snap.get("detail_turns") or 0)
    sess.turn_number = int(snap.get("turn_number") or 0)
    sess.customer_id = snap.get("customer_id")
    sess.visit_id = snap.get("visit_id")
    sess.dnc_requested = bool(snap.get("dnc_requested", False))
    sess.urgency_flag = bool(snap.get("urgency_flag", False))
    sess.requires_human_review = bool(snap.get("requires_human_review", False))
    sess.escalation_reason = snap.get("escalation_reason")
    sess.last_decision_result = snap.get("decision_result")
    sess.history = list(snap.get("conversation_history") or [])
    return True


def _persist_turn(
    sess: IntakeSession,
    *,
    user_text: str,
    agent_text: str,
    current_stage: str,
    status: str,
    message_id: str | None,
    detected_intent: str | None,
    rag_result: dict[str, Any] | None,
    decision_result: dict[str, Any] | None,
    mongo_service: Any | None,
    warnings: list[str],
) -> None:
    """Idempotently persist transcript, extracted snapshot, and escalation log in MongoDB."""
    if mongo_service is None:
        return

    now = datetime.now(timezone.utc)
    base_msg_id = (message_id or f"{sess.session_id}-intake-t{sess.turn_number}").strip()
    is_escalated = bool(sess.requires_human_review or status == "escalated_human")
    final_outcome = "escalated_human" if is_escalated else ("do_not_call" if sess.dnc_requested else status)

    if user_text:
        res_u = mongo_service.append_call_message(
            call_id=sess.session_id,
            message_id=f"{base_msg_id}-customer",
            visit_id=sess.visit_id,
            customer_id=sess.customer_id,
            role="customer",
            content=user_text,
            timestamp=now,
            language=sess.language,
            detected_intent=detected_intent,
            final_outcome=final_outcome,
            requires_human_review=is_escalated,
            metadata={"intake_stage": sess.stage, "turn_number": sess.turn_number},
        )
        if res_u is None:
            warnings.append("Customer transcript could not be persisted to MongoDB.")

    if agent_text:
        res_a = mongo_service.append_call_message(
            call_id=sess.session_id,
            message_id=f"{base_msg_id}-agent",
            visit_id=sess.visit_id,
            customer_id=sess.customer_id,
            role="agent",
            content=agent_text,
            timestamp=now,
            language=sess.language,
            detected_intent=detected_intent,
            final_outcome=final_outcome,
            requires_human_review=is_escalated,
            metadata={"intake_stage": sess.stage, "turn_number": sess.turn_number},
        )
        if res_a is None:
            warnings.append("Agent transcript could not be persisted to MongoDB.")

    snapshot_payload: dict[str, Any] = {
        "intake_stage": sess.stage,
        "current_stage": current_stage,
        "status": status,
        "language": sess.language,
        "details": sess.extracted_summary(),
        "last_asked_field": sess.last_asked_field,
        "detail_turns": sess.detail_turns,
        "dnc_requested": sess.dnc_requested,
        "urgency_flag": sess.urgency_flag,
        "requires_human_review": sess.requires_human_review,
        "human_escalation_required": is_escalated,
        "escalation_reason": sess.escalation_reason,
        "ready_for_decision": bool(decision_result is not None),
        "decision_result": decision_result,
        "rag_result": rag_result,
        "conversation_history": sess.history[-30:],
    }
    res_s = mongo_service.save_detail_snapshot(
        call_id=sess.session_id,
        snapshot_id=f"{sess.session_id}-intake-t{sess.turn_number}",
        visit_id=sess.visit_id,
        customer_id=sess.customer_id,
        turn_number=sess.turn_number,
        payload=snapshot_payload,
        agent_name="fresh_intake_v2",
        timestamp=now,
    )
    if res_s is None:
        warnings.append("Extracted details snapshot could not be persisted to MongoDB.")

    # Persist consistent escalation entry in agent_decision_logs when DecisionMemoryService didn't already log it
    if is_escalated and decision_result is None:
        dec_type = "urgent_escalation" if sess.urgency_flag else "human_review"
        mongo_service.save_decision_log(
            call_id=sess.session_id,
            decision_id=f"{sess.session_id}-esc-t{sess.turn_number}",
            visit_id=sess.visit_id,
            customer_id=sess.customer_id,
            payload={
                "decision": dec_type,
                "outcome": "escalated_human",
                "requires_human_review": True,
                "urgency_flag": sess.urgency_flag,
                "reason": sess.escalation_reason or "Escalated to human coordinator.",
                "appliance_type": sess.appliance_type,
                "source": "fresh_intake_v2",
            },
            agent_name="fresh_intake_v2",
            timestamp=now,
        )


def _response_dict(
    sess: IntakeSession,
    *,
    current_stage: str,
    status: str,
    awaiting: bool,
    message: str,
    rag_result: dict[str, Any] | None = None,
    decision_result: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "session_id": sess.session_id,
        "visit_id": sess.visit_id,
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
            "customer_id": sess.customer_id,
            "rag_result": rag_result,
        },
        "decision_result": decision_result,
        "warnings": list(warnings or []),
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


def _next_detail_prompt(sess: IntakeSession, *, require_phone: bool) -> tuple[str | None, str]:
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

    if require_phone and not sess.customer_phone:
        sess.last_asked_field = "customer_phone"
        if lang == "hindi":
            return "customer_phone", "टेक्नीशियन कोऑर्डिनेशन के लिए कृपया अपना 10 अंकों का मोबाइल नंबर बता दें।"
        if lang == "hinglish":
            return "customer_phone", "Technician coordination ke liye kripya apna 10-digit mobile number bata dein."
        return "customer_phone", "Could you share your 10-digit mobile number so our technician can contact you?"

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


def _finalize_and_schedule(
    sess: IntakeSession,
    *,
    postgres_service: Any | None,
    decision_memory: Any | None,
    warnings: list[str],
) -> tuple[str, str, bool, str, dict[str, Any] | None]:
    """Create real Customer + Visit in PostgreSQL and hand off to DecisionMemoryService."""
    if postgres_service is None or decision_memory is None:
        sess.stage = "completed"
        summary_msg = (
            f"Thanks! I have collected your {sess.appliance_type} ({sess.appliance_problem}) repair request "
            f"for {sess.address_area} (landmark: {sess.address_landmark}) on {sess.preferred_date.isoformat()} "
            f"during {sess.preferred_time_slot}. Our team can now confirm technician assignment."
        )
        return (
            "done",
            "completed",
            False,
            summary_msg,
            {
                "decision": "intake_ready",
                "scheduled_date": sess.preferred_date.isoformat(),
                "requested_slot": sess.preferred_time_slot,
                "reason": "All repair request details collected from customer; awaiting technician assignment.",
            },
        )

    try:
        booking = postgres_service.get_or_create_fresh_intake_booking(
            phone=sess.customer_phone,
            address=sess.address_area,
            landmark=sess.address_landmark,
            language=sess.language,
            appliance_type=sess.appliance_type,
            issue_description=sess.appliance_problem,
            scheduled_date=sess.preferred_date,
            time_slot=sess.preferred_time_slot,
            existing_visit_id=sess.visit_id,
            priority="urgent" if sess.urgency_flag else "normal",
        )
        sess.customer_id = int(booking["customer_id"])
        sess.visit_id = int(booking["visit_id"])

        handoff = DetailHandoffPayload(
            call_id=sess.session_id,
            visit_id=sess.visit_id,
            customer_id=sess.customer_id,
            language=sess.language if sess.language in ("english", "hindi", "hinglish") else "hinglish",
            details=CollectedApplianceDetails(
                appliance_type=sess.appliance_type,
                appliance_problem=sess.appliance_problem,
                address_area=sess.address_area,
                address_landmark=sess.address_landmark,
                preferred_date=sess.preferred_date,
                preferred_time_slot=sess.preferred_time_slot,
            ),
            field_sources={
                DetailField.APPLIANCE_TYPE: FieldConfidenceSource.EXPLICIT_CUSTOMER,
                DetailField.APPLIANCE_PROBLEM: FieldConfidenceSource.EXPLICIT_CUSTOMER,
                DetailField.ADDRESS_AREA: FieldConfidenceSource.EXPLICIT_CUSTOMER,
                DetailField.ADDRESS_LANDMARK: FieldConfidenceSource.EXPLICIT_CUSTOMER,
                DetailField.PREFERRED_DATE: FieldConfidenceSource.EXPLICIT_CUSTOMER,
                DetailField.PREFERRED_TIME_SLOT: FieldConfidenceSource.EXPLICIT_CUSTOMER,
            },
            urgency_flag=sess.urgency_flag,
        )

        dec_persisted = decision_memory.decide_and_persist_visit(
            call_id=sess.session_id,
            visit_id=sess.visit_id,
            detail_handoff=handoff,
            decision_id=f"{sess.session_id}-dec-v{sess.visit_id}",
        )
        dec = dec_persisted.decision
        dec_dump = dec.model_dump(mode="json")
        dec_dump["schedule_id"] = dec_persisted.schedule_id
        dec_dump["waitlist_entry_id"] = dec_persisted.waitlist_entry_id
        dec_dump["postgres_persisted"] = dec_persisted.postgres_persisted
        dec_dump["mongo_persisted"] = dec_persisted.mongo_persisted
        warnings.extend(dec_persisted.warnings)

        sess.last_decision_result = dec_dump
        sess.stage = "completed"

        if dec.decision.value == "schedule":
            msg = (
                f"Your {sess.appliance_type} repair visit (Visit #{sess.visit_id}) is confirmed for "
                f"{dec.scheduled_date.isoformat()} during {dec.assigned_slot}. "
                f"Technician {dec.technician_name} has been assigned."
            )
            return "done", "completed", False, msg, dec_dump
        if dec.decision.value == "waitlist":
            alts = ", ".join(a.time_slot for a in dec.suggested_alternatives)
            alt_text = f" Available alternatives: {alts}." if alts else ""
            msg = (
                f"Your requested slot ({sess.preferred_time_slot} on {sess.preferred_date.isoformat()}) is full. "
                f"Visit #{sess.visit_id} has been added to the waitlist at position {dec.waitlist_position}.{alt_text}"
            )
            return "done", "completed", False, msg, dec_dump

        if dec.requires_human_review:
            sess.requires_human_review = True
            sess.escalation_reason = dec.reason
            return "human_escalation", "escalated_human", False, dec.reason, dec_dump

        return "done", "completed", False, dec.reason, dec_dump

    except Exception as exc:
        logger.error("Fresh intake scheduling persistence failed (%s).", type(exc).__name__)
        sess.requires_human_review = True
        sess.escalation_reason = f"Unable to finalize booking in database ({type(exc).__name__})."
        sess.stage = "escalated"
        warnings.append(sess.escalation_reason)
        msg = (
            "I collected your details, but I could not confirm the booking in our scheduling system right now. "
            "I have flagged this for a human coordinator to complete."
        )
        return "human_escalation", "escalated_human", False, msg, None


def run_intake_turn(
    sess: IntakeSession,
    *,
    raw_message: str | None,
    message_id: str | None = None,
    reference_date: date | None = None,
    max_detail_turns: int = 5,
    rag_service: RAGService | None = None,
    db_session: Any | None = None,
    postgres_service: Any | None = None,
    mongo_service: Any | None = None,
    decision_memory: Any | None = None,
) -> dict[str, Any]:
    """Process one conversational intake turn with optional DB/Mongo persistence & B3 handoff."""
    ref_date = reference_date or date.today()
    text = (raw_message or "").strip()
    warnings: list[str] = []

    # 0. Restart recovery from MongoDB when cache is cold
    _rehydrate_from_mongo(sess, mongo_service)

    # Idempotency: exact duplicate message_id returns previous response without re-running
    if message_id and sess.last_message_id == message_id and sess.last_response is not None:
        return dict(sess.last_response)

    sess.turn_number += 1

    def _finish(
        *,
        current_stage: str,
        status: str,
        awaiting: bool,
        message: str,
        detected_intent: str | None = None,
        rag_result: dict[str, Any] | None = None,
        decision_result: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        sess.history.append({"role": "agent", "content": message})
        _persist_turn(
            sess,
            user_text=text,
            agent_text=message,
            current_stage=current_stage,
            status=status,
            message_id=message_id,
            detected_intent=detected_intent,
            rag_result=rag_result,
            decision_result=decision_result,
            mongo_service=mongo_service,
            warnings=warnings,
        )
        resp = _response_dict(
            sess,
            current_stage=current_stage,
            status=status,
            awaiting=awaiting,
            message=message,
            rag_result=rag_result,
            decision_result=decision_result,
            warnings=warnings,
        )
        if message_id:
            sess.last_message_id = message_id
            sess.last_response = resp
        return resp

    if sess.dnc_requested:
        return _finish(
            current_stage="done",
            status="stopped_dnc",
            awaiting=False,
            message="You are on our Do-Not-Call list. We will not contact you again.",
            detected_intent="do_not_call",
        )

    if text:
        sess.language = _detect_language(text, sess.language)
        sess.history.append({"role": "user", "content": text})

    # 1. DNC ALWAYS wins
    if text and _match_dnc(text):
        sess.dnc_requested = True
        sess.stage = "stopped_dnc"
        if postgres_service is not None and sess.customer_phone:
            try:
                postgres_service.mark_customer_dnc_by_phone(sess.customer_phone)
            except Exception as exc:
                logger.warning("Could not mark DNC in PostgreSQL (%s).", type(exc).__name__)
        msg = (
            "Understood. We have noted your Do-Not-Call request and will not contact you again."
            if sess.language == "english"
            else "Samajh gaya. Humne aapka Do-Not-Call request note kar liya hai aur dobara contact nahi karenge."
        )
        return _finish(current_stage="done", status="stopped_dnc", awaiting=False, message=msg, detected_intent="do_not_call")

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
            return _finish(
                current_stage="human_escalation",
                status="escalated_human",
                awaiting=False,
                message=msg,
                detected_intent="safety_hazard",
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
        return _finish(current_stage="greeting", status="awaiting_input", awaiting=True, message=msg, detected_intent="greeting")

    # 4. Extract appliance / problem on ANY turn (supports switching appliance/problem midway)
    new_appliance = extract_appliance_type(text)
    new_problem, vague_problem = extract_appliance_problem(text)

    if new_appliance and new_appliance != sess.appliance_type:
        sess.appliance_type = new_appliance
        sess.appliance_problem = new_problem
        sess.ambiguous_problem = vague_problem if not new_problem else None
        sess.issue_confirmed = False
        sess.booking_consented = False
        sess.address_area = None
        sess.address_landmark = None
        sess.preferred_date = None
        sess.preferred_time_slot = None
        sess.detail_turns = 0
    else:
        if new_problem and new_problem != sess.appliance_problem:
            sess.appliance_problem = new_problem
            sess.ambiguous_problem = None
            if sess.stage not in ("greeting", "clarify_issue"):
                sess.issue_confirmed = False
        elif vague_problem and not sess.appliance_problem:
            sess.ambiguous_problem = vague_problem

    # 5. FAQ / Pricing / Warranty questions answered anytime without forcing booking
    if _match_faq(text):
        answer, needs_esc, rag_dump = _answer_faq_with_context(
            sess, text, rag_service=rag_service, db_session=db_session
        )
        if needs_esc:
            sess.requires_human_review = True
            sess.escalation_reason = (rag_dump or {}).get("reason") or "Information unavailable in knowledge base."
            sess.stage = "escalated"
            return _finish(
                current_stage="human_escalation",
                status="escalated_human",
                awaiting=False,
                message=answer,
                detected_intent="faq_question",
                rag_result=rag_dump,
            )
        return _finish(
            current_stage=sess.stage,
            status="awaiting_input",
            awaiting=True,
            message=answer,
            detected_intent="faq_question",
            rag_result=rag_dump,
        )

    # 6. Explicit issue confirmation step
    if sess.stage == "confirm_issue" and not new_appliance and not new_problem:
        if _YES_RE.search(text):
            sess.issue_confirmed = True
            sess.stage = "ask_booking"
            return _finish(
                current_stage="ask_booking",
                status="awaiting_input",
                awaiting=True,
                message=_ask_booking_prompt(sess.language),
                detected_intent="confirm_issue",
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
            return _finish(current_stage="clarify_issue", status="awaiting_input", awaiting=True, message=msg, detected_intent="reject_issue")

    require_phone = postgres_service is not None

    # 7. Explicit booking consent step
    if sess.stage == "ask_booking" and not new_appliance and not new_problem:
        if _YES_RE.search(text) or _BOOKING_REQUEST_RE.search(text):
            sess.booking_consented = True
            sess.stage = "collecting_details"
            sess.detail_turns = 0
            _field, prompt = _next_detail_prompt(sess, require_phone=require_phone)
            return _finish(
                current_stage="detail",
                status="awaiting_input",
                awaiting=True,
                message=prompt,
                detected_intent="booking_consent",
            )
        if _NO_RE.search(text):
            sess.booking_consented = False
            sess.stage = "declined"
            msg = (
                "No problem! I won't start a booking. Let me know if you have any questions about pricing, warranty, or service timings."
                if sess.language == "english"
                else "Koi baat nahi! Main booking start nahi kar raha hoon. Agar pricing, warranty, ya timing ka koi sawal ho toh pooch sakte hain."
            )
            return _finish(current_stage="greeting", status="awaiting_input", awaiting=True, message=msg, detected_intent="decline_booking")

    # 8. Step-by-step detail collection (ONLY after booking consent!)
    if sess.stage == "collecting_details" and sess.booking_consented:
        sess.detail_turns += 1
        last_df = (
            DetailField.ADDRESS_AREA
            if sess.last_asked_field == "address_area"
            else (DetailField.ADDRESS_LANDMARK if sess.last_asked_field == "address_landmark" else None)
        )
        phone = extract_indian_phone(text)
        area = extract_address_area(text, last_asked_field=last_df) if not (sess.last_asked_field == "customer_phone" and phone) else None
        landmark = extract_address_landmark(text)
        pref_date, _vague_date = extract_preferred_date(text, reference_date=ref_date)
        slot, _vague_slot = extract_preferred_time_slot(text)

        if phone:
            sess.customer_phone = phone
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

        field_name, next_prompt = _next_detail_prompt(sess, require_phone=require_phone)
        if field_name is not None:
            if sess.detail_turns >= max_detail_turns:
                missing = [
                    name
                    for name, val in (
                        ("address_area", sess.address_area),
                        ("address_landmark", sess.address_landmark),
                        ("customer_phone", sess.customer_phone if require_phone else "ok"),
                        ("preferred_date", sess.preferred_date),
                        ("preferred_time_slot", sess.preferred_time_slot),
                    )
                    if not val
                ]
                sess.requires_human_review = True
                sess.escalation_reason = (
                    f"Reached maximum detail-collection turns ({sess.detail_turns}/{max_detail_turns}) "
                    f"with missing fields: {', '.join(missing)}."
                )
                sess.stage = "escalated"
                msg = (
                    f"I'm escalating your request to a human coordinator because some details are still missing: "
                    f"{', '.join(missing)}."
                )
                return _finish(
                    current_stage="human_escalation",
                    status="escalated_human",
                    awaiting=False,
                    message=msg,
                    detected_intent="max_detail_turns",
                )
            return _finish(
                current_stage="detail",
                status="awaiting_input",
                awaiting=True,
                message=next_prompt,
                detected_intent="collect_details",
            )

        # All details collected — persist in PostgreSQL + hand off to DecisionMemoryService!
        stage_out, status_out, awaiting_out, msg_out, dec_out = _finalize_and_schedule(
            sess,
            postgres_service=postgres_service,
            decision_memory=decision_memory,
            warnings=warnings,
        )
        return _finish(
            current_stage=stage_out,
            status=status_out,
            awaiting=awaiting_out,
            message=msg_out,
            detected_intent="finalize_booking",
            decision_result=dec_out,
        )

    # 9. Fresh appliance/problem confirmation or clarification
    if sess.appliance_type and sess.appliance_problem and not sess.issue_confirmed:
        sess.stage = "confirm_issue"
        return _finish(
            current_stage="confirm_issue",
            status="awaiting_input",
            awaiting=True,
            message=_confirm_issue_prompt(sess.appliance_type, sess.appliance_problem, sess.language),
            detected_intent="appliance_issue",
        )

    if sess.appliance_type and not sess.appliance_problem:
        sess.stage = "clarify_issue"
        return _finish(
            current_stage="clarify_issue",
            status="awaiting_input",
            awaiting=True,
            message=_problem_clarification_question(sess.appliance_type, sess.language),
            detected_intent="vague_issue",
        )

    if sess.appliance_problem and not sess.appliance_type:
        sess.stage = "clarify_issue"
        msg = (
            f"I understand you're facing a {sess.appliance_problem.lower()} issue. Which appliance is this for?"
            if sess.language == "english"
            else f"Samajh gaya, {sess.appliance_problem.lower()} issue hai. Yeh kis appliance ke liye hai?"
        )
        return _finish(
            current_stage="clarify_issue",
            status="awaiting_input",
            awaiting=True,
            message=msg,
            detected_intent="missing_appliance",
        )

    # 10. Friendly open-ended fallback
    msg = (
        "How can I help you today? You can tell me about an appliance issue, or ask about pricing, warranty, or service timings."
        if sess.language == "english"
        else "Main aapki kya madad karoon? Aap apni appliance problem bata sakte hain, ya pricing, warranty, ya timing ke baare mein pooch sakte hain."
    )
    return _finish(
        current_stage="greeting",
        status="awaiting_input",
        awaiting=True,
        message=msg,
        detected_intent="open_fallback",
    )
