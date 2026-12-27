from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

VALID_TIME_SLOTS: tuple[str, ...] = (
    "09:00-11:00",
    "11:00-13:00",
    "14:00-16:00",
    "16:00-18:00",
)


class ExtractedApplianceDetails(BaseModel):
    """Structured extraction schema produced by Agent 2 (Detail Agent)."""

    appliance_type: str | None = Field(
        default=None,
        description="Normalized appliance name (e.g., AC, Washing Machine, Refrigerator, Microwave, RO Water Purifier, Geyser, Dishwasher). Null if not mentioned.",
    )
    appliance_problem: str | None = Field(
        default=None,
        description="Clear English summary of the reported appliance problem. Null if not mentioned.",
    )
    address_landmark: str | None = Field(
        default=None,
        description="Nearby landmark mentioned by the customer. Null if missing.",
    )
    preferred_time_slot: str | None = Field(
        default=None,
        description=(
            "Preferred time slot ONLY if unambiguous. Prefer canonical slots: "
            "'09:00-11:00', '11:00-13:00', '14:00-16:00', '16:00-18:00'. "
            "Set to null if vague (e.g., 'after lunch, maybe')."
        ),
    )
    is_complete: bool = Field(
        default=False,
        description="True ONLY when appliance_problem, address_landmark, and an unambiguous preferred_time_slot are all known.",
    )
    is_ambiguous: bool = Field(
        default=False,
        description="True when the time slot, problem, or address is vague/uncertain.",
    )
    urgency_flag: bool = Field(
        default=False,
        description="True for safety hazards: burning smell, smoke, sparks, electric shock, gas leak, or fire risk.",
    )
    clarification_question: str | None = Field(
        default=None,
        description="Helpful follow-up question in the customer's language when details are missing or ambiguous, or safety instructions if urgent.",
    )
    human_escalation_required: bool = Field(
        default=False,
        description="True when urgent safety risk or unresolvable ambiguity requires a human coordinator.",
    )


class DetailExtractionInput(BaseModel):
    """Input payload for Agent 2 (Detail Agent)."""

    visit_id: int = Field(..., gt=0)
    customer_message: str = Field(..., description="Free-text or transcribed speech in English, Hindi, or Hinglish")
    preferred_language: Literal["english", "hindi", "hinglish"] | None = Field(
        default=None,
        description="Optional override; otherwise uses customer.preferred_language from PostgreSQL",
    )


class DetailAgentResult(BaseModel):
    """Full outcome returned by DetailAgent after extraction and persistence."""

    visit_id: int
    customer_id: int
    extracted: ExtractedApplianceDetails
    extraction_source: Literal["gemini", "safety_override", "validation_fallback"]
    persisted_to_postgres: bool = False
    updated_postgres_fields: list[str] = Field(default_factory=list)
    mongo_extraction_id: str | None = None
    error_message: str | None = None
    timestamp: datetime
