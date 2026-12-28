"""Pure, deterministic scheduling & escalation service for the v2 Decision Agent."""

from datetime import date, datetime, timezone

from app.schemas.calling import CallingOutcome
from app.schemas.decision import (
    DecisionDayEvaluation,
    DecisionInput,
    DecisionResult,
    DecisionType,
    ExistingBookingSlot,
    SlotAlternative,
    TechnicianAvailability,
    WaitlistCandidate,
)
from app.schemas.detail import VALID_TIME_SLOTS


def _norm(value: str) -> str:
    return value.strip().lower()


def _priority_rank(priority: str) -> int:
    return 0 if priority == "urgent" else 1


def _tech_supports_skill(tech: TechnicianAvailability, appliance_type: str) -> bool:
    target = _norm(appliance_type)
    return any(_norm(skill) == target for skill in tech.skills)


def _tech_supports_slot(tech: TechnicianAvailability, time_slot: str) -> bool:
    target = time_slot.strip()
    return any(slot.strip() == target for slot in tech.available_slots)


def _find_compatible_technicians(
    technicians: list[TechnicianAvailability],
    appliance_type: str,
) -> list[TechnicianAvailability]:
    compatible = [
        tech
        for tech in technicians
        if tech.is_active and _tech_supports_skill(tech, appliance_type)
    ]
    return sorted(compatible, key=lambda t: t.technician_id)


def _find_available_for_slot(
    technicians: list[TechnicianAvailability],
    occupied: set[tuple[int, date, str]],
    appliance_type: str,
    target_date: date,
    time_slot: str,
) -> list[TechnicianAvailability]:
    return [
        tech
        for tech in _find_compatible_technicians(technicians, appliance_type)
        if _tech_supports_slot(tech, time_slot)
        and (tech.technician_id, target_date, time_slot) not in occupied
    ]


def _find_alternatives(
    technicians: list[TechnicianAvailability],
    occupied: set[tuple[int, date, str]],
    appliance_type: str,
    target_date: date,
    exclude_slot: str,
) -> list[SlotAlternative]:
    alternatives: list[SlotAlternative] = []
    seen_slots: set[str] = set()
    for tech in _find_compatible_technicians(technicians, appliance_type):
        for raw_slot in sorted(s.strip() for s in tech.available_slots if s.strip()):
            if raw_slot == exclude_slot or raw_slot not in VALID_TIME_SLOTS or raw_slot in seen_slots:
                continue
            if (tech.technician_id, target_date, raw_slot) not in occupied:
                seen_slots.add(raw_slot)
                alternatives.append(
                    SlotAlternative(
                        time_slot=raw_slot,
                        technician_id=tech.technician_id,
                        technician_name=tech.name,
                    )
                )
    return sorted(alternatives, key=lambda a: (a.time_slot, a.technician_id))


def _select_waitlist_backfill(
    candidates: list[WaitlistCandidate],
    technicians: list[TechnicianAvailability],
    occupied: set[tuple[int, date, str]],
    target_date: date,
    freed_slot: str | None,
) -> WaitlistCandidate | None:
    """Recommend (never auto-assign) the highest-priority compatible waitlist candidate."""
    if not freed_slot or not candidates:
        return None

    ordered = sorted(
        (c for c in candidates if c.preferred_date == target_date),
        key=lambda c: (_priority_rank(c.priority), c.created_at, c.waiting_list_id),
    )
    for candidate in ordered:
        available = _find_available_for_slot(
            technicians,
            occupied,
            candidate.appliance_type,
            target_date,
            freed_slot,
        )
        if available:
            return candidate
    return None


def _compute_waitlist_position(
    candidates: list[WaitlistCandidate],
    customer_id: int,
    target_date: date,
    target_slot: str,
) -> int:
    matching = sorted(
        (
            c
            for c in candidates
            if c.preferred_date == target_date and c.preferred_slot.strip() == target_slot
        ),
        key=lambda c: (_priority_rank(c.priority), c.created_at, c.waiting_list_id),
    )
    for idx, candidate in enumerate(matching, start=1):
        if candidate.customer_id == customer_id:
            return idx
    return len(matching) + 1


def _build_occupied_index(
    occupied_slots: list[ExistingBookingSlot],
) -> tuple[set[tuple[int, date, str]], dict[int, ExistingBookingSlot]]:
    occupied: set[tuple[int, date, str]] = set()
    by_visit: dict[int, ExistingBookingSlot] = {}
    for entry in occupied_slots:
        if entry.status == "assigned":
            occupied.add((entry.technician_id, entry.scheduled_date, entry.time_slot.strip()))
            by_visit[entry.visit_id] = entry
    return occupied, by_visit


def _extract_customer_id(decision_input: DecisionInput) -> int:
    if decision_input.detail_handoff is not None:
        return decision_input.detail_handoff.customer_id
    # Fallback when no handoff is present (e.g., DNC/cancelled/escalation)
    return decision_input.booking.booking_id


def _is_dnc(decision_input: DecisionInput) -> bool:
    if decision_input.customer_dnc:
        return True
    calling = decision_input.calling_decision
    if calling is not None and (
        calling.dnc_requested or calling.final_outcome == CallingOutcome.DO_NOT_CALL
    ):
        return True
    return decision_input.booking.current_status == "do_not_call"


def _is_cancelled(decision_input: DecisionInput) -> bool:
    calling = decision_input.calling_decision
    if calling is not None and calling.final_outcome in (
        CallingOutcome.CANCELLED,
        CallingOutcome.CHANGED_MIND,
    ):
        return True
    return decision_input.booking.current_status == "cancelled"


def _is_urgent(decision_input: DecisionInput) -> bool:
    return bool(
        decision_input.detail_urgency is not None and decision_input.detail_urgency.urgency_flag
    )


class DecisionService:
    """Pure, deterministic scheduling and escalation engine (no DB/LLM/LangGraph)."""

    def decide_visit(
        self,
        decision_input: DecisionInput,
        *,
        decided_at: datetime | None = None,
    ) -> DecisionResult:
        """Evaluate a single visit following the approved strict decision priority:

        DNC -> Cancellation -> Urgent escalation -> Human review ->
        Existing assignment -> Technician matching -> Schedule / Waitlist.
        """
        now = decided_at or datetime.now(timezone.utc)
        booking = decision_input.booking
        visit_id = booking.booking_id
        customer_id = _extract_customer_id(decision_input)
        occupied, assigned_by_visit = _build_occupied_index(decision_input.occupied_slots)

        requested_date = (
            decision_input.detail_handoff.details.preferred_date
            if decision_input.detail_handoff is not None
            and decision_input.detail_handoff.details.preferred_date is not None
            else booking.booking_date
        )
        requested_slot = (
            decision_input.detail_handoff.details.preferred_time_slot
            if decision_input.detail_handoff is not None
            and decision_input.detail_handoff.details.preferred_time_slot is not None
            else booking.assigned_slot
        )

        # 1. DNC always takes highest priority over all scheduling decisions
        if _is_dnc(decision_input):
            return DecisionResult(
                call_id=decision_input.call_id,
                visit_id=visit_id,
                customer_id=customer_id,
                decision=DecisionType.REJECT,
                reason="Rejected scheduling because customer is marked Do-Not-Call.",
                scheduled_date=requested_date,
                requested_slot=requested_slot,
                requires_human_review=False,
                decided_at=now,
            )

        # 2. Cancellation / changed mind -> reject & recommend (never auto-assign) backfill
        if _is_cancelled(decision_input):
            freed_entry = assigned_by_visit.get(visit_id)
            freed_slot = freed_entry.time_slot if freed_entry is not None else booking.assigned_slot
            freed_date = freed_entry.scheduled_date if freed_entry is not None else booking.booking_date
            if freed_entry is not None:
                occupied.discard((freed_entry.technician_id, freed_entry.scheduled_date, freed_entry.time_slot))

            recommended = _select_waitlist_backfill(
                decision_input.waitlist_candidates,
                decision_input.technicians,
                occupied,
                freed_date,
                freed_slot,
            )
            reason = (
                f"Visit cancelled; recommended waiting-list candidate #{recommended.waiting_list_id} "
                f"for confirmation (no auto-booking)."
                if recommended is not None
                else "Visit cancelled; no compatible waiting-list candidate available."
            )
            return DecisionResult(
                call_id=decision_input.call_id,
                visit_id=visit_id,
                customer_id=customer_id,
                decision=DecisionType.REJECT,
                reason=reason,
                scheduled_date=freed_date,
                requested_slot=freed_slot,
                waitlist_backfill_candidate_id=(
                    recommended.waiting_list_id if recommended is not None else None
                ),
                requires_human_review=False,
                decided_at=now,
            )

        # 3. Urgent safety hazard bypasses normal scheduling immediately
        if _is_urgent(decision_input):
            assert decision_input.detail_urgency is not None
            reason = (
                decision_input.detail_urgency.urgency_reason
                or "Urgent safety hazard requires immediate human specialist intervention."
            )
            return DecisionResult(
                call_id=decision_input.call_id,
                visit_id=visit_id,
                customer_id=customer_id,
                decision=DecisionType.URGENT_ESCALATION,
                reason=reason,
                scheduled_date=requested_date,
                requested_slot=requested_slot,
                requires_human_review=True,
                decided_at=now,
            )

        # 4. Human review (Calling escalation, Detail escalation, or missing/ambiguous handoff)
        calling = decision_input.calling_decision
        if calling is not None and (
            calling.requires_human_review
            or calling.final_outcome == CallingOutcome.ESCALATED_HUMAN
        ):
            return DecisionResult(
                call_id=decision_input.call_id,
                visit_id=visit_id,
                customer_id=customer_id,
                decision=DecisionType.HUMAN_REVIEW,
                reason=calling.reason or "Calling Agent escalated visit for human review.",
                scheduled_date=requested_date,
                requested_slot=requested_slot,
                requires_human_review=True,
                decided_at=now,
            )

        if (
            decision_input.detail_urgency is not None
            and decision_input.detail_urgency.human_escalation_required
        ):
            return DecisionResult(
                call_id=decision_input.call_id,
                visit_id=visit_id,
                customer_id=customer_id,
                decision=DecisionType.HUMAN_REVIEW,
                reason=decision_input.detail_urgency.escalation_reason
                or "Detail Agent escalated visit for human review.",
                scheduled_date=requested_date,
                requested_slot=requested_slot,
                requires_human_review=True,
                decided_at=now,
            )

        handoff = decision_input.detail_handoff
        if handoff is None:
            return DecisionResult(
                call_id=decision_input.call_id,
                visit_id=visit_id,
                customer_id=customer_id,
                decision=DecisionType.HUMAN_REVIEW,
                reason="Missing or unconfirmed Detail Agent handoff payload; cannot auto-schedule.",
                scheduled_date=requested_date,
                requested_slot=requested_slot,
                requires_human_review=True,
                decided_at=now,
            )

        pref_date = handoff.details.preferred_date
        pref_slot = handoff.details.preferred_time_slot
        appliance_type = handoff.details.appliance_type
        if pref_date is None or pref_slot is None or appliance_type is None or pref_slot not in VALID_TIME_SLOTS:
            return DecisionResult(
                call_id=decision_input.call_id,
                visit_id=visit_id,
                customer_id=customer_id,
                decision=DecisionType.HUMAN_REVIEW,
                reason="Required scheduling details are missing or non-canonical; human review required.",
                scheduled_date=requested_date,
                requested_slot=requested_slot,
                requires_human_review=True,
                decided_at=now,
            )

        # 5. Existing assignment check (idempotent; prevents duplicate assignment)
        existing = assigned_by_visit.get(visit_id)
        if existing is not None:
            tech_name = next(
                (t.name for t in decision_input.technicians if t.technician_id == existing.technician_id),
                None,
            )
            return DecisionResult(
                call_id=decision_input.call_id,
                visit_id=visit_id,
                customer_id=customer_id,
                decision=DecisionType.SCHEDULE,
                reason=(
                    f"Visit already assigned to technician #{existing.technician_id} "
                    f"at {existing.time_slot}."
                ),
                scheduled_date=existing.scheduled_date,
                requested_slot=pref_slot,
                assigned_slot=existing.time_slot,
                technician_id=existing.technician_id,
                technician_name=tech_name,
                assignment_source="initial",
                requires_human_review=False,
                decided_at=now,
            )

        # 6. Technician skill compatibility check
        compatible = _find_compatible_technicians(decision_input.technicians, appliance_type)
        if not compatible:
            return DecisionResult(
                call_id=decision_input.call_id,
                visit_id=visit_id,
                customer_id=customer_id,
                decision=DecisionType.HUMAN_REVIEW,
                reason=f"No active technician has the required skill for {appliance_type}.",
                scheduled_date=pref_date,
                requested_slot=pref_slot,
                requires_human_review=True,
                decided_at=now,
            )

        # 7. Availability check -> lowest technician_id wins, else WAITLIST with alternatives
        available = _find_available_for_slot(
            decision_input.technicians,
            occupied,
            appliance_type,
            pref_date,
            pref_slot,
        )
        if available:
            chosen = available[0]
            source = (
                "rescheduled"
                if calling is not None and calling.final_outcome == CallingOutcome.RESCHEDULE_REQUESTED
                else "initial"
            )
            return DecisionResult(
                call_id=decision_input.call_id,
                visit_id=visit_id,
                customer_id=customer_id,
                decision=DecisionType.SCHEDULE,
                reason=(
                    f"Assigned {chosen.name} (id={chosen.technician_id}, {appliance_type} skill match) "
                    f"to requested slot {pref_slot}."
                ),
                scheduled_date=pref_date,
                requested_slot=pref_slot,
                assigned_slot=pref_slot,
                technician_id=chosen.technician_id,
                technician_name=chosen.name,
                assignment_source=source,
                requires_human_review=False,
                decided_at=now,
            )

        alternatives = _find_alternatives(
            decision_input.technicians,
            occupied,
            appliance_type,
            pref_date,
            exclude_slot=pref_slot,
        )
        position = _compute_waitlist_position(
            decision_input.waitlist_candidates,
            customer_id,
            pref_date,
            pref_slot,
        )
        alt_text = (
            f" Suggested alternatives: {', '.join(a.time_slot for a in alternatives)}."
            if alternatives
            else " No alternative slots are currently open."
        )
        return DecisionResult(
            call_id=decision_input.call_id,
            visit_id=visit_id,
            customer_id=customer_id,
            decision=DecisionType.WAITLIST,
            reason=(
                f"Requested slot {pref_slot} is full for {appliance_type}; "
                f"customer waitlisted at position {position}.{alt_text}"
            ),
            scheduled_date=pref_date,
            requested_slot=pref_slot,
            suggested_alternatives=alternatives,
            waitlist_position=position,
            requires_human_review=False,
            decided_at=now,
        )

    def evaluate_day_schedule(
        self,
        target_date: date,
        inputs: list[DecisionInput],
        *,
        decided_at: datetime | None = None,
    ) -> DecisionDayEvaluation:
        """Deterministically evaluate a batch of visits while preventing double-booking."""
        now = decided_at or datetime.now(timezone.utc)

        def _sort_key(item: DecisionInput) -> tuple[int, int]:
            if _is_dnc(item):
                return (0, item.booking.booking_id)
            if _is_urgent(item):
                return (1, item.booking.booking_id)
            if _is_cancelled(item):
                return (2, item.booking.booking_id)
            return (3, item.booking.booking_id)

        ordered = sorted(inputs, key=_sort_key)
        # Shared occupied list updated after each SCHEDULE/cancellation so no slot overlaps
        running_occupied: list[ExistingBookingSlot] = []
        seen_keys: set[tuple[int, int, date, str]] = set()
        for item in ordered:
            for slot in item.occupied_slots:
                key = (slot.visit_id, slot.technician_id, slot.scheduled_date, slot.time_slot.strip())
                if key not in seen_keys:
                    seen_keys.add(key)
                    running_occupied.append(slot)

        decisions: list[DecisionResult] = []
        for item in ordered:
            turn_input = item.model_copy(update={"occupied_slots": list(running_occupied)})
            result = self.decide_visit(turn_input, decided_at=now)
            decisions.append(result)

            # Release freed slot when a visit is cancelled
            if result.decision == DecisionType.REJECT and _is_cancelled(item):
                running_occupied = [
                    s for s in running_occupied if s.visit_id != item.booking.booking_id
                ]

            # Reserve newly scheduled slot immediately to prevent double-booking
            if (
                result.decision == DecisionType.SCHEDULE
                and result.technician_id is not None
                and result.assigned_slot is not None
                and result.scheduled_date is not None
            ):
                already_present = any(
                    s.visit_id == result.visit_id and s.status == "assigned"
                    for s in running_occupied
                )
                if not already_present:
                    running_occupied.append(
                        ExistingBookingSlot(
                            visit_id=result.visit_id,
                            technician_id=result.technician_id,
                            scheduled_date=result.scheduled_date,
                            time_slot=result.assigned_slot,
                            status="assigned",
                        )
                    )

        return DecisionDayEvaluation(
            scheduled_date=target_date,
            total_evaluated=len(decisions),
            scheduled_count=sum(1 for d in decisions if d.decision == DecisionType.SCHEDULE),
            waitlisted_count=sum(1 for d in decisions if d.decision == DecisionType.WAITLIST),
            urgent_escalated_count=sum(
                1 for d in decisions if d.decision == DecisionType.URGENT_ESCALATION
            ),
            human_review_count=sum(
                1 for d in decisions if d.decision == DecisionType.HUMAN_REVIEW
            ),
            rejected_count=sum(1 for d in decisions if d.decision == DecisionType.REJECT),
            decisions=decisions,
        )
