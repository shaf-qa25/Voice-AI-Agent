"""Common typed enums, pagination models, and shared response contracts."""

from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")

Language = Literal["english", "hindi", "hinglish"]
VisitStatus = Literal[
    "scheduled",
    "confirmed",
    "cancelled",
    "rescheduled",
    "no_answer",
    "escalated",
    "do_not_call",
]
Priority = Literal["normal", "urgent"]
WaitingStatus = Literal["waiting", "assigned", "declined"]
ScheduleStatus = Literal["assigned", "escalated", "cancelled"]
AssignmentSource = Literal["initial", "rescheduled", "waiting_list"]


class PaginationParams(BaseModel):
    """Validated pagination bounds for list endpoints."""

    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class PaginatedResponse(BaseModel, Generic[T]):
    """Generic paginated list response."""

    items: list[T]
    total: int = Field(..., ge=0)
    limit: int = Field(..., ge=1)
    offset: int = Field(..., ge=0)


class ErrorResponse(BaseModel):
    """Standard API error envelope."""

    detail: str
