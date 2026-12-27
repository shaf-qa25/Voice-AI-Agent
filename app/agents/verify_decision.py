"""Live verification for Phase 6 Decision Agent using temporary records (seed untouched)."""

from datetime import date, timedelta

from sqlalchemy import func, select

from app.agents.decision_agent import DecisionAgent
from app.db.models import Customer, FinalSchedule, Technician, Visit, WaitingListEntry
from app.db.mongo import get_agent_decision_logs_collection
from app.db.postgres import get_session_factory


def main() -> None:
    test_date = date.today() + timedelta(days=30)
    temp_phones = [f"+91000088000{i}" for i in range(1, 7)]
    agent = DecisionAgent(persist_mongo=True)
    mongo_col = get_agent_decision_logs_collection()

    with get_session_factory()() as session:
        techs = list(session.scalars(select(Technician).order_by(Technician.id)).all())
        ac_techs = [t for t in techs if "ac" in {s.strip().lower() for s in t.skills.split(",")}]
        non_ac_tech = next(t for t in techs if "ac" not in {s.strip().lower() for s in t.skills.split(",")})

        created_customers: list[Customer] = []
        created_visit_ids: list[int] = []
        created_wl_ids: list[int] = []

        try:
            for idx, phone in enumerate(temp_phones, start=1):
                c = Customer(
                    name=f"Phase6 Temp {idx}",
                    phone=phone,
                    address=f"Temp Address {idx}",
                    preferred_language="english",
                )
                session.add(c)
                created_customers.append(c)
            session.flush()

            # 1. Fill all AC technicians in 09:00-11:00 -> then request same slot (Full slot test)
            v1 = Visit(customer_id=created_customers[0].id, scheduled_date=test_date, time_slot="09:00-11:00", appliance_type="AC", status="confirmed")
            v2 = Visit(customer_id=created_customers[1].id, scheduled_date=test_date, time_slot="09:00-11:00", appliance_type="AC", status="confirmed")
            v_full = Visit(customer_id=created_customers[2].id, scheduled_date=test_date, time_slot="09:00-11:00", appliance_type="AC", status="confirmed")
            # 2. Urgent safety visit
            v_urgent = Visit(customer_id=created_customers[3].id, scheduled_date=test_date, time_slot="11:00-13:00", appliance_type="Washing Machine", issue_description="Burning smell and smoke", status="confirmed")
            # 3. Cancelled visit + compatible waiting-list entry
            v_cancel = Visit(customer_id=created_customers[4].id, scheduled_date=test_date, time_slot="14:00-16:00", appliance_type="AC", status="cancelled")
            # 4. Unknown appliance (skill mismatch)
            v_mismatch = Visit(customer_id=created_customers[5].id, scheduled_date=test_date, time_slot="16:00-18:00", appliance_type="Solar Inverter", status="confirmed")

            session.add_all([v1, v2, v_full, v_urgent, v_cancel, v_mismatch])
            session.flush()
            created_visit_ids.extend([v1.id, v2.id, v_full.id, v_urgent.id, v_cancel.id, v_mismatch.id])

            wl_entry = WaitingListEntry(
                customer_id=created_customers[5].id,
                appliance_type="AC",
                issue_description="AC servicing",
                preferred_date=test_date,
                preferred_slot="14:00-16:00",
                priority="normal",
                status="waiting",
            )
            session.add(wl_entry)
            session.flush()
            created_wl_ids.append(wl_entry.id)
            session.commit()

            # Scenario A: Assign all AC techs in 09:00-11:00
            d1 = agent.process_visit(session, v1.id)
            d2 = agent.process_visit(session, v2.id)
            print("ASSIGN_AC_1:", d1.outcome, "|", d1.technician_name, "|", d1.decision_reason)
            print("ASSIGN_AC_2:", d2.outcome, "|", d2.technician_name, "|", d2.decision_reason)
            assert d1.outcome == "assigned" and d2.outcome == "assigned"
            assert d1.technician_id != d2.technician_id

            # Scenario B: Full slot requested -> suggest alternatives
            d_full = agent.process_visit(session, v_full.id)
            print("FULL_SLOT:", d_full.outcome, "| alts:", [a.time_slot for a in d_full.suggested_alternatives], "|", d_full.decision_reason)
            assert d_full.outcome == "full_slot_alternatives" and len(d_full.suggested_alternatives) > 0

            # Scenario C: Double-booking attempt rejected by DB UNIQUE constraint
            d_dbl = agent.assign_specific_slot(
                session,
                visit_id=v_full.id,
                technician_id=d1.technician_id,
                scheduled_date=test_date,
                time_slot="09:00-11:00",
            )
            print("DOUBLE_BOOKING:", d_dbl.outcome, "|", d_dbl.decision_reason)
            assert d_dbl.outcome == "double_booking_rejected"

            # Scenario D: Skill mismatch explicit assign + unknown appliance
            d_skill_exp = agent.assign_specific_slot(
                session,
                visit_id=v_full.id,
                technician_id=non_ac_tech.id,
                scheduled_date=test_date,
                time_slot="14:00-16:00",
            )
            print("SKILL_MISMATCH_EXPLICIT:", d_skill_exp.outcome, "|", d_skill_exp.decision_reason)
            assert d_skill_exp.outcome == "skill_mismatch_escalated"

            d_mismatch = agent.process_visit(session, v_mismatch.id)
            print("SKILL_MISMATCH_AUTO:", d_mismatch.outcome, "|", d_mismatch.decision_reason)
            assert d_mismatch.outcome == "skill_mismatch_escalated"

            # Scenario E: Urgent safety escalation
            d_urgent = agent.process_visit(session, v_urgent.id)
            print("URGENT_SAFETY:", d_urgent.outcome, "|", d_urgent.decision_reason)
            assert d_urgent.outcome == "urgent_escalated"

            # Scenario F: Cancelled slot filled from waiting list
            d_cancel = agent.process_visit(session, v_cancel.id)
            print("CANCEL_BACKFILL:", d_cancel.outcome, "| replacement_visit:", d_cancel.replacement_visit_id, "|", d_cancel.decision_reason)
            assert d_cancel.outcome == "waiting_list_assigned"
            if d_cancel.replacement_visit_id:
                created_visit_ids.append(d_cancel.replacement_visit_id)

            # Verify live MongoDB decision logs persisted
            mongo_count = mongo_col.count_documents({"scheduled_date": test_date.isoformat()})
            print("MONGO_DECISION_LOGS_SAVED:", mongo_count)
            assert mongo_count == 8

            # Verify live Neon final_schedule rows persisted
            pg_sched_count = session.scalar(
                select(func.count()).select_from(FinalSchedule).where(FinalSchedule.scheduled_date == test_date)
            )
            print("POSTGRES_FINAL_SCHEDULE_ROWS:", pg_sched_count)
            assert pg_sched_count == 3  # v1, v2, and waiting-list replacement

        finally:
            # Clean up all temporary Mongo logs and temporary Postgres rows
            mongo_col.delete_many({"scheduled_date": test_date.isoformat()})
            for s_row in session.scalars(select(FinalSchedule).where(FinalSchedule.scheduled_date == test_date)).all():
                session.delete(s_row)
            session.flush()
            for wl_id in created_wl_ids:
                wl_row = session.get(WaitingListEntry, wl_id)
                if wl_row:
                    session.delete(wl_row)
            session.flush()
            for v_id in created_visit_ids:
                v_row = session.get(Visit, v_id)
                if v_row:
                    session.delete(v_row)
            session.flush()
            for c in created_customers:
                c_row = session.get(Customer, c.id)
                if c_row:
                    session.delete(c_row)
            session.commit()

        counts = {
            "customers": session.scalar(select(func.count()).select_from(Customer)),
            "technicians": session.scalar(select(func.count()).select_from(Technician)),
            "visits": session.scalar(select(func.count()).select_from(Visit)),
            "waiting_list": session.scalar(select(func.count()).select_from(WaitingListEntry)),
            "final_schedule": session.scalar(select(func.count()).select_from(FinalSchedule)),
        }
        print("CLEAN_SEED_COUNTS:", counts)
        print("TEMP_MONGO_REMAINING:", mongo_col.count_documents({"scheduled_date": test_date.isoformat()}))


if __name__ == "__main__":
    main()
