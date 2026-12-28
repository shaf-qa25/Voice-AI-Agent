"""Pure, deterministic multi-turn conversation service for the v2 Detail Agent."""

from datetime import date, datetime, timezone

from app.schemas.calling import BookingContext, CustomerContext, MessageReference
from app.schemas.common import Language
from app.schemas.detail import (
    CollectedApplianceDetails,
    DetailField,
    DetailHandoffPayload,
    DetailState,
    DetailStatus,
    DetailTurnResult,
    FieldConfidenceSource,
)
from app.services.detail_extractor import extract_detail_observations

_ORDERED_FIELDS: tuple[DetailField, ...] = (
    DetailField.APPLIANCE_TYPE,
    DetailField.APPLIANCE_PROBLEM,
    DetailField.ADDRESS_AREA,
    DetailField.ADDRESS_LANDMARK,
    DetailField.PREFERRED_DATE,
    DetailField.PREFERRED_TIME_SLOT,
)

_SAFETY_ADVICE: dict[Language, str] = {
    "english": (
        "Safety Alert: Please stop using the appliance immediately and switch off the power "
        "(or gas valve) only if it is safe to do so. I am escalating this to a human specialist right away."
    ),
    "hinglish": (
        "Safety Alert: Kripya appliance ka use turant band kar dein aur safe ho to power plug "
        "(ya gas valve) band kar dein. Main isse turant human specialist ko escalate kar raha hoon."
    ),
    "hindi": (
        "सुरक्षा चेतावनी: कृपया उपकरण का उपयोग तुरंत बंद कर दें और सुरक्षित हो तो बिजली का प्लग "
        "(या गैस वाल्व) बंद कर दें। मैं इस मामले को तुरंत हमारे विशेषज्ञ को भेज रहा हूँ।"
    ),
}

_QUESTIONS: dict[str, dict[Language, str]] = {
    "appliance_type": {
        "english": "Which appliance needs repair?",
        "hinglish": "Kaunsa appliance repair karwana hai?",
        "hindi": "किस उपकरण की मरम्मत करवानी है?",
    },
    "appliance_problem": {
        "english": "What specific problem or symptom are you noticing with the appliance?",
        "hinglish": "Appliance mein exact kya problem ya symptom aa raha hai?",
        "hindi": "उपकरण में क्या समस्या या लक्षण आ रहे हैं?",
    },
    "area_and_landmark": {
        "english": "Could you share your area/address and a nearby landmark?",
        "hinglish": "Kripya apna area/address aur paas ka landmark bata dein.",
        "hindi": "कृपया अपना एरिया/पता और पास का लैंडमार्क बताएँ।",
    },
    "address_area": {
        "english": "Which area or locality is the service address in?",
        "hinglish": "Service address kis area mein hai?",
        "hindi": "सर्विस का पता किस एरिया में है?",
    },
    "address_landmark": {
        "english": "Could you share a nearby landmark to help the technician locate you?",
        "hinglish": "Kripya paas ka koi landmark bata dein.",
        "hindi": "कृपया पास का कोई लैंडमार्क बताएँ।",
    },
    "preferred_date": {
        "english": "Which date would you prefer for the visit (e.g., today, tomorrow, or YYYY-MM-DD)?",
        "hinglish": "Visit ke liye kaunsi date theek rahegi (aaj, kal, parso, ya YYYY-MM-DD)?",
        "hindi": "विज़िट के लिए कौन सी तारीख ठीक रहेगी (आज, कल, परसों या YYYY-MM-DD)?",
    },
    "preferred_time_slot": {
        "english": (
            "Which preferred time slot works best: 09:00-11:00, 11:00-13:00, "
            "14:00-16:00, or 16:00-18:00? I will check availability once confirmed."
        ),
        "hinglish": (
            "Kaunsa time slot theek rahega: 09:00-11:00, 11:00-13:00, "
            "14:00-16:00, ya 16:00-18:00? Confirm hone par main availability check karunga."
        ),
        "hindi": (
            "कौन सा समय स्लॉट ठीक रहेगा: 09:00-11:00, 11:00-13:00, "
            "14:00-16:00, या 16:00-18:00? पुष्टि होने पर मैं उपलब्धता जाँचूँगा।"
        ),
    },
}


def _compute_missing_fields(
    details: CollectedApplianceDetails,
    refused_fields: list[DetailField],
) -> list[DetailField]:
    missing: list[DetailField] = []
    for field in _ORDERED_FIELDS:
        if field == DetailField.ADDRESS_LANDMARK and field in refused_fields:
            continue
        if getattr(details, field.value) is None:
            missing.append(field)
    return missing


def _problem_clarification_question(
    appliance_type: str | None,
    language: Language,
) -> str:
    """Build a natural, appliance-aware symptom clarification prompt."""
    examples: dict[str, dict[Language, str]] = {
        "AC": {
            "hinglish": "AC mein exactly kya problem aa rahi hai? Thandi hawa nahi aa rahi, paani leak ho raha hai, ya koi aur issue hai?",
            "english": "What exact issue are you noticing with your AC — not cooling, water leaking, unusual noise, or something else?",
            "hindi": "एसी में ठीक क्या समस्या आ रही है? ठंडी हवा नहीं आ रही, पानी लीक हो रहा है, या कोई और दिक्कत है?",
        },
        "Washing Machine": {
            "hinglish": "Washing machine mein exactly kya problem aa rahi hai? Spin nahi kar rahi, paani drain nahi ho raha, ya koi aur issue hai?",
            "english": "What exact issue are you noticing with your washing machine — not spinning, not draining, loud noise, or something else?",
            "hindi": "वॉशिंग मशीन में ठीक क्या समस्या आ रही है? स्पिन नहीं हो रही, पानी नहीं निकल रहा, या कोई और दिक्कत है?",
        },
    }
    if appliance_type in examples:
        return examples[appliance_type][language]

    label = appliance_type or ("appliance" if language != "hindi" else "उपकरण")
    if language == "english":
        return f"What exact problem or symptom are you noticing with your {label}?"
    if language == "hindi":
        return f"{label} में ठीक क्या समस्या या लक्षण आ रहे हैं?"
    return f"{label} mein exactly kya problem aa rahi hai? Thoda detail mein bata dein."


def _select_next_question(
    missing_fields: list[DetailField],
    language: Language,
    *,
    details: CollectedApplianceDetails | None = None,
    ambiguous_candidates: dict[DetailField, str] | None = None,
) -> tuple[DetailField | None, str | None]:
    if not missing_fields:
        return None, None

    # Always resolve appliance_type and appliance_problem before asking for address/landmark.
    if DetailField.APPLIANCE_TYPE in missing_fields:
        return DetailField.APPLIANCE_TYPE, _QUESTIONS["appliance_type"][language]

    if DetailField.APPLIANCE_PROBLEM in missing_fields:
        if ambiguous_candidates and DetailField.APPLIANCE_PROBLEM in ambiguous_candidates:
            return (
                DetailField.APPLIANCE_PROBLEM,
                _problem_clarification_question(
                    details.appliance_type if details else None,
                    language,
                ),
            )
        return DetailField.APPLIANCE_PROBLEM, _QUESTIONS["appliance_problem"][language]

    if (
        DetailField.ADDRESS_AREA in missing_fields
        and DetailField.ADDRESS_LANDMARK in missing_fields
    ):
        return (
            DetailField.ADDRESS_AREA,
            _QUESTIONS["area_and_landmark"][language],
        )

    target = missing_fields[0]
    return target, _QUESTIONS[target.value][language]


class DetailService:
    """Pure, immutable multi-turn detail collection service (no DB/LLM/LangGraph)."""

    def create_initial_state(
        self,
        *,
        call_id: str,
        customer: CustomerContext,
        booking: BookingContext,
        existing_appliance_type: str | None = None,
        max_turns: int = 5,
    ) -> DetailState:
        """Initialize ``DetailState``, pre-filling ``appliance_type`` when available."""
        clean_appliance = (
            existing_appliance_type.strip()
            if isinstance(existing_appliance_type, str) and existing_appliance_type.strip()
            else None
        )
        details = CollectedApplianceDetails(appliance_type=clean_appliance)
        sources: dict[DetailField, FieldConfidenceSource] = {}
        if clean_appliance is not None:
            sources[DetailField.APPLIANCE_TYPE] = FieldConfidenceSource.EXISTING_BOOKING

        missing = _compute_missing_fields(details, [])
        return DetailState(
            call_id=call_id,
            customer=customer,
            booking=booking,
            details=details,
            field_sources=sources,
            missing_fields=missing,
            status=DetailStatus.COLLECTING,
            max_turns=max_turns,
        )

    def process_turn(
        self,
        state: DetailState,
        customer_message: str,
        *,
        reference_date: date,
        message_id: str | None = None,
        timestamp: datetime | None = None,
    ) -> DetailTurnResult:
        """Process one customer message against ``state`` without mutating input state."""
        now = timestamp or datetime.now(timezone.utc)
        language = state.customer.preferred_language
        turn_number = state.turn_count + 1

        history = list(state.conversation_history)
        raw_text = customer_message or ""
        history.append(
            MessageReference(
                message_id=message_id,
                role="customer",
                content=raw_text if raw_text.strip() else "[empty message]",
                language=language,
                timestamp=now,
            )
        )

        # 1. Safety detection ALWAYS runs first
        observations, refused_now, safety_reason = extract_detail_observations(
            raw_text,
            turn_number=turn_number,
            reference_date=reference_date,
            last_asked_field=state.last_asked_field,
        )
        if safety_reason is not None:
            advice = _SAFETY_ADVICE[language]
            history.append(
                MessageReference(
                    role="agent",
                    content=advice,
                    language=language,
                    timestamp=now,
                )
            )
            updated_state = state.model_copy(
                update={
                    "urgency_flag": True,
                    "urgency_reason": safety_reason,
                    "human_escalation_required": True,
                    "escalation_reason": safety_reason,
                    "status": DetailStatus.ESCALATED_URGENT,
                    "turn_count": turn_number,
                    "conversation_history": history,
                    "updated_at": now,
                }
            )
            return DetailTurnResult(
                state=updated_state,
                status=DetailStatus.ESCALATED_URGENT,
                next_question=advice,
                urgency_flag=True,
                human_escalation_required=True,
                escalation_reason=safety_reason,
                ready_for_decision=False,
                handoff_payload=None,
            )

        # 2. Merge explicit refusals (without erasing already-known values unless missing)
        refused_fields = list(state.refused_fields)
        for field in refused_now:
            if field not in refused_fields:
                refused_fields.append(field)

        # 3. Merge confirmed observations (supports corrections) and ambiguous candidates
        details_dict = state.details.model_dump()
        field_sources = dict(state.field_sources)
        ambiguous = dict(state.ambiguous_candidates)
        extracted_updates: dict[DetailField, str] = {}

        for obs in observations:
            if obs.is_ambiguous:
                ambiguous[obs.field] = obs.value
                continue

            if obs.field == DetailField.PREFERRED_DATE:
                parsed_value: object = date.fromisoformat(obs.value)
            elif obs.field == DetailField.ADDRESS_AREA and details_dict.get("address_area"):
                existing_area = str(details_dict["address_area"]).strip()
                incoming_area = obs.value.strip()
                if incoming_area.lower() in existing_area.lower():
                    parsed_value = existing_area
                elif existing_area.lower() in incoming_area.lower():
                    parsed_value = incoming_area
                else:
                    # Preserve previously captured city/locality while adding more specific address text
                    parsed_value = f"{incoming_area}, {existing_area}"
            else:
                parsed_value = obs.value

            details_dict[obs.field.value] = parsed_value
            field_sources[obs.field] = obs.source
            ambiguous.pop(obs.field, None)
            if obs.field in refused_fields:
                refused_fields.remove(obs.field)
            extracted_updates[obs.field] = obs.value

        updated_details = CollectedApplianceDetails(**details_dict)

        # 4. Escalate if customer refused address_area and no area is available
        if (
            DetailField.ADDRESS_AREA in refused_fields
            and updated_details.address_area is None
        ):
            reason = "Customer refused to provide the service address/area required for dispatch."
            agent_msg = (
                "Without the service area, I will connect you with a human coordinator to assist further."
                if language == "english"
                else "Area ke bina main isse human coordinator ko escalate kar raha hoon."
            )
            history.append(
                MessageReference(role="agent", content=agent_msg, language=language, timestamp=now)
            )
            missing = _compute_missing_fields(updated_details, refused_fields)
            updated_state = state.model_copy(
                update={
                    "details": updated_details,
                    "field_sources": field_sources,
                    "ambiguous_candidates": ambiguous,
                    "refused_fields": refused_fields,
                    "missing_fields": missing,
                    "human_escalation_required": True,
                    "escalation_reason": reason,
                    "status": DetailStatus.ESCALATED_REFUSAL,
                    "turn_count": turn_number,
                    "conversation_history": history,
                    "updated_at": now,
                }
            )
            return DetailTurnResult(
                state=updated_state,
                status=DetailStatus.ESCALATED_REFUSAL,
                next_question=agent_msg,
                extracted_updates=extracted_updates,
                human_escalation_required=True,
                escalation_reason=reason,
                ready_for_decision=False,
                handoff_payload=None,
            )

        # 5. Recompute missing fields and check handoff readiness
        missing_fields = _compute_missing_fields(updated_details, refused_fields)
        if not missing_fields:
            handoff = DetailHandoffPayload(
                call_id=state.call_id,
                visit_id=state.booking.booking_id,
                customer_id=state.customer.customer_id,
                language=language,
                details=updated_details,
                field_sources=field_sources,
                refused_fields=refused_fields,
                urgency_flag=False,
                collected_at=now,
            )
            updated_state = state.model_copy(
                update={
                    "details": updated_details,
                    "field_sources": field_sources,
                    "ambiguous_candidates": ambiguous,
                    "refused_fields": refused_fields,
                    "missing_fields": [],
                    "status": DetailStatus.READY_FOR_DECISION,
                    "turn_count": turn_number,
                    "last_asked_field": None,
                    "conversation_history": history,
                    "updated_at": now,
                }
            )
            return DetailTurnResult(
                state=updated_state,
                status=DetailStatus.READY_FOR_DECISION,
                next_question=None,
                extracted_updates=extracted_updates,
                ready_for_decision=True,
                handoff_payload=handoff,
            )

        # 6. Escalate when max_turns reached with missing mandatory information
        if turn_number >= state.max_turns:
            missing_names = ", ".join(f.value for f in missing_fields)
            reason = (
                f"Reached maximum detail-collection turns ({turn_number}/{state.max_turns}) "
                f"with missing fields: {missing_names}."
            )
            agent_msg = (
                "I will connect you with a human coordinator to collect the remaining details."
                if language == "english"
                else "Baaki details ke liye main isse human coordinator ko escalate kar raha hoon."
            )
            history.append(
                MessageReference(role="agent", content=agent_msg, language=language, timestamp=now)
            )
            updated_state = state.model_copy(
                update={
                    "details": updated_details,
                    "field_sources": field_sources,
                    "ambiguous_candidates": ambiguous,
                    "refused_fields": refused_fields,
                    "missing_fields": missing_fields,
                    "human_escalation_required": True,
                    "escalation_reason": reason,
                    "status": DetailStatus.INCOMPLETE_MAX_TURNS,
                    "turn_count": turn_number,
                    "conversation_history": history,
                    "updated_at": now,
                }
            )
            return DetailTurnResult(
                state=updated_state,
                status=DetailStatus.INCOMPLETE_MAX_TURNS,
                next_question=agent_msg,
                extracted_updates=extracted_updates,
                human_escalation_required=True,
                escalation_reason=reason,
                ready_for_decision=False,
                handoff_payload=None,
            )

        # 7. Ask one focused follow-up question for missing/ambiguous details
        last_asked, next_question = _select_next_question(
            missing_fields,
            language,
            details=updated_details,
            ambiguous_candidates=ambiguous,
        )
        status = (
            DetailStatus.AWAITING_CLARIFICATION
            if ambiguous
            else DetailStatus.COLLECTING
        )
        if next_question is not None:
            history.append(
                MessageReference(
                    role="agent",
                    content=next_question,
                    language=language,
                    timestamp=now,
                )
            )

        updated_state = state.model_copy(
            update={
                "details": updated_details,
                "field_sources": field_sources,
                "ambiguous_candidates": ambiguous,
                "refused_fields": refused_fields,
                "missing_fields": missing_fields,
                "status": status,
                "turn_count": turn_number,
                "last_asked_field": last_asked,
                "conversation_history": history,
                "updated_at": now,
            }
        )
        return DetailTurnResult(
            state=updated_state,
            status=status,
            next_question=next_question,
            extracted_updates=extracted_updates,
            ready_for_decision=False,
            handoff_payload=None,
        )
