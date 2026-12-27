from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import case, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.agents.detail_agent import DetailAgent
from app.db.models import FinalSchedule, Technician, Visit, WaitingListEntry
from app.db.mongo import get_agent_decision_logs_collection
from app.schemas.decision import ScheduleBuildResult, SlotAlternative, VisitDecision


def _parse_csv(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


def _tech_supports_appliance(tech: Technician, appliance_type: str) -> bool:
    skills_lower = {s.lower() for s in _parse_csv(tech.skills)}
    return appliance_type.strip().lower() in skills_lower


def _tech_supports_slot(tech: Technician, time_slot: str) -> bool:
    slots = set(_parse_csv(tech.available_slots))
    return time_slot.strip() in slots


class DecisionAgent:
    """Agent 3: Skill/slot scheduling, double-booking guard, waiting-list backfill, and escalations."""

    def __init__(self, persist_mongo: bool = True) -> None:
        self.persist_mongo = persist_mongo

    def _log_decision(self, payload: dict[str, Any]) -> str | None:
        if not self.persist_mongo:
            return None
        result = get_agent_decision_logs_collection().insert_one(payload)
        return str(result.inserted_id)

    def _get_occupied_pairs(self, session: Session, target_date: date) -> set[tuple[int, str]]:
        rows = session.execute(
            select(FinalSchedule.technician_id, FinalSchedule.time_slot).where(
                FinalSchedule.scheduled_date == target_date,
                FinalSchedule.status == "assigned",
            )
        ).all()
        return {(int(tech_id), str(slot)) for tech_id, slot in rows}

    def _get_active_technicians(self, session: Session) -> list[Technician]:
        return list(
            session.scalars(
                select(Technician).where(Technician.is_active.is_(True)).order_by(Technician.id)
            ).all()
        )

    def _find_compatible_technicians(
        self,
        technicians: list[Technician],
        appliance_type: str,
    ) -> list[Technician]:
        return [t for t in technicians if _tech_supports_appliance(t, appliance_type)]

    def _find_available_for_slot(
        self,
        technicians: list[Technician],
        occupied: set[tuple[int, str]],
        appliance_type: str,
        time_slot: str,
    ) -> list[Technician]:
        return [
            t
            for t in self._find_compatible_technicians(technicians, appliance_type)
            if _tech_supports_slot(t, time_slot) and (t.id, time_slot) not in occupied
        ]

    def _find_alternatives(
        self,
        technicians: list[Technician],
        occupied: set[tuple[int, str]],
        appliance_type: str,
        exclude_slot: str,
    ) -> list[SlotAlternative]:
        alternatives: list[SlotAlternative] = []
        seen: set[str] = set()
        for tech in self._find_compatible_technicians(technicians, appliance_type):
            for slot in _parse_csv(tech.available_slots):
                if slot == exclude_slot or slot in seen:
                    continue
                if (tech.id, slot) not in occupied:
                    seen.add(slot)
                    alternatives.append(
                        SlotAlternative(
                            time_slot=slot,
                            technician_id=tech.id,
                            technician_name=tech.name,
                        )
                    )
        return sorted(alternatives, key=lambda a: a.time_slot)

    def _is_urgent_safety_visit(self, visit: Visit) -> bool:
        if visit.priority == "urgent":
            return True
        if visit.issue_description and DetailAgent.detect_safety_hazard(visit.issue_description):
            return True
        return False

    def _finalize_decision(self, decision: VisitDecision) -> VisitDecision:
        log_id = self._log_decision(
            {
                "visit_id": decision.visit_id,
                "customer_id": decision.customer_id,
                "agent_name": "decision_agent",
                "outcome": decision.outcome,
                "scheduled_date": decision.scheduled_date.isoformat(),
                "requested_slot": decision.requested_slot,
                "assigned_slot": decision.assigned_slot,
                "technician_id": decision.technician_id,
                "technician_name": decision.technician_name,
                "assignment_source": decision.assignment_source,
                "decision_reason": decision.decision_reason,
                "suggested_alternatives": [alt.model_dump() for alt in decision.suggested_alternatives],
                "replacement_visit_id": decision.replacement_visit_id,
                "replacement_customer_id": decision.replacement_customer_id,
                "waiting_list_entry_id": decision.waiting_list_entry_id,
                "schedule_id": decision.schedule_id,
                "created_at": decision.timestamp,
            }
        )
        return decision.model_copy(update={"mongo_log_id": log_id})

    def assign_specific_slot(
        self,
        session: Session,
        *,
        visit_id: int,
        technician_id: int,
        scheduled_date: date,
        time_slot: str,
        assignment_source: str = "initial",
        decision_reason: str | None = None,
    ) -> VisitDecision:
        """Assign a visit to a specific technician + slot safely using a DB savepoint."""
        now = datetime.now(timezone.utc)
        visit = session.get(Visit, visit_id)
        if not visit:
            raise ValueError(f"Visit id={visit_id} not found")
        tech = session.get(Technician, technician_id)
        if not tech:
            raise ValueError(f"Technician id={technician_id} not found")

        if not _tech_supports_appliance(tech, visit.appliance_type):
            reason = (
                f"Rejected assignment: {tech.name} lacks required skill for {visit.appliance_type}."
            )
            return self._finalize_decision(
                VisitDecision(
                    visit_id=visit.id,
                    customer_id=visit.customer_id,
                    outcome="skill_mismatch_escalated",
                    scheduled_date=scheduled_date,
                    requested_slot=time_slot,
                    decision_reason=reason,
                    timestamp=now,
                )
            )

        if not _tech_supports_slot(tech, time_slot):
            reason = (
                f"Rejected assignment: {tech.name} is not available in slot {time_slot}."
            )
            return self._finalize_decision(
                VisitDecision(
                    visit_id=visit.id,
                    customer_id=visit.customer_id,
                    outcome="full_slot_alternatives",
                    scheduled_date=scheduled_date,
                    requested_slot=time_slot,
                    decision_reason=reason,
                    timestamp=now,
                )
            )

        reason = (
            decision_reason
            or f"Assigned {tech.name} to {visit.appliance_type} visit at {time_slot} ({assignment_source})."
        )
        schedule = FinalSchedule(
            visit_id=visit.id,
            technician_id=tech.id,
            customer_id=visit.customer_id,
            scheduled_date=scheduled_date,
            time_slot=time_slot,
            assignment_source=assignment_source,
            status="assigned",
            decision_reason=reason,
        )

        try:
            with session.begin_nested():
                session.add(schedule)
                session.flush()
            session.commit()
            session.refresh(schedule)
        except IntegrityError:
            reason = (
                f"Blocked double booking for {tech.name} on {scheduled_date.isoformat()} at {time_slot} "
                f"by database UNIQUE constraint."
            )
            return self._finalize_decision(
                VisitDecision(
                    visit_id=visit.id,
                    customer_id=visit.customer_id,
                    outcome="double_booking_rejected",
                    scheduled_date=scheduled_date,
                    requested_slot=time_slot,
                    technician_id=tech.id,
                    technician_name=tech.name,
                    decision_reason=reason,
                    timestamp=now,
                )
            )

        return self._finalize_decision(
            VisitDecision(
                visit_id=visit.id,
                customer_id=visit.customer_id,
                outcome="assigned",
                scheduled_date=scheduled_date,
                requested_slot=time_slot,
                assigned_slot=time_slot,
                technician_id=tech.id,
                technician_name=tech.name,
                assignment_source=assignment_source,
                decision_reason=reason,
                schedule_id=schedule.id,
                timestamp=now,
            )
        )

    def _try_fill_from_waiting_list(
        self,
        session: Session,
        cancelled_visit: Visit,
        technicians: list[Technician],
        occupied: set[tuple[int, str]],
        now: datetime,
    ) -> VisitDecision | None:
        """Attempt to fill a freed slot with the highest-priority compatible waiting-list customer."""
        priority_rank = case((WaitingListEntry.priority == "urgent", 0), else_=1)
        candidates = session.scalars(
            select(WaitingListEntry)
            .where(
                WaitingListEntry.preferred_date == cancelled_visit.scheduled_date,
                WaitingListEntry.status == "waiting",
            )
            .order_by(priority_rank, WaitingListEntry.created_at, WaitingListEntry.id)
        ).all()

        for entry in candidates:
            available_techs = self._find_available_for_slot(
                technicians, occupied, entry.appliance_type, cancelled_visit.time_slot
            )
            if not available_techs:
                continue

            tech = available_techs[0]
            reason = (
                f"Filled cancelled {cancelled_visit.time_slot} slot with waiting-list customer "
                f"(entry #{entry.id}, {entry.appliance_type}) assigned to {tech.name}."
            )
            try:
                with session.begin_nested():
                    new_visit = Visit(
                        customer_id=entry.customer_id,
                        scheduled_date=cancelled_visit.scheduled_date,
                        time_slot=cancelled_visit.time_slot,
                        appliance_type=entry.appliance_type,
                        issue_description=entry.issue_description,
                        status="confirmed",
                        priority=entry.priority,
                    )
                    session.add(new_visit)
                    session.flush()

                    schedule = FinalSchedule(
                        visit_id=new_visit.id,
                        technician_id=tech.id,
                        customer_id=entry.customer_id,
                        scheduled_date=cancelled_visit.scheduled_date,
                        time_slot=cancelled_visit.time_slot,
                        assignment_source="waiting_list",
                        status="assigned",
                        decision_reason=reason,
                    )
                    session.add(schedule)
                    entry.status = "assigned"
                    session.flush()
                session.commit()
                occupied.add((tech.id, cancelled_visit.time_slot))

                return self._finalize_decision(
                    VisitDecision(
                        visit_id=cancelled_visit.id,
                        customer_id=cancelled_visit.customer_id,
                        outcome="waiting_list_assigned",
                        scheduled_date=cancelled_visit.scheduled_date,
                        requested_slot=cancelled_visit.time_slot,
                        assigned_slot=cancelled_visit.time_slot,
                        technician_id=tech.id,
                        technician_name=tech.name,
                        assignment_source="waiting_list",
                        decision_reason=reason,
                        replacement_visit_id=new_visit.id,
                        replacement_customer_id=entry.customer_id,
                        waiting_list_entry_id=entry.id,
                        schedule_id=schedule.id,
                        timestamp=now,
                    )
                )
            except IntegrityError:
                # Try next compatible candidate safely without corrupting transaction
                continue

        return None

    def process_visit(self, session: Session, visit_id: int) -> VisitDecision:
        """Evaluate and persist the scheduling decision for a single visit."""
        now = datetime.now(timezone.utc)
        visit = session.get(Visit, visit_id)
        if not visit:
            raise ValueError(f"Visit id={visit_id} not found")

        technicians = self._get_active_technicians(session)
        occupied = self._get_occupied_pairs(session, visit.scheduled_date)

        # 1. Urgent safety cases ALWAYS escalate to human immediately
        if self._is_urgent_safety_visit(visit):
            visit.priority = "urgent"
            visit.status = "escalated"
            session.commit()
            reason = (
                f"Escalated urgent safety issue ({visit.appliance_type}) to human specialist "
                f"instead of normal scheduling."
            )
            return self._finalize_decision(
                VisitDecision(
                    visit_id=visit.id,
                    customer_id=visit.customer_id,
                    outcome="urgent_escalated",
                    scheduled_date=visit.scheduled_date,
                    requested_slot=visit.time_slot,
                    decision_reason=reason,
                    timestamp=now,
                )
            )

        # 2. Cancelled visits release any existing assignment and trigger waiting-list backfill
        if visit.status == "cancelled":
            existing_schedule = session.scalar(
                select(FinalSchedule).where(FinalSchedule.visit_id == visit.id)
            )
            if existing_schedule:
                occupied.discard((existing_schedule.technician_id, existing_schedule.time_slot))
                session.delete(existing_schedule)
                session.commit()

            backfilled = self._try_fill_from_waiting_list(session, visit, technicians, occupied, now)
            if backfilled:
                return backfilled

            reason = (
                f"Cancelled visit in slot {visit.time_slot}; no compatible waiting-list customer available."
            )
            return self._finalize_decision(
                VisitDecision(
                    visit_id=visit.id,
                    customer_id=visit.customer_id,
                    outcome="cancelled_no_replacement",
                    scheduled_date=visit.scheduled_date,
                    requested_slot=visit.time_slot,
                    decision_reason=reason,
                    timestamp=now,
                )
            )

        # 3. Skip non-schedulable statuses
        if visit.status not in ("confirmed", "rescheduled"):
            reason = f"Skipped visit with status '{visit.status}'."
            return self._finalize_decision(
                VisitDecision(
                    visit_id=visit.id,
                    customer_id=visit.customer_id,
                    outcome="skipped",
                    scheduled_date=visit.scheduled_date,
                    requested_slot=visit.time_slot,
                    decision_reason=reason,
                    timestamp=now,
                )
            )

        # 4. Already assigned check (idempotent)
        already = session.scalar(select(FinalSchedule).where(FinalSchedule.visit_id == visit.id))
        if already:
            tech = session.get(Technician, already.technician_id)
            reason = (
                f"Visit already assigned to {tech.name if tech else already.technician_id} "
                f"at {already.time_slot}."
            )
            return self._finalize_decision(
                VisitDecision(
                    visit_id=visit.id,
                    customer_id=visit.customer_id,
                    outcome="assigned",
                    scheduled_date=already.scheduled_date,
                    requested_slot=visit.time_slot,
                    assigned_slot=already.time_slot,
                    technician_id=already.technician_id,
                    technician_name=tech.name if tech else None,
                    assignment_source=already.assignment_source,
                    decision_reason=reason,
                    schedule_id=already.id,
                    timestamp=now,
                )
            )

        # 5. Skill compatibility check
        compatible_techs = self._find_compatible_technicians(technicians, visit.appliance_type)
        if not compatible_techs:
            visit.status = "escalated"
            session.commit()
            reason = (
                f"No active technician has skill for {visit.appliance_type}; escalated to human."
            )
            return self._finalize_decision(
                VisitDecision(
                    visit_id=visit.id,
                    customer_id=visit.customer_id,
                    outcome="skill_mismatch_escalated",
                    scheduled_date=visit.scheduled_date,
                    requested_slot=visit.time_slot,
                    decision_reason=reason,
                    timestamp=now,
                )
            )

        # 6. Slot availability check
        available_techs = self._find_available_for_slot(
            technicians, occupied, visit.appliance_type, visit.time_slot
        )
        if not available_techs:
            alternatives = self._find_alternatives(
                technicians, occupied, visit.appliance_type, exclude_slot=visit.time_slot
            )
            visit.status = "escalated"
            session.commit()
            if alternatives:
                alt_slots = ", ".join(a.time_slot for a in alternatives)
                reason = (
                    f"Requested slot {visit.time_slot} is fully booked for {visit.appliance_type}; "
                    f"suggested alternatives: {alt_slots}."
                )
            else:
                reason = (
                    f"Requested slot {visit.time_slot} is full and no alternative slots remain "
                    f"for {visit.appliance_type}; escalated to human."
                )
            return self._finalize_decision(
                VisitDecision(
                    visit_id=visit.id,
                    customer_id=visit.customer_id,
                    outcome="full_slot_alternatives",
                    scheduled_date=visit.scheduled_date,
                    requested_slot=visit.time_slot,
                    decision_reason=reason,
                    suggested_alternatives=alternatives,
                    timestamp=now,
                )
            )

        # 7. Assign first compatible available technician safely
        source = "rescheduled" if visit.status == "rescheduled" else "initial"
        chosen = available_techs[0]
        return self.assign_specific_slot(
            session,
            visit_id=visit.id,
            technician_id=chosen.id,
            scheduled_date=visit.scheduled_date,
            time_slot=visit.time_slot,
            assignment_source=source,
            decision_reason=(
                f"Assigned {chosen.name} ({visit.appliance_type} skill match) to {visit.time_slot} "
                f"slot ({source})."
            ),
        )

    def build_schedule(self, session: Session, target_date: date) -> ScheduleBuildResult:
        """Build the full technician schedule for a target date in priority order."""
        visits = session.scalars(
            select(Visit).where(Visit.scheduled_date == target_date).order_by(Visit.id)
        ).all()

        # Order: urgent -> cancelled (free slots & backfill) -> confirmed -> rescheduled -> others
        def _sort_key(v: Visit) -> tuple[int, int]:
            if self._is_urgent_safety_visit(v):
                return (0, v.id)
            if v.status == "cancelled":
                return (1, v.id)
            if v.status == "confirmed":
                return (2, v.id)
            if v.status == "rescheduled":
                return (3, v.id)
            return (4, v.id)

        ordered = sorted(visits, key=_sort_key)
        decisions: list[VisitDecision] = []

        for visit in ordered:
            decisions.append(self.process_visit(session, visit.id))

        assigned = sum(1 for d in decisions if d.outcome == "assigned")
        wl_filled = sum(1 for d in decisions if d.outcome == "waiting_list_assigned")
        escalated = sum(
            1
            for d in decisions
            if d.outcome in ("urgent_escalated", "full_slot_alternatives", "skill_mismatch_escalated")
        )
        cancelled = sum(1 for d in decisions if d.outcome == "cancelled_no_replacement")

        return ScheduleBuildResult(
            scheduled_date=target_date,
            total_visits_evaluated=len(decisions),
            assigned_count=assigned,
            waiting_list_filled_count=wl_filled,
            escalated_count=escalated,
            cancelled_count=cancelled,
            decisions=decisions,
        )
