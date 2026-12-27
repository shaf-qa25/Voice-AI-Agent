import re
from datetime import datetime, timezone
from typing import Any

from langchain_core.exceptions import OutputParserException
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.agents.prompts import DETAIL_EXTRACTION_SYSTEM_PROMPT, DETAIL_EXTRACTION_USER_TEMPLATE
from app.config import get_settings
from app.db.models import Customer, Visit
from app.db.mongo import get_extracted_details_collection
from app.schemas.detail import (
    VALID_TIME_SLOTS,
    DetailAgentResult,
    DetailExtractionInput,
    ExtractedApplianceDetails,
)

# High-recall safety net across English, Hindi, and Hinglish
SAFETY_HAZARD_PATTERNS = re.compile(
    r"("
    r"burning smell|burnt smell|smell of burning|burning odor|fire|flame|smoke|smoking|"
    r"spark|sparking|sparks|short circuit|electric shock|shocking|electrocut|"
    r"gas leak|gas leakage|leaking gas|gas smell|"
    r"jalne ki|jal raha|jal rahi|dhuan|dhua|chingari|current lag|jhatka|"
    r"जलने की|धुआं|धुआँ|चिंगारी|करंट|गैस लीक|आग"
    r")",
    re.IGNORECASE,
)

# Explicit time expressions (e.g., "2 pm", "11:00", "2 baje", "14:00-16:00", "9-11", "11 se 1")
EXPLICIT_TIME_PATTERN = re.compile(
    r"(\b\d{1,2}\s*:\s*\d{2}\b|\b\d{1,2}\s*(am|pm|baje|बजे)\b|\b\d{1,2}\s*(-|to|se|से)\s*\d{1,2}\b)",
    re.IGNORECASE,
)

# Vague/ambiguous time phrasing
VAGUE_TIME_PATTERNS = re.compile(
    r"\b("
    r"sometime|after lunch|maybe|anytime|whenever|later|not sure|"
    r"kabhi bhi|dekh lete|dekhte hain|lunch ke baad|dopahar ke baad|shaam ko|sham ko|subah"
    r")\b",
    re.IGNORECASE,
)

LANDMARK_STOPWORDS = {
    "near", "the", "and", "for", "from", "with", "that", "this", "opposite",
    "next", "behind", "above", "beside", "road", "lane", "street", "flat",
    "house", "block", "sector", "floor", "ke", "ka", "ki", "paas", "samne",
    "peeche", "pass", "mein", "par", "hai",
}

APPLIANCE_ALIASES: dict[str, tuple[str, ...]] = {
    "AC": ("ac", "a.c", "air conditioner", "cooling", "split ac", "window ac", "एसी"),
    "Washing Machine": ("washing machine", "washer", "spin", "wash", "वॉशिंग मशीन", "वाशिंग मशीन"),
    "Refrigerator": ("refrigerator", "fridge", "freezer", "फ्रिज", "रेफ्रिजरेटर"),
    "Microwave": ("microwave", "oven", "turntable", "माइक्रोवेव"),
    "RO Water Purifier": ("ro", "water purifier", "purifier", "filter", "आरो", "प्यूरीफायर"),
    "Geyser": ("geyser", "water heater", "heater", "गीजर", "गीज़र"),
    "Dishwasher": ("dishwasher", "dish washer", "डिशवॉशर"),
}

SAFETY_ADVICE_BY_LANGUAGE: dict[str, str] = {
    "english": (
        "Safety Alert: Please stop using the appliance immediately and disconnect the power supply "
        "(or gas valve) ONLY if it is safe to do so. I am escalating this to a human specialist right away."
    ),
    "hinglish": (
        "Safety Alert: Kripya appliance ka use turant band kar dein aur agar safe ho to power plug "
        "(ya gas valve) band kar dein. Main isse turant hamare human specialist ko escalate kar raha hoon."
    ),
    "hindi": (
        "सुरक्षा चेतावनी: कृपया उपकरण का उपयोग तुरंत बंद कर दें और यदि सुरक्षित हो तो बिजली का प्लग "
        "(या गैस वाल्व) बंद कर दें। मैं इस मामले को तुरंत हमारे विशेषज्ञ को भेज रहा हूँ।"
    ),
}

EMPTY_MESSAGE_PROMPT: dict[str, str] = {
    "english": "I could not catch that. Please share your appliance problem, nearby landmark, and preferred time slot.",
    "hinglish": "Aapki baat clear nahi aayi. Kripya appliance ki problem, paas ka landmark, aur preferred time slot batayein.",
    "hindi": "आपकी बात स्पष्ट नहीं मिली। कृपया उपकरण की समस्या, पास का लैंडमार्क और पसंदीदा समय बताएँ।",
}


class DetailAgent:
    """Agent 2: Multilingual (EN/HI/Hinglish) structured extraction with safety & ambiguity handling."""

    def __init__(
        self,
        structured_llm: Runnable[Any, ExtractedApplianceDetails] | None = None,
        persist_mongo: bool = True,
    ) -> None:
        self._structured_llm = structured_llm
        self.persist_mongo = persist_mongo
        self._prompt = ChatPromptTemplate.from_messages(
            [
                ("system", DETAIL_EXTRACTION_SYSTEM_PROMPT),
                ("human", DETAIL_EXTRACTION_USER_TEMPLATE),
            ]
        )

    def _get_structured_llm(self) -> Runnable[Any, ExtractedApplianceDetails]:
        if self._structured_llm is not None:
            return self._structured_llm

        settings = get_settings()
        if not settings.google_api_key:
            raise RuntimeError("GOOGLE_API_KEY is not configured in environment/.env")

        llm = ChatGoogleGenerativeAI(
            model=settings.gemini_model,
            google_api_key=settings.google_api_key,
            temperature=0,
        )
        self._structured_llm = llm.with_structured_output(ExtractedApplianceDetails)
        return self._structured_llm

    @staticmethod
    def detect_safety_hazard(message: str) -> bool:
        return bool(SAFETY_HAZARD_PATTERNS.search(message))

    @staticmethod
    def _is_canonical_slot(slot: str | None) -> bool:
        return bool(slot and slot.strip() in VALID_TIME_SLOTS)

    @staticmethod
    def _has_explicit_time(message: str) -> bool:
        return bool(EXPLICIT_TIME_PATTERN.search(message))

    @staticmethod
    def _has_vague_time(message: str) -> bool:
        return bool(VAGUE_TIME_PATTERNS.search(message))

    @staticmethod
    def _is_landmark_grounded(landmark: str, message: str, existing_landmark: str | None) -> bool:
        """Ensure an extracted landmark is supported by the customer message or existing DB record."""
        tokens = [
            tok.lower()
            for tok in re.findall(r"[\w\u0900-\u097F]+", landmark)
            if len(tok) >= 3 and tok.lower() not in LANDMARK_STOPWORDS
        ]
        if not tokens:
            return False
        haystack = f"{message} {existing_landmark or ''}".lower()
        return any(tok in haystack for tok in tokens)

    @staticmethod
    def _is_appliance_grounded(appliance_type: str, message: str, existing_appliance: str) -> bool:
        """Ensure an extracted appliance type is supported by the message or existing visit record."""
        cand = appliance_type.strip().lower()
        if cand == existing_appliance.strip().lower():
            return True
        msg_lower = message.lower()
        if cand in msg_lower:
            return True
        for canonical, aliases in APPLIANCE_ALIASES.items():
            if canonical.lower() == cand and any(a in msg_lower for a in aliases):
                return True
        return False

    def _validate_and_ground(
        self,
        extracted: ExtractedApplianceDetails,
        message: str,
        visit: Visit,
        customer: Customer,
        language: str,
    ) -> ExtractedApplianceDetails:
        """Post-LLM anti-hallucination guardrail: strip fabricated fields and recompute completeness."""
        appliance_type = extracted.appliance_type
        if appliance_type and not self._is_appliance_grounded(appliance_type, message, visit.appliance_type):
            appliance_type = None

        address_landmark = extracted.address_landmark
        if address_landmark and not self._is_landmark_grounded(address_landmark, message, customer.landmark):
            address_landmark = None

        preferred_time_slot = extracted.preferred_time_slot
        is_ambiguous = extracted.is_ambiguous
        clarification_question = extracted.clarification_question

        has_explicit = self._has_explicit_time(message)
        has_vague = self._has_vague_time(message)

        # Vague time with no explicit hour/slot must never be silently filled
        if has_vague and not has_explicit:
            preferred_time_slot = None
            is_ambiguous = True
            if not clarification_question:
                clarification_question = (
                    "Would 14:00-16:00 (2–4 PM) or 16:00-18:00 (4–6 PM) work better?"
                    if language == "english"
                    else "Kya 14:00-16:00 (2–4 PM) ya 16:00-18:00 (4–6 PM) slot theek rahega?"
                )
        elif preferred_time_slot is not None:
            # Slot must be canonical AND grounded by an explicit time expression in message
            if not self._is_canonical_slot(preferred_time_slot) or not has_explicit:
                preferred_time_slot = None
                is_ambiguous = True

        # Recompute is_complete deterministically so it can never be prematurely True
        is_complete = bool(
            extracted.appliance_problem
            and extracted.appliance_problem.strip()
            and address_landmark
            and preferred_time_slot
            and not is_ambiguous
            and not extracted.urgency_flag
        )

        # Ask for missing landmark if everything else is present and non-urgent
        if not is_complete and not clarification_question and not extracted.urgency_flag:
            if not address_landmark:
                clarification_question = (
                    "Could you please share a nearby address landmark?"
                    if language == "english"
                    else "Kripya apna nearest address landmark bata dein."
                )
            elif not preferred_time_slot:
                clarification_question = (
                    "Which time slot works best: 09:00-11:00, 11:00-13:00, 14:00-16:00, or 16:00-18:00?"
                )

        return extracted.model_copy(
            update={
                "appliance_type": appliance_type,
                "address_landmark": address_landmark,
                "preferred_time_slot": preferred_time_slot,
                "is_ambiguous": is_ambiguous,
                "is_complete": is_complete,
                "clarification_question": clarification_question,
            }
        )

    def _apply_safety_override(
        self,
        extracted: ExtractedApplianceDetails,
        message: str,
        language: str,
    ) -> tuple[ExtractedApplianceDetails, bool]:
        """Guarantee urgent safety flags even if the LLM misses them."""
        if not (extracted.urgency_flag or self.detect_safety_hazard(message)):
            return extracted, False

        advice = SAFETY_ADVICE_BY_LANGUAGE.get(language, SAFETY_ADVICE_BY_LANGUAGE["english"])
        updated = extracted.model_copy(
            update={
                "urgency_flag": True,
                "human_escalation_required": True,
                "is_complete": False,
                "clarification_question": extracted.clarification_question or advice,
            }
        )
        return updated, True

    def _save_to_mongo(
        self,
        *,
        visit_id: int,
        customer_id: int,
        language: str,
        customer_message: str,
        extracted: ExtractedApplianceDetails,
        extraction_source: str,
        error_message: str | None,
        now: datetime,
    ) -> str | None:
        if not self.persist_mongo:
            return None

        doc = {
            "visit_id": visit_id,
            "customer_id": customer_id,
            "agent_name": "detail_agent",
            "language": language,
            "customer_message": customer_message,
            "extracted": extracted.model_dump(),
            "extraction_source": extraction_source,
            "error_message": error_message,
            "created_at": now,
        }
        result = get_extracted_details_collection().insert_one(doc)
        return str(result.inserted_id)

    def _persist_to_postgres(
        self,
        session: Session,
        visit: Visit,
        customer: Customer,
        extracted: ExtractedApplianceDetails,
    ) -> list[str]:
        """Update valid fields only — never overwrite existing valid data with null/uncertain values."""
        updated_fields: list[str] = []

        if extracted.appliance_type and extracted.appliance_type.strip():
            visit.appliance_type = extracted.appliance_type.strip()
            updated_fields.append("visits.appliance_type")

        if extracted.appliance_problem and extracted.appliance_problem.strip():
            visit.issue_description = extracted.appliance_problem.strip()
            updated_fields.append("visits.issue_description")

        if (
            extracted.preferred_time_slot
            and not extracted.is_ambiguous
            and self._is_canonical_slot(extracted.preferred_time_slot)
        ):
            visit.time_slot = extracted.preferred_time_slot.strip()
            updated_fields.append("visits.time_slot")

        if extracted.address_landmark and extracted.address_landmark.strip():
            customer.landmark = extracted.address_landmark.strip()
            updated_fields.append("customers.landmark")

        if extracted.urgency_flag:
            visit.priority = "urgent"
            updated_fields.append("visits.priority")
            if extracted.human_escalation_required:
                visit.status = "escalated"
                updated_fields.append("visits.status")

        if updated_fields:
            session.commit()
            session.refresh(visit)
            session.refresh(customer)

        return updated_fields

    def _run_llm(
        self,
        *,
        language: str,
        customer_message: str,
        visit: Visit,
        customer: Customer,
    ) -> ExtractedApplianceDetails:
        chain = self._prompt | self._get_structured_llm()
        return chain.invoke(
            {
                "language": language,
                "customer_message": customer_message,
                "existing_appliance": visit.appliance_type,
                "existing_issue": visit.issue_description or "Not provided",
                "existing_landmark": customer.landmark or "Not provided",
                "existing_slot": visit.time_slot,
            }
        )

    async def _arun_llm(
        self,
        *,
        language: str,
        customer_message: str,
        visit: Visit,
        customer: Customer,
    ) -> ExtractedApplianceDetails:
        chain = self._prompt | self._get_structured_llm()
        return await chain.ainvoke(
            {
                "language": language,
                "customer_message": customer_message,
                "existing_appliance": visit.appliance_type,
                "existing_issue": visit.issue_description or "Not provided",
                "existing_landmark": customer.landmark or "Not provided",
                "existing_slot": visit.time_slot,
            }
        )

    def _finalize(
        self,
        *,
        session: Session,
        visit: Visit,
        customer: Customer,
        language: str,
        message: str,
        extracted: ExtractedApplianceDetails,
        extraction_source: str,
        error_message: str | None,
        now: datetime,
    ) -> DetailAgentResult:
        updated_fields = self._persist_to_postgres(session, visit, customer, extracted)
        mongo_id = self._save_to_mongo(
            visit_id=visit.id,
            customer_id=customer.id,
            language=language,
            customer_message=message,
            extracted=extracted,
            extraction_source=extraction_source,
            error_message=error_message,
            now=now,
        )
        return DetailAgentResult(
            visit_id=visit.id,
            customer_id=customer.id,
            extracted=extracted,
            extraction_source=extraction_source,  # type: ignore[arg-type]
            persisted_to_postgres=bool(updated_fields),
            updated_postgres_fields=updated_fields,
            mongo_extraction_id=mongo_id,
            error_message=error_message,
            timestamp=now,
        )

    def _handle_llm_failure(
        self,
        *,
        message: str,
        language: str,
        error: Exception,
    ) -> tuple[ExtractedApplianceDetails, str, str]:
        """Never crash or invent details on API/rate-limit/key errors; still enforce safety override."""
        error_msg = f"{type(error).__name__}: {error}"
        if self.detect_safety_hazard(message):
            fallback = ExtractedApplianceDetails(
                appliance_problem="Potential appliance safety hazard reported (LLM unavailable).",
                is_complete=False,
                is_ambiguous=False,
                urgency_flag=True,
                human_escalation_required=True,
                clarification_question=SAFETY_ADVICE_BY_LANGUAGE.get(language, SAFETY_ADVICE_BY_LANGUAGE["english"]),
            )
            return fallback, "safety_override", error_msg

        fallback = ExtractedApplianceDetails(
            is_complete=False,
            is_ambiguous=True,
            urgency_flag=False,
            human_escalation_required=True,
            clarification_question=EMPTY_MESSAGE_PROMPT.get(language, EMPTY_MESSAGE_PROMPT["english"]),
        )
        return fallback, "validation_fallback", error_msg

    def extract_details(self, session: Session, data: DetailExtractionInput) -> DetailAgentResult:
        visit = session.get(Visit, data.visit_id)
        if not visit:
            raise ValueError(f"Visit with id={data.visit_id} not found")
        customer = session.get(Customer, visit.customer_id)
        if not customer:
            raise ValueError(f"Customer with id={visit.customer_id} not found")

        now = datetime.now(timezone.utc)
        language = data.preferred_language or customer.preferred_language
        message = (data.customer_message or "").strip()

        if not message:
            empty = ExtractedApplianceDetails(
                is_complete=False,
                is_ambiguous=True,
                clarification_question=EMPTY_MESSAGE_PROMPT.get(language, EMPTY_MESSAGE_PROMPT["english"]),
            )
            return self._finalize(
                session=session,
                visit=visit,
                customer=customer,
                language=language,
                message=message,
                extracted=empty,
                extraction_source="validation_fallback",
                error_message="Empty customer message",
                now=now,
            )

        try:
            extracted = self._run_llm(
                language=language,
                customer_message=message,
                visit=visit,
                customer=customer,
            )
            extracted = self._validate_and_ground(extracted, message, visit, customer, language)
            extracted, overridden = self._apply_safety_override(extracted, message, language)
            source = "safety_override" if overridden else "gemini"
            return self._finalize(
                session=session,
                visit=visit,
                customer=customer,
                language=language,
                message=message,
                extracted=extracted,
                extraction_source=source,
                error_message=None,
                now=now,
            )
        except (RuntimeError, OutputParserException, ValidationError, Exception) as exc:
            fallback, source, err_msg = self._handle_llm_failure(message=message, language=language, error=exc)
            return self._finalize(
                session=session,
                visit=visit,
                customer=customer,
                language=language,
                message=message,
                extracted=fallback,
                extraction_source=source,
                error_message=err_msg,
                now=now,
            )

    async def aextract_details(self, session: Session, data: DetailExtractionInput) -> DetailAgentResult:
        """Async-compatible entry point for FastAPI / LangGraph async execution."""
        visit = session.get(Visit, data.visit_id)
        if not visit:
            raise ValueError(f"Visit with id={data.visit_id} not found")
        customer = session.get(Customer, visit.customer_id)
        if not customer:
            raise ValueError(f"Customer with id={visit.customer_id} not found")

        now = datetime.now(timezone.utc)
        language = data.preferred_language or customer.preferred_language
        message = (data.customer_message or "").strip()

        if not message:
            empty = ExtractedApplianceDetails(
                is_complete=False,
                is_ambiguous=True,
                clarification_question=EMPTY_MESSAGE_PROMPT.get(language, EMPTY_MESSAGE_PROMPT["english"]),
            )
            return self._finalize(
                session=session,
                visit=visit,
                customer=customer,
                language=language,
                message=message,
                extracted=empty,
                extraction_source="validation_fallback",
                error_message="Empty customer message",
                now=now,
            )

        try:
            extracted = await self._arun_llm(
                language=language,
                customer_message=message,
                visit=visit,
                customer=customer,
            )
            extracted = self._validate_and_ground(extracted, message, visit, customer, language)
            extracted, overridden = self._apply_safety_override(extracted, message, language)
            source = "safety_override" if overridden else "gemini"
            return self._finalize(
                session=session,
                visit=visit,
                customer=customer,
                language=language,
                message=message,
                extracted=extracted,
                extraction_source=source,
                error_message=None,
                now=now,
            )
        except (RuntimeError, OutputParserException, ValidationError, Exception) as exc:
            fallback, source, err_msg = self._handle_llm_failure(message=message, language=language, error=exc)
            return self._finalize(
                session=session,
                visit=visit,
                customer=customer,
                language=language,
                message=message,
                extracted=fallback,
                extraction_source=source,
                error_message=err_msg,
                now=now,
            )
