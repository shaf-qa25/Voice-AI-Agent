"""Reusable read/query service for Neon PostgreSQL operational records."""

from datetime import date
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.db.models import CallResponse, Customer, FinalSchedule, Technician, Visit, WaitingListEntry

_ALLOWED_CALL_RESPONSE_STATUSES: frozenset[str] = frozenset(
    {
        "confirmed",
        "cancelled",
        "reschedule_requested",
        "invalid_input",
        "no_answer",
        "changed_mind",
        "do_not_call",
    }
)
_ESCALATION_ELIGIBLE_RESPONSES: frozenset[str] = frozenset({"no_answer", "invalid_input"})
_MAX_DTMF_LENGTH = 10


def _require_positive_int(value: object, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{field_name} must be a positive integer.")
    return value


class PostgresDataService:
    """Stateless query helpers bound to a caller-provided SQLAlchemy Session.

    Phase A keeps all helpers strictly read-safe and compatible with existing tables.
    """

    def __init__(self, session: Session) -> None:
        self.session = session

    def list_customers(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        language: str | None = None,
        do_not_call: bool | None = None,
    ) -> tuple[list[Customer], int]:
        stmt = select(Customer)
        count_stmt = select(func.count(Customer.id))

        if language:
            stmt = stmt.where(Customer.preferred_language == language)
            count_stmt = count_stmt.where(Customer.preferred_language == language)
        if do_not_call is not None:
            stmt = stmt.where(Customer.do_not_call == do_not_call)
            count_stmt = count_stmt.where(Customer.do_not_call == do_not_call)

        total = int(self.session.execute(count_stmt).scalar_one() or 0)
        items = list(
            self.session.execute(
                stmt.order_by(Customer.id.asc()).limit(limit).offset(offset)
            ).scalars().all()
        )
        return items, total

    def get_customer(self, customer_id: int) -> Customer | None:
        return self.session.get(Customer, customer_id)

    def list_visits(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        status: str | None = None,
        priority: str | None = None,
        scheduled_date: date | None = None,
    ) -> tuple[list[Visit], int]:
        stmt = select(Visit).options(joinedload(Visit.customer))
        count_stmt = select(func.count(Visit.id))

        if status:
            stmt = stmt.where(Visit.status == status)
            count_stmt = count_stmt.where(Visit.status == status)
        if priority:
            stmt = stmt.where(Visit.priority == priority)
            count_stmt = count_stmt.where(Visit.priority == priority)
        if scheduled_date:
            stmt = stmt.where(Visit.scheduled_date == scheduled_date)
            count_stmt = count_stmt.where(Visit.scheduled_date == scheduled_date)

        total = int(self.session.execute(count_stmt).scalar_one() or 0)
        items = list(
            self.session.execute(
                stmt.order_by(Visit.scheduled_date.asc(), Visit.time_slot.asc(), Visit.id.asc())
                .limit(limit)
                .offset(offset)
            ).scalars().all()
        )
        return items, total

    def get_visit(self, visit_id: int) -> Visit | None:
        stmt = select(Visit).options(joinedload(Visit.customer)).where(Visit.id == visit_id)
        return self.session.execute(stmt).scalar_one_or_none()

    def list_technicians(self, *, active_only: bool = False) -> list[Technician]:
        stmt = select(Technician)
        if active_only:
            stmt = stmt.where(Technician.is_active.is_(True))
        return list(self.session.execute(stmt.order_by(Technician.id.asc())).scalars().all())

    def list_waiting_list(self, *, status: str | None = None) -> list[WaitingListEntry]:
        stmt = select(WaitingListEntry).options(joinedload(WaitingListEntry.customer))
        if status:
            stmt = stmt.where(WaitingListEntry.status == status)
        return list(
            self.session.execute(
                stmt.order_by(WaitingListEntry.priority.desc(), WaitingListEntry.created_at.asc())
            ).scalars().all()
        )

    def list_schedule(self, *, scheduled_date: date | None = None) -> list[FinalSchedule]:
        stmt = select(FinalSchedule).options(
            joinedload(FinalSchedule.technician),
            joinedload(FinalSchedule.visit).joinedload(Visit.customer),
        )
        if scheduled_date:
            stmt = stmt.where(FinalSchedule.scheduled_date == scheduled_date)
        return list(
            self.session.execute(
                stmt.order_by(FinalSchedule.scheduled_date.asc(), FinalSchedule.time_slot.asc())
            ).scalars().all()
        )

    def get_table_counts(self) -> dict[str, int]:
        """Return safe row counts for core operational tables."""
        return {
            "customers": int(self.session.execute(select(func.count(Customer.id))).scalar_one() or 0),
            "technicians": int(self.session.execute(select(func.count(Technician.id))).scalar_one() or 0),
            "visits": int(self.session.execute(select(func.count(Visit.id))).scalar_one() or 0),
            "waiting_list": int(
                self.session.execute(select(func.count(WaitingListEntry.id))).scalar_one() or 0
            ),
            "final_schedule": int(
                self.session.execute(select(func.count(FinalSchedule.id))).scalar_one() or 0
            ),
        }

    def get_visit_call_context(self, visit_id: int) -> dict[str, Any] | None:
        """Load customer and booking context needed by the Calling Agent for a visit."""
        clean_visit_id = _require_positive_int(visit_id, "visit_id")
        stmt = select(Visit).options(joinedload(Visit.customer)).where(Visit.id == clean_visit_id)
        visit = self.session.execute(stmt).scalar_one_or_none()
        if visit is None or visit.customer is None:
            return None

        customer = visit.customer
        return {
            "customer": {
                "id": customer.id,
                "name": customer.name,
                "phone": customer.phone,
                "preferred_language": customer.preferred_language,
                "do_not_call": bool(customer.do_not_call),
            },
            "booking": {
                "id": visit.id,
                "booking_date": visit.scheduled_date,
                "current_status": visit.status,
                "assigned_slot": visit.time_slot,
                "appliance_type": visit.appliance_type,
                "priority": visit.priority,
            },
        }

    def record_calling_outcome(
        self,
        *,
        visit_id: int,
        customer_id: int,
        response_status: str,
        attempt_number: int,
        visit_status: str | None = None,
        dtmf_input: str | None = None,
        raw_message: str | None = None,
        do_not_call: bool = False,
    ) -> dict[str, Any]:
        """Atomically persist a Calling Agent outcome in PostgreSQL.

        Follows existing schema constraints without adding columns or enum values:
        - ``reschedule_requested`` records ``CallResponse`` without changing ``visits.status``.
        - ``changed_mind`` updates ``visits.status`` to ``cancelled`` only when currently ``confirmed``.
        - ``visit_status`` only allows ``"escalated"`` as an explicit override for
          ``"no_answer"`` or ``"invalid_input"``.
        - ``dtmf_input`` longer than 10 characters is rejected (never truncated).
        - ``customer.do_not_call`` is only ever transitioned to ``True``.
        """
        clean_visit_id = _require_positive_int(visit_id, "visit_id")
        clean_customer_id = _require_positive_int(customer_id, "customer_id")
        clean_attempt = _require_positive_int(attempt_number, "attempt_number")

        if response_status not in _ALLOWED_CALL_RESPONSE_STATUSES:
            raise ValueError(f"Invalid response_status: {response_status!r}.")

        if dtmf_input is not None:
            if not isinstance(dtmf_input, str):
                raise ValueError("dtmf_input must be a string or None.")
            if len(dtmf_input) > _MAX_DTMF_LENGTH:
                raise ValueError(f"dtmf_input must not exceed {_MAX_DTMF_LENGTH} characters.")

        if visit_status is not None:
            if visit_status != "escalated":
                raise ValueError("Only visit_status='escalated' is allowed as an explicit override.")
            if response_status not in _ESCALATION_ELIGIBLE_RESPONSES:
                raise ValueError(
                    "visit_status='escalated' is only valid for 'no_answer' or 'invalid_input'."
                )

        if not isinstance(do_not_call, bool):
            raise ValueError("do_not_call must be a boolean.")

        try:
            visit = self.session.get(Visit, clean_visit_id)
            if visit is None:
                raise ValueError(f"Visit with id={clean_visit_id} not found.")
            customer = self.session.get(Customer, clean_customer_id)
            if customer is None:
                raise ValueError(f"Customer with id={clean_customer_id} not found.")
            if visit.customer_id != clean_customer_id:
                raise ValueError("Visit does not belong to the specified customer_id.")

            record = CallResponse(
                visit_id=clean_visit_id,
                customer_id=clean_customer_id,
                attempt_number=clean_attempt,
                dtmf_input=dtmf_input,
                response_status=response_status,
                raw_message=raw_message,
            )
            self.session.add(record)

            if response_status == "confirmed":
                visit.status = "confirmed"
            elif response_status == "cancelled":
                visit.status = "cancelled"
            elif response_status == "reschedule_requested":
                # Keep existing visit.status until a new slot is allocated and confirmed.
                pass
            elif response_status == "changed_mind":
                if visit.status == "confirmed":
                    visit.status = "cancelled"
            elif response_status == "no_answer":
                visit.status = "escalated" if visit_status == "escalated" else "no_answer"
            elif response_status == "invalid_input":
                if visit_status == "escalated":
                    visit.status = "escalated"
            elif response_status == "do_not_call":
                visit.status = "do_not_call"

            if do_not_call or response_status == "do_not_call":
                customer.do_not_call = True

            self.session.flush()
            self.session.refresh(record)
            self.session.refresh(visit)
            self.session.refresh(customer)

            result = {
                "call_response_id": record.id,
                "visit_id": visit.id,
                "customer_id": customer.id,
                "visit_status": visit.status,
                "response_status": record.response_status,
                "do_not_call": bool(customer.do_not_call),
                "attempt_number": record.attempt_number,
            }
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise

        return result

    def update_visit_details(
        self,
        *,
        visit_id: int,
        customer_id: int,
        appliance_type: str | None = None,
        appliance_problem: str | None = None,
        address_landmark: str | None = None,
        urgency_flag: bool = False,
        escalate: bool = False,
    ) -> dict[str, Any]:
        """Atomically persist confirmed Detail Agent factual updates in PostgreSQL.

        Never touches ``scheduled_date``, ``time_slot``, ``customers.address``,
        ``customers.do_not_call``, or technician assignments. Never overwrites
        existing values with ``None`` or blank strings, and never downgrades
        ``visits.priority`` from ``'urgent'``.
        """
        clean_visit_id = _require_positive_int(visit_id, "visit_id")
        clean_customer_id = _require_positive_int(customer_id, "customer_id")
        if not isinstance(urgency_flag, bool):
            raise ValueError("urgency_flag must be a boolean.")
        if not isinstance(escalate, bool):
            raise ValueError("escalate must be a boolean.")

        clean_appliance = appliance_type.strip() if isinstance(appliance_type, str) and appliance_type.strip() else None
        clean_problem = appliance_problem.strip() if isinstance(appliance_problem, str) and appliance_problem.strip() else None
        clean_landmark = address_landmark.strip() if isinstance(address_landmark, str) and address_landmark.strip() else None

        if clean_appliance is not None and len(clean_appliance) > 80:
            raise ValueError("appliance_type must not exceed 80 characters.")
        if clean_landmark is not None and len(clean_landmark) > 255:
            raise ValueError("address_landmark must not exceed 255 characters.")

        try:
            visit = self.session.get(Visit, clean_visit_id)
            if visit is None:
                raise ValueError(f"Visit with id={clean_visit_id} not found.")
            customer = self.session.get(Customer, clean_customer_id)
            if customer is None:
                raise ValueError(f"Customer with id={clean_customer_id} not found.")
            if visit.customer_id != clean_customer_id:
                raise ValueError("Visit does not belong to the specified customer_id.")

            updated_fields: list[str] = []
            if clean_appliance is not None:
                visit.appliance_type = clean_appliance
                updated_fields.append("visits.appliance_type")
            if clean_problem is not None:
                visit.issue_description = clean_problem
                updated_fields.append("visits.issue_description")
            if clean_landmark is not None:
                customer.landmark = clean_landmark
                updated_fields.append("customers.landmark")
            if urgency_flag:
                visit.priority = "urgent"
                updated_fields.append("visits.priority")
            if escalate:
                visit.status = "escalated"
                updated_fields.append("visits.status")

            if updated_fields:
                self.session.flush()
                self.session.refresh(visit)
                self.session.refresh(customer)

            result = {
                "visit_id": visit.id,
                "customer_id": customer.id,
                "updated_fields": updated_fields,
                "visit_status": visit.status,
                "visit_priority": visit.priority,
            }
            if updated_fields:
                self.session.commit()
        except Exception:
            self.session.rollback()
            raise

        return result

    def get_scheduling_context(self, target_date: date) -> dict[str, Any]:
        """Load active technicians, occupied assigned slots, and waiting-list entries for a date."""
        techs = list(
            self.session.execute(
                select(Technician).where(Technician.is_active.is_(True)).order_by(Technician.id.asc())
            ).scalars().all()
        )
        schedules = list(
            self.session.execute(
                select(FinalSchedule).where(
                    FinalSchedule.scheduled_date == target_date,
                    FinalSchedule.status == "assigned",
                )
            ).scalars().all()
        )
        priority_rank = case((WaitingListEntry.priority == "urgent", 0), else_=1)
        waitlist = list(
            self.session.execute(
                select(WaitingListEntry)
                .where(
                    WaitingListEntry.preferred_date == target_date,
                    WaitingListEntry.status == "waiting",
                )
                .order_by(priority_rank, WaitingListEntry.created_at.asc(), WaitingListEntry.id.asc())
            ).scalars().all()
        )
        return {
            "technicians": [
                {
                    "technician_id": t.id,
                    "name": t.name,
                    "skills": [s.strip() for s in t.skills.split(",") if s.strip()],
                    "available_slots": [s.strip() for s in t.available_slots.split(",") if s.strip()],
                    "is_active": bool(t.is_active),
                }
                for t in techs
            ],
            "occupied_slots": [
                {
                    "visit_id": s.visit_id,
                    "technician_id": s.technician_id,
                    "scheduled_date": s.scheduled_date,
                    "time_slot": s.time_slot,
                    "status": s.status,
                }
                for s in schedules
            ],
            "waitlist_candidates": [
                {
                    "waiting_list_id": w.id,
                    "customer_id": w.customer_id,
                    "appliance_type": w.appliance_type,
                    "preferred_date": w.preferred_date,
                    "preferred_slot": w.preferred_slot,
                    "priority": w.priority,
                    "created_at": w.created_at,
                }
                for w in waitlist
            ],
        }

    def persist_decision_outcome(
        self,
        *,
        visit_id: int,
        customer_id: int,
        decision: str,
        reason: str,
        scheduled_date: date | None = None,
        requested_slot: str | None = None,
        assigned_slot: str | None = None,
        technician_id: int | None = None,
        assignment_source: str | None = None,
        is_dnc: bool = False,
        is_cancelled: bool = False,
    ) -> dict[str, Any]:
        """Atomically persist a v2 Decision Agent outcome using existing PostgreSQL models."""
        clean_visit_id = _require_positive_int(visit_id, "visit_id")
        clean_customer_id = _require_positive_int(customer_id, "customer_id")
        allowed_decisions = {"schedule", "waitlist", "urgent_escalation", "human_review", "reject"}
        if decision not in allowed_decisions:
            raise ValueError(f"Invalid decision: {decision!r}.")

        try:
            visit = self.session.get(Visit, clean_visit_id)
            if visit is None:
                raise ValueError(f"Visit with id={clean_visit_id} not found.")
            customer = self.session.get(Customer, clean_customer_id)
            if customer is None:
                raise ValueError(f"Customer with id={clean_customer_id} not found.")
            if visit.customer_id != clean_customer_id:
                raise ValueError("Visit does not belong to the specified customer_id.")

            schedule_id: int | None = None
            waitlist_id: int | None = None
            conflict = False
            already_assigned = False
            duplicate_waitlist = False

            if decision == "schedule":
                if scheduled_date is None or not assigned_slot or technician_id is None:
                    raise ValueError(
                        "schedule decision requires scheduled_date, assigned_slot, and technician_id."
                    )
                clean_tech_id = _require_positive_int(technician_id, "technician_id")
                existing_schedule = self.session.scalar(
                    select(FinalSchedule).where(FinalSchedule.visit_id == clean_visit_id)
                )
                if existing_schedule is not None:
                    already_assigned = True
                    schedule_id = existing_schedule.id
                else:
                    source = assignment_source if assignment_source in ("initial", "rescheduled", "waiting_list") else "initial"
                    schedule = FinalSchedule(
                        visit_id=clean_visit_id,
                        technician_id=clean_tech_id,
                        customer_id=clean_customer_id,
                        scheduled_date=scheduled_date,
                        time_slot=assigned_slot,
                        assignment_source=source,
                        status="assigned",
                        decision_reason=reason,
                    )
                    try:
                        with self.session.begin_nested():
                            self.session.add(schedule)
                            self.session.flush()
                        schedule_id = schedule.id
                        visit.scheduled_date = scheduled_date
                        visit.time_slot = assigned_slot
                        visit.status = "rescheduled" if source == "rescheduled" else "confirmed"
                    except IntegrityError:
                        conflict = True

            elif decision == "waitlist":
                target_date = scheduled_date or visit.scheduled_date
                target_slot = requested_slot or visit.time_slot
                existing_wl = self.session.scalar(
                    select(WaitingListEntry).where(
                        WaitingListEntry.customer_id == clean_customer_id,
                        WaitingListEntry.preferred_date == target_date,
                        WaitingListEntry.preferred_slot == target_slot,
                        WaitingListEntry.status == "waiting",
                    )
                )
                if existing_wl is not None:
                    duplicate_waitlist = True
                    waitlist_id = existing_wl.id
                else:
                    wl_entry = WaitingListEntry(
                        customer_id=clean_customer_id,
                        appliance_type=visit.appliance_type,
                        issue_description=visit.issue_description,
                        preferred_date=target_date,
                        preferred_slot=target_slot,
                        priority=visit.priority,
                        status="waiting",
                    )
                    self.session.add(wl_entry)
                    self.session.flush()
                    waitlist_id = wl_entry.id

            elif decision == "urgent_escalation":
                visit.priority = "urgent"
                visit.status = "escalated"

            elif decision == "human_review":
                visit.status = "escalated"

            elif decision == "reject":
                if is_dnc:
                    customer.do_not_call = True
                    visit.status = "do_not_call"
                elif is_cancelled:
                    visit.status = "cancelled"
                    existing_schedule = self.session.scalar(
                        select(FinalSchedule).where(FinalSchedule.visit_id == clean_visit_id)
                    )
                    if existing_schedule is not None:
                        self.session.delete(existing_schedule)

            if not conflict:
                self.session.flush()
                self.session.refresh(visit)
                self.session.refresh(customer)

            result = {
                "visit_id": visit.id,
                "customer_id": customer.id,
                "decision": decision,
                "visit_status": visit.status,
                "visit_priority": visit.priority,
                "do_not_call": bool(customer.do_not_call),
                "schedule_id": schedule_id,
                "waitlist_entry_id": waitlist_id,
                "already_assigned": already_assigned,
                "duplicate_waitlist": duplicate_waitlist,
                "conflict": conflict,
            }
            if not conflict:
                self.session.commit()
        except Exception:
            self.session.rollback()
            raise

        return result

    def get_or_create_fresh_intake_booking(
        self,
        *,
        phone: str,
        address: str,
        landmark: str | None,
        language: str,
        appliance_type: str,
        issue_description: str,
        scheduled_date: date,
        time_slot: str,
        existing_visit_id: int | None = None,
        customer_name: str | None = None,
        priority: str = "normal",
    ) -> dict[str, Any]:
        """Idempotently persist a real customer + visit from completed fresh intake.

        Requires a real customer-provided phone number (never fabricates a placeholder).
        Reuses an existing customer matched by ``phone`` and reuses an existing active
        visit matching ``existing_visit_id`` or ``(customer_id, scheduled_date, time_slot,
        appliance_type)`` so retries never create duplicate rows.
        """
        clean_phone = (phone or "").strip()
        if not clean_phone:
            raise ValueError("A real customer phone number is required to create a booking.")
        clean_address = (address or "").strip()
        if not clean_address:
            raise ValueError("address must not be blank.")
        clean_lang = language if language in ("english", "hindi", "hinglish") else "hinglish"
        clean_priority = priority if priority in ("normal", "urgent") else "normal"
        clean_name = (customer_name or "").strip() or "Customer"

        created_customer = False
        created_visit = False
        try:
            customer = self.session.scalar(
                select(Customer).where(Customer.phone == clean_phone)
            )
            if customer is None:
                customer = Customer(
                    name=clean_name,
                    phone=clean_phone,
                    address=clean_address,
                    landmark=(landmark or "").strip() or None,
                    preferred_language=clean_lang,
                    do_not_call=False,
                )
                self.session.add(customer)
                self.session.flush()
                created_customer = True
            else:
                customer.address = clean_address
                if landmark and landmark.strip():
                    customer.landmark = landmark.strip()
                customer.preferred_language = clean_lang
                if customer_name and customer_name.strip():
                    customer.name = customer_name.strip()

            visit: Visit | None = None
            if existing_visit_id is not None and existing_visit_id > 0:
                candidate = self.session.get(Visit, existing_visit_id)
                if candidate is not None and candidate.customer_id == customer.id:
                    visit = candidate

            if visit is None:
                visit = self.session.scalar(
                    select(Visit)
                    .where(
                        Visit.customer_id == customer.id,
                        Visit.scheduled_date == scheduled_date,
                        Visit.time_slot == time_slot,
                        Visit.appliance_type == appliance_type,
                        Visit.status.in_(("scheduled", "confirmed", "rescheduled", "escalated")),
                    )
                    .order_by(Visit.id.desc())
                )

            if visit is None:
                visit = Visit(
                    customer_id=customer.id,
                    scheduled_date=scheduled_date,
                    time_slot=time_slot,
                    appliance_type=appliance_type,
                    issue_description=issue_description,
                    status="confirmed",
                    priority=clean_priority,
                )
                self.session.add(visit)
                self.session.flush()
                created_visit = True
            else:
                visit.issue_description = issue_description
                visit.priority = clean_priority

            self.session.commit()
            return {
                "customer_id": customer.id,
                "visit_id": visit.id,
                "created_customer": created_customer,
                "created_visit": created_visit,
                "do_not_call": bool(customer.do_not_call),
            }
        except IntegrityError:
            self.session.rollback()
            # Concurrent retry: fetch the winning customer row
            customer = self.session.scalar(select(Customer).where(Customer.phone == clean_phone))
            if customer is None:
                raise
            visit = self.session.scalar(
                select(Visit)
                .where(
                    Visit.customer_id == customer.id,
                    Visit.scheduled_date == scheduled_date,
                    Visit.time_slot == time_slot,
                    Visit.appliance_type == appliance_type,
                )
                .order_by(Visit.id.desc())
            )
            if visit is None:
                raise
            return {
                "customer_id": customer.id,
                "visit_id": visit.id,
                "created_customer": False,
                "created_visit": False,
                "do_not_call": bool(customer.do_not_call),
            }
        except Exception:
            self.session.rollback()
            raise

    def mark_customer_dnc_by_phone(self, phone: str) -> bool:
        """Mark an existing customer as Do-Not-Call without fabricating a new customer row."""
        clean_phone = (phone or "").strip()
        if not clean_phone:
            return False
        customer = self.session.scalar(select(Customer).where(Customer.phone == clean_phone))
        if customer is None:
            return False
        customer.do_not_call = True
        self.session.commit()
        return True
