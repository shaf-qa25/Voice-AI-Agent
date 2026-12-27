import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import CallResponse, Customer, Visit
from app.db.mongo import get_call_transcripts_collection
from app.schemas.calling import CallSimulationInput, CallingAgentResult

MAX_CALL_ATTEMPTS = 3

OPT_OUT_PATTERNS = re.compile(
    r"\b("
    r"do not call|don't call|dont call|stop calling|never call|"
    r"remove my number|unsubscribe|dnc|"
    r"mat call|call mat|dobara call mat|phone mat karo|pareshan mat"
    r")\b",
    re.IGNORECASE,
)

NOT_HOME_OR_CANCEL_PATTERNS = re.compile(
    r"\b("
    r"not be home|won't be home|wont be home|not at home|not home|"
    r"out of town|away|nahi rahunga|nahi rahungi|ghar pe nahi|ghar par nahi|"
    r"bahar ja raha|bahar ja rahi|cancel|can't make it|cant make it"
    r")\b",
    re.IGNORECASE,
)

MENU_PROMPTS: dict[str, str] = {
    "english": (
        "Hello {name}, this is Shramii Home Appliance Repair regarding your {appliance} visit "
        "on {date} ({slot}). Press 1 to confirm, 2 to cancel, or 3 to reschedule."
    ),
    "hinglish": (
        "Namaste {name}, main Shramii Home Appliance Repair se bol raha hoon. "
        "Kal {date} ({slot}) aapke {appliance} ki service visit scheduled hai. "
        "Confirm karne ke liye 1, cancel ke liye 2, ya reschedule ke liye 3 dabayein."
    ),
    "hindi": (
        "नमस्ते {name}, मैं श्रमी होम अप्लायंस रिपेयर से बात कर रहा हूँ। "
        "कल {date} ({slot}) आपकी {appliance} की विज़िट निर्धारित है। "
        "कन्फ़र्म करने के लिए 1, रद्द करने के लिए 2, या रीशेड्यूल करने के लिए 3 दबाएँ।"
    ),
}


class CallingAgent:
    """Agent 1: Handles outbound IVR call simulation, retries, DNC opt-outs, and changed minds."""

    def __init__(self, max_attempts: int = MAX_CALL_ATTEMPTS, persist_mongo: bool = True) -> None:
        self.max_attempts = max_attempts
        self.persist_mongo = persist_mongo

    def build_menu_prompt(self, customer: Customer, visit: Visit) -> str:
        template = MENU_PROMPTS.get(customer.preferred_language, MENU_PROMPTS["hinglish"])
        return template.format(
            name=customer.name,
            appliance=visit.appliance_type,
            date=visit.scheduled_date.isoformat(),
            slot=visit.time_slot,
        )

    def _next_attempt_number(self, session: Session, visit_id: int) -> int:
        count = session.scalar(
            select(func.count()).select_from(CallResponse).where(CallResponse.visit_id == visit_id)
        )
        return int(count or 0) + 1

    def _was_previously_confirmed(self, session: Session, visit: Visit) -> bool:
        if visit.status == "confirmed":
            return True
        prior = session.scalar(
            select(CallResponse.id)
            .where(CallResponse.visit_id == visit.id, CallResponse.response_status == "confirmed")
            .limit(1)
        )
        return prior is not None

    def _save_transcript(self, payload: dict[str, Any]) -> str | None:
        if not self.persist_mongo:
            return None
        col = get_call_transcripts_collection()
        result = col.insert_one(payload)
        return str(result.inserted_id)

    def handle_call(self, session: Session, data: CallSimulationInput) -> CallingAgentResult:
        visit = session.get(Visit, data.visit_id)
        if not visit:
            raise ValueError(f"Visit with id={data.visit_id} not found")

        customer = session.get(Customer, visit.customer_id)
        if not customer:
            raise ValueError(f"Customer with id={visit.customer_id} not found")

        now = datetime.now(timezone.utc)
        attempt = data.attempt_number or self._next_attempt_number(session, visit.id)
        menu_prompt = self.build_menu_prompt(customer, visit)
        raw_text = (data.raw_message or "").strip()
        dtmf = data.dtmf_input.strip() if data.dtmf_input is not None else None

        # 1. Existing Do-Not-Call guard
        if customer.do_not_call:
            transcript_id = self._save_transcript(
                {
                    "visit_id": visit.id,
                    "customer_id": customer.id,
                    "agent_name": "calling_agent",
                    "attempt_number": attempt,
                    "dtmf_input": dtmf,
                    "raw_message": raw_text or None,
                    "response_status": "do_not_call",
                    "agent_reply": "Skipped outbound call because customer is marked Do Not Call.",
                    "created_at": now,
                }
            )
            return CallingAgentResult(
                visit_id=visit.id,
                customer_id=customer.id,
                customer_name=customer.name,
                attempt_number=attempt,
                dtmf_input=dtmf,
                response_status="do_not_call",
                visit_status=visit.status,
                agent_prompt="Customer is already on the Do-Not-Call list. No call placed.",
                do_not_call=True,
                next_action="stop_contact",
                transcript_id=transcript_id,
                timestamp=now,
            )

        previously_confirmed = self._was_previously_confirmed(session, visit)
        changed_mind = False
        slot_freed = False
        do_not_call = False

        # 2. Classify customer response (priority order: DNC > no_answer > changed_mind > DTMF)
        if raw_text and OPT_OUT_PATTERNS.search(raw_text):
            response_status = "do_not_call"
            visit.status = "do_not_call"
            customer.do_not_call = True
            do_not_call = True
            slot_freed = previously_confirmed
            next_action = "stop_contact"
            agent_reply = (
                "Understood. We have added your number to our Do-Not-Call list and will not contact you again."
            )
        elif data.no_answer or (dtmf in (None, "") and not raw_text):
            response_status = "no_answer"
            visit.status = "no_answer"
            if attempt >= self.max_attempts:
                visit.status = "escalated"
                next_action = "escalate_human"
                agent_reply = (
                    f"No answer after {attempt} attempts. Escalating this visit to a human coordinator."
                )
            else:
                next_action = "retry_call"
                agent_reply = (
                    f"No answer on attempt {attempt}/{self.max_attempts}. Scheduling another call attempt."
                )
        elif previously_confirmed and (dtmf == "2" or (raw_text and NOT_HOME_OR_CANCEL_PATTERNS.search(raw_text))):
            response_status = "changed_mind"
            visit.status = "cancelled"
            changed_mind = True
            slot_freed = True
            next_action = "reallocate_slot"
            agent_reply = (
                "Thanks for letting us know you will not be available. Your earlier confirmation is now "
                "cancelled and we will release this slot for the waiting list."
            )
        elif dtmf == "1":
            response_status = "confirmed"
            visit.status = "confirmed"
            next_action = "collect_details"
            agent_reply = (
                "Thank you for confirming your visit! Connecting you to collect appliance problem, "
                "address landmark, and preferred time slot."
            )
        elif dtmf == "2":
            response_status = "cancelled"
            visit.status = "cancelled"
            slot_freed = True
            next_action = "reallocate_slot"
            agent_reply = (
                "Your visit has been cancelled. We will offer this slot to a waiting-list customer."
            )
        elif dtmf == "3":
            response_status = "reschedule_requested"
            visit.status = "rescheduled"
            next_action = "collect_details"
            agent_reply = (
                "Sure, let us reschedule your visit. Please share your preferred time slot, "
                "appliance issue, and landmark."
            )
        else:
            # Invalid key press (e.g., pressing 7)
            response_status = "invalid_input"
            if attempt >= self.max_attempts:
                visit.status = "escalated"
                next_action = "escalate_human"
                agent_reply = (
                    f"Invalid input '{dtmf}' received {attempt} times. Escalating to a human coordinator."
                )
            else:
                next_action = "retry_call"
                agent_reply = (
                    f"Invalid option '{dtmf}'. Please press 1 to confirm, 2 to cancel, or 3 to reschedule."
                )

        # 3. Persist response to PostgreSQL
        record = CallResponse(
            visit_id=visit.id,
            customer_id=customer.id,
            attempt_number=attempt,
            dtmf_input=dtmf,
            response_status=response_status,
            raw_message=raw_text or None,
        )
        session.add(record)
        session.commit()
        session.refresh(record)
        session.refresh(visit)

        # 4. Persist structured transcript to MongoDB Atlas
        transcript_id = self._save_transcript(
            {
                "visit_id": visit.id,
                "customer_id": customer.id,
                "customer_name": customer.name,
                "agent_name": "calling_agent",
                "language": customer.preferred_language,
                "attempt_number": attempt,
                "menu_prompt": menu_prompt,
                "dtmf_input": dtmf,
                "raw_message": raw_text or None,
                "response_status": response_status,
                "visit_status_after": visit.status,
                "changed_mind": changed_mind,
                "do_not_call": do_not_call,
                "slot_freed": slot_freed,
                "next_action": next_action,
                "agent_reply": agent_reply,
                "call_response_id": record.id,
                "created_at": now,
            }
        )

        return CallingAgentResult(
            visit_id=visit.id,
            customer_id=customer.id,
            customer_name=customer.name,
            attempt_number=attempt,
            dtmf_input=dtmf,
            response_status=response_status,
            visit_status=visit.status,
            agent_prompt=agent_reply,
            changed_mind=changed_mind,
            do_not_call=do_not_call,
            slot_freed=slot_freed,
            next_action=next_action,
            call_response_id=record.id,
            transcript_id=transcript_id,
            timestamp=now,
        )
