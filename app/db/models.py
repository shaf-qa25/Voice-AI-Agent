from datetime import date, datetime
from pgvector.sqlalchemy import HALFVEC
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy 2.0 ORM models."""


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    phone: Mapped[str] = mapped_column(String(20), nullable=False, unique=True, index=True)
    address: Mapped[str] = mapped_column(Text, nullable=False)
    landmark: Mapped[str | None] = mapped_column(String(255), nullable=True)
    preferred_language: Mapped[str] = mapped_column(String(20), nullable=False, default="hinglish")
    do_not_call: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    visits: Mapped[list["Visit"]] = relationship(back_populates="customer")
    waiting_entries: Mapped[list["WaitingListEntry"]] = relationship(back_populates="customer")
    call_responses: Mapped[list["CallResponse"]] = relationship(back_populates="customer")

    __table_args__ = (
        CheckConstraint(
            "preferred_language IN ('english', 'hindi', 'hinglish')",
            name="ck_customer_language",
        ),
    )


class Technician(Base):
    __tablename__ = "technicians"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    phone: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)
    skills: Mapped[str] = mapped_column(String(255), nullable=False)
    available_slots: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    schedules: Mapped[list["FinalSchedule"]] = relationship(back_populates="technician")


class Visit(Base):
    __tablename__ = "visits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True)
    scheduled_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    time_slot: Mapped[str] = mapped_column(String(30), nullable=False)
    appliance_type: Mapped[str] = mapped_column(String(80), nullable=False)
    issue_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="scheduled", index=True)
    priority: Mapped[str] = mapped_column(String(20), nullable=False, default="normal")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    customer: Mapped["Customer"] = relationship(back_populates="visits")
    call_responses: Mapped[list["CallResponse"]] = relationship(back_populates="visit")
    final_schedule: Mapped["FinalSchedule | None"] = relationship(back_populates="visit", uselist=False)

    __table_args__ = (
        CheckConstraint(
            "status IN ('scheduled', 'confirmed', 'cancelled', 'rescheduled', 'no_answer', 'escalated', 'do_not_call')",
            name="ck_visit_status",
        ),
        CheckConstraint("priority IN ('normal', 'urgent')", name="ck_visit_priority"),
    )


class WaitingListEntry(Base):
    __tablename__ = "waiting_list"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True)
    appliance_type: Mapped[str] = mapped_column(String(80), nullable=False)
    issue_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    preferred_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    preferred_slot: Mapped[str] = mapped_column(String(30), nullable=False)
    priority: Mapped[str] = mapped_column(String(20), nullable=False, default="normal")
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="waiting", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    customer: Mapped["Customer"] = relationship(back_populates="waiting_entries")

    __table_args__ = (
        CheckConstraint("priority IN ('normal', 'urgent')", name="ck_waiting_priority"),
        CheckConstraint("status IN ('waiting', 'assigned', 'declined')", name="ck_waiting_status"),
    )


class CallResponse(Base):
    __tablename__ = "call_responses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    visit_id: Mapped[int] = mapped_column(ForeignKey("visits.id", ondelete="CASCADE"), nullable=False, index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    dtmf_input: Mapped[str | None] = mapped_column(String(10), nullable=True)
    response_status: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    raw_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    visit: Mapped["Visit"] = relationship(back_populates="call_responses")
    customer: Mapped["Customer"] = relationship(back_populates="call_responses")

    __table_args__ = (
        CheckConstraint(
            "response_status IN ("
            "'confirmed', 'cancelled', 'reschedule_requested', "
            "'invalid_input', 'no_answer', 'changed_mind', 'do_not_call'"
            ")",
            name="ck_call_response_status",
        ),
    )


class FinalSchedule(Base):
    __tablename__ = "final_schedule"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    visit_id: Mapped[int] = mapped_column(ForeignKey("visits.id", ondelete="CASCADE"), nullable=False)
    technician_id: Mapped[int] = mapped_column(ForeignKey("technicians.id", ondelete="RESTRICT"), nullable=False)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), nullable=False)
    scheduled_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    time_slot: Mapped[str] = mapped_column(String(30), nullable=False)
    assignment_source: Mapped[str] = mapped_column(String(30), nullable=False, default="initial")
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="assigned", index=True)
    decision_reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    visit: Mapped["Visit"] = relationship(back_populates="final_schedule")
    technician: Mapped["Technician"] = relationship(back_populates="schedules")

    __table_args__ = (
        # Prevent double-booking a technician in the same date + time slot
        UniqueConstraint("technician_id", "scheduled_date", "time_slot", name="uq_technician_date_slot"),
        # Prevent scheduling the same visit more than once
        UniqueConstraint("visit_id", name="uq_final_schedule_visit"),
        CheckConstraint(
            "assignment_source IN ('initial', 'rescheduled', 'waiting_list')",
            name="ck_final_schedule_source",
        ),
        CheckConstraint(
            "status IN ('assigned', 'escalated', 'cancelled')",
            name="ck_final_schedule_status",
        ),
    )


class KnowledgeChunk(Base):
    """RAG knowledge base chunks stored in Neon PostgreSQL using pgvector halfvec(3072)."""

    __tablename__ = "knowledge_chunks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_doc: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    section_title: Mapped[str] = mapped_column(String(200), nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    embedding: Mapped[list[float]] = mapped_column(HALFVEC(3072), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        Index(
            "ix_knowledge_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "halfvec_cosine_ops"},
        ),
    )
