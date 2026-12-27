"""End-to-end verification of Phase 7 LangGraph workflow across all 8 mandatory scenarios."""

from datetime import date, timedelta

from sqlalchemy import func, select

from app.db.models import (
    CallResponse,
    Customer,
    FinalSchedule,
    Technician,
    Visit,
    WaitingListEntry,
)
from app.db.mongo import (
    get_agent_decision_logs_collection,
    get_call_transcripts_collection,
    get_extracted_details_collection,
)
from app.db.postgres import get_session_factory
from app.graph.workflow import VoiceAgentWorkflow, configure_langsmith_env


def main() -> None:
    print("LANGSMITH_STATUS:", configure_langsmith_env())
    test_date = date.today() + timedelta(days=45)
    temp_phones = [f"+91000077000{i}" for i in range(1, 10)]

    call_col = get_call_transcripts_collection()
    detail_col = get_extracted_details_collection()
    dec_col = get_agent_decision_logs_collection()

    with get_session_factory()() as session:
        customers: list[Customer] = []
        visit_ids: list[int] = []
        wl_ids: list[int] = []

        try:
            for i, phone in enumerate(temp_phones, start=1):
                c = Customer(
                    name=f"Phase7 Temp {i}",
                    phone=phone,
                    address=f"Temp Street {i}",
                    landmark="Near City Mall",
                    preferred_language="english",
                )
                session.add(c)
                customers.append(c)
            session.flush()

            visits = [
                Visit(customer_id=customers[0].id, scheduled_date=test_date, time_slot="09:00-11:00", appliance_type="AC", status="scheduled"),
                Visit(customer_id=customers[1].id, scheduled_date=test_date, time_slot="09:00-11:00", appliance_type="AC", status="scheduled"),
                Visit(customer_id=customers[2].id, scheduled_date=test_date, time_slot="09:00-11:00", appliance_type="AC", status="scheduled"),
                Visit(customer_id=customers[3].id, scheduled_date=test_date, time_slot="11:00-13:00", appliance_type="AC", status="scheduled"),
                Visit(customer_id=customers[4].id, scheduled_date=test_date, time_slot="14:00-16:00", appliance_type="Washing Machine", status="scheduled"),
                Visit(customer_id=customers[5].id, scheduled_date=test_date, time_slot="16:00-18:00", appliance_type="AC", status="scheduled"),
                Visit(customer_id=customers[6].id, scheduled_date=test_date, time_slot="11:00-13:00", appliance_type="Refrigerator", status="scheduled"),
                Visit(customer_id=customers[7].id, scheduled_date=test_date, time_slot="14:00-16:00", appliance_type="AC", status="scheduled"),
                Visit(customer_id=customers[8].id, scheduled_date=test_date, time_slot="16:00-18:00", appliance_type="Geyser", status="scheduled"),
            ]
            session.add_all(visits)
            session.flush()
            visit_ids.extend([v.id for v in visits])

            wl = WaitingListEntry(
                customer_id=customers[8].id,
                appliance_type="AC",
                issue_description="AC filter clean",
                preferred_date=test_date,
                preferred_slot="09:00-11:00",
                status="waiting",
            )
            session.add(wl)
            session.flush()
            wl_ids.append(wl.id)
            session.commit()

            wf = VoiceAgentWorkflow(session, persist_mongo=True)

            # TC1: Presses 7 (invalid key -> retry, then pause)
            s1 = wf.run_turn(visit_id=visits[0].id, thread_id="p7-tc1", dtmf_input="7")
            print("TC1 (press 7):", s1["current_step"], "| status:", s1["status"], "| retries:", s1["retry_count"])
            assert s1["status"] == "awaiting_input" and s1["retry_count"] == 1

            # TC2: No answer x3 -> retry limit triggers human handoff
            wf.run_turn(visit_id=visits[1].id, thread_id="p7-tc2", no_answer=True)
            wf.run_turn(visit_id=visits[1].id, thread_id="p7-tc2", no_answer=True)
            s2 = wf.run_turn(visit_id=visits[1].id, thread_id="p7-tc2", no_answer=True)
            print("TC2 (no answer x3):", s2["current_step"], "| status:", s2["status"], "| reason:", s2["handoff_reason"])
            assert s2["current_step"] == "human_handoff" and s2["status"] == "escalated_human"

            # TC3: Presses 1, then says won't be home -> calling -> decision (waiting list backfill)
            s3a = wf.run_turn(visit_id=visits[2].id, thread_id="p7-tc3", dtmf_input="1")
            s3b = wf.run_turn(visit_id=visits[2].id, thread_id="p7-tc3", raw_message="Actually I will not be home tomorrow")
            dec3 = s3b.get("decision_result") or {}
            print("TC3 (1 -> not home):", s3a["status"], "->", dec3.get("outcome"), "| repl:", dec3.get("replacement_visit_id"))
            assert dec3.get("outcome") == "waiting_list_assigned"
            if dec3.get("replacement_visit_id"):
                visit_ids.append(dec3["replacement_visit_id"])

            # TC4: Vague time input -> detail pauses with clarification
            s4 = wf.run_turn(visit_id=visits[3].id, thread_id="p7-tc4", raw_message="Come sometime after lunch, maybe.")
            print("TC4 (vague):", s4["current_step"], "| status:", s4["status"], "| awaiting:", s4["awaiting_customer_input"])
            assert s4["current_step"] == "detail" and s4["awaiting_customer_input"] is True

            # TC6: Burning smell -> detail -> immediate human handoff
            s6 = wf.run_turn(visit_id=visits[4].id, thread_id="p7-tc6", raw_message="There is a burning smell from my washing machine!")
            print("TC6 (burning smell):", s6["current_step"], "| status:", s6["status"], "| urgency:", s6["urgency_flag"])
            assert s6["current_step"] == "human_handoff" and s6["urgency_flag"] is True

            # TC7: Unknown repair price -> live RAG -> human handoff
            s7 = wf.run_turn(visit_id=visits[6].id, thread_id="p7-tc7", raw_message="How much does commercial wine cooler compressor replacement cost?")
            print("TC7 (unknown price RAG):", s7["current_step"], "| status:", s7["status"])
            assert s7["current_step"] == "human_handoff" and s7["rag_result"]["needs_human_escalation"] is True

            # Known FAQ via RAG -> answered directly without handoff
            s_faq = wf.run_turn(visit_id=visits[6].id, thread_id="p7-faq", raw_message="What is your warranty policy?")
            print("RAG_FAQ:", s_faq["current_step"], "| status:", s_faq["status"], "| from_ctx:", s_faq["rag_result"]["answered_from_context"])
            assert s_faq["current_step"] == "rag" and s_faq["rag_result"]["answered_from_context"] is True

            # TC8: Do not call me again -> stops immediately & blocks next turn
            s8a = wf.run_turn(visit_id=visits[7].id, thread_id="p7-tc8", raw_message="Do not call me again.")
            s8b = wf.run_turn(visit_id=visits[7].id, thread_id="p7-tc8", dtmf_input="1")
            print("TC8 (DNC):", s8a["status"], "| follow-up blocked:", s8b.get("do_not_call"), "| next step:", s8b.get("current_step"))
            assert s8a["status"] == "stopped_dnc" and s8b.get("do_not_call") is True

            # Happy path: Press 1 -> complete details -> decision assigned -> resume does NOT double-schedule
            s_ok1 = wf.run_turn(visit_id=visits[5].id, thread_id="p7-happy", dtmf_input="1")
            s_ok2 = wf.run_turn(
                visit_id=visits[5].id,
                thread_id="p7-happy",
                raw_message="My AC is not cooling. Landmark is City Mall. Please come 16:00-18:00.",
            )
            sched_id_1 = (s_ok2.get("decision_result") or {}).get("schedule_id")
            # Resume same thread with extra benign message -> scheduling_completed stays True
            s_ok3 = wf.run_turn(
                visit_id=visits[5].id,
                thread_id="p7-happy",
                raw_message="My AC is not cooling. Landmark is City Mall. Please come 16:00-18:00.",
            )
            print("HAPPY_PATH:", s_ok1["status"], "->", s_ok2["status"], "| sched_id:", sched_id_1, "| sched_completed:", s_ok3["scheduling_completed"])
            assert s_ok2["status"] == "completed" and sched_id_1 is not None
            assert s_ok3["scheduling_completed"] is True

            # TC5: Request already-full 09:00-11:00 slot (fill remaining AC slot first, then request 09:00-11:00)
            v_fill = visits[8]
            v_fill.appliance_type = "AC"
            v_fill.time_slot = "09:00-11:00"
            v_fill.status = "confirmed"
            session.commit()
            d_fill = wf.decision_agent.process_visit(session, v_fill.id)
            assert d_fill.outcome == "assigned"

            # Now visits[0] (AC, 09:00-11:00) tries to confirm & schedule -> both AC techs busy!
            visits[0].status = "confirmed"
            session.commit()
            s5 = wf.run_turn(
                visit_id=visits[0].id,
                thread_id="p7-tc5",
                raw_message="My AC is not cooling. Landmark is City Mall. Please come 09:00-11:00.",
            )
            dec5 = s5.get("decision_result") or {}
            print("TC5 (full slot):", s5["current_step"], "| outcome:", dec5.get("outcome"), "| alts:", [a["time_slot"] for a in dec5.get("suggested_alternatives", [])])
            assert s5["current_step"] == "human_handoff" and dec5.get("outcome") == "full_slot_alternatives"

            print("ALL PHASE 7 INTEGRATED GRAPH TESTS PASSED!")
        finally:
            if visit_ids:
                call_col.delete_many({"visit_id": {"$in": visit_ids}})
                detail_col.delete_many({"visit_id": {"$in": visit_ids}})
                dec_col.delete_many({"visit_id": {"$in": visit_ids}})
            for sr in session.scalars(select(FinalSchedule).where(FinalSchedule.scheduled_date == test_date)).all():
                session.delete(sr)
            session.flush()
            for cr in session.scalars(select(CallResponse).where(CallResponse.visit_id.in_(visit_ids))).all():
                session.delete(cr)
            session.flush()
            for wl_id in wl_ids:
                wrow = session.get(WaitingListEntry, wl_id)
                if wrow:
                    session.delete(wrow)
            session.flush()
            for vid in visit_ids:
                vrow = session.get(Visit, vid)
                if vrow:
                    session.delete(vrow)
            session.flush()
            for c in customers:
                crow = session.get(Customer, c.id)
                if crow:
                    session.delete(crow)
            session.commit()

        counts = {
            "customers": session.scalar(select(func.count()).select_from(Customer)),
            "technicians": session.scalar(select(func.count()).select_from(Technician)),
            "visits": session.scalar(select(func.count()).select_from(Visit)),
            "waiting_list": session.scalar(select(func.count()).select_from(WaitingListEntry)),
            "final_schedule": session.scalar(select(func.count()).select_from(FinalSchedule)),
        }
        print("CLEAN_SEED_COUNTS:", counts)


if __name__ == "__main__":
    main()
