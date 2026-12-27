"""Verification script for PostgresSaver persistence, restart-and-resume, isolation, and LangSmith config."""

from datetime import date, timedelta

from sqlalchemy import func, inspect, select, text

from app.db.models import CallResponse, Customer, FinalSchedule, Technician, Visit, WaitingListEntry
from app.db.mongo import (
    get_agent_decision_logs_collection,
    get_call_transcripts_collection,
    get_extracted_details_collection,
)
from app.db.postgres import get_engine, get_session_factory
from app.graph.checkpointer import PostgresCheckpointerManager
from app.graph.workflow import VoiceAgentWorkflow, configure_langsmith_env


def main() -> None:
    print("=== 1. LANGSMITH STATUS CHECK ===")
    ls = configure_langsmith_env()
    print("LANGSMITH_STATUS:", ls)

    test_date = date.today() + timedelta(days=50)
    thread_a = "p7-persist-test-A"
    thread_b = "p7-persist-test-B"

    call_col = get_call_transcripts_collection()
    detail_col = get_extracted_details_collection()
    dec_col = get_agent_decision_logs_collection()

    print("\n=== 2. POSTGRES CHECKPOINTER TABLE CHECK ===")
    mgr1 = PostgresCheckpointerManager()
    saver1 = mgr1.start()

    inspector = inspect(get_engine())
    all_tables = set(inspector.get_table_names())
    expected_ckpt = {"checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations"}
    found_ckpt = sorted(all_tables & expected_ckpt)
    print("CHECKPOINT_TABLES:", found_ckpt)
    assert expected_ckpt.issubset(all_tables), f"Missing checkpoint tables: {expected_ckpt - all_tables}"

    with get_session_factory()() as session:
        cust_a = Customer(name="P7 Persist A", phone="+910000660001", address="Addr A", landmark="Metro Gate 1", preferred_language="english")
        cust_b = Customer(name="P7 Persist B", phone="+910000660002", address="Addr B", landmark="City Park", preferred_language="english")
        session.add_all([cust_a, cust_b])
        session.flush()
        visit_a = Visit(customer_id=cust_a.id, scheduled_date=test_date, time_slot="09:00-11:00", appliance_type="AC", status="scheduled")
        visit_b = Visit(customer_id=cust_b.id, scheduled_date=test_date, time_slot="11:00-13:00", appliance_type="AC", status="scheduled")
        session.add_all([visit_a, visit_b])
        session.commit()

        try:
            # --- Instance 1: Run turn 1 (press 7 -> retry_count=1) and turn 2 (press 1 + complete -> scheduled) ---
            wf1 = VoiceAgentWorkflow(session, checkpointer=saver1, persist_mongo=True)
            s_a1 = wf1.run_turn(visit_id=visit_a.id, thread_id=thread_a, dtmf_input="7")
            print("THREAD_A_TURN1:", s_a1["current_step"], "| retry_count:", s_a1["retry_count"], "| status:", s_a1["status"])
            assert s_a1["retry_count"] == 1

            # Confirm checkpoint row actually exists in Neon PostgreSQL
            with get_engine().connect() as conn:
                ckpt_count = conn.execute(
                    text("SELECT COUNT(*) FROM checkpoints WHERE thread_id = :tid"),
                    {"tid": thread_a},
                ).scalar()
            print("POSTGRES_CHECKPOINTS_FOR_THREAD_A:", ckpt_count)
            assert ckpt_count and ckpt_count > 0

            # --- Simulate FULL SERVER RESTART ---
            mgr1.close()
            del wf1, saver1, mgr1

            # --- Instance 2: Brand-new pool & workflow resumes thread A ---
            mgr2 = PostgresCheckpointerManager()
            saver2 = mgr2.start()
            try:
                wf2 = VoiceAgentWorkflow(session, checkpointer=saver2, persist_mongo=True)
                # Confirm thread A recovers retry_count=1 on next invalid turn -> becomes 2!
                s_a2 = wf2.run_turn(visit_id=visit_a.id, thread_id=thread_a, dtmf_input="7")
                print("THREAD_A_AFTER_RESTART_RETRY:", s_a2["retry_count"], "| expected: 2")
                assert s_a2["retry_count"] == 2

                # Complete thread A scheduling
                s_a3 = wf2.run_turn(
                    visit_id=visit_a.id,
                    thread_id=thread_a,
                    dtmf_input="1",
                    raw_message="My AC is not cooling. Landmark is Metro Gate 1. Slot 09:00-11:00.",
                )
                sched_id = (s_a3.get("decision_result") or {}).get("schedule_id")
                print("THREAD_A_SCHEDULED:", s_a3["status"], "| sched_id:", sched_id, "| sched_completed:", s_a3["scheduling_completed"])
                assert s_a3["scheduling_completed"] is True and sched_id is not None

                # Resume thread A AGAIN with same complete message -> must NOT duplicate schedule!
                s_a4 = wf2.run_turn(
                    visit_id=visit_a.id,
                    thread_id=thread_a,
                    raw_message="My AC is not cooling. Landmark is Metro Gate 1. Slot 09:00-11:00.",
                )
                sched_rows_a = session.scalar(
                    select(func.count()).select_from(FinalSchedule).where(FinalSchedule.visit_id == visit_a.id)
                )
                print("THREAD_A_RESUMED_SCHEDULE_ROWS:", sched_rows_a, "| expected: 1")
                assert sched_rows_a == 1

                # Confirm thread B is completely isolated from thread A!
                s_b1 = wf2.run_turn(visit_id=visit_b.id, thread_id=thread_b, dtmf_input="7")
                print("THREAD_B_ISOLATED:", "retry_count=", s_b1["retry_count"], "| expected: 1 | sched_completed=", s_b1.get("scheduling_completed"))
                assert s_b1["retry_count"] == 1
                assert not s_b1.get("scheduling_completed")
            finally:
                mgr2.close()

            print("\nALL POSTGRES SAVER PERSISTENCE & ISOLATION TESTS PASSED!")
        finally:
            # Clean up checkpoints, Mongo docs, and temp Postgres rows
            with get_engine().begin() as conn:
                for tbl in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
                    conn.execute(text(f"DELETE FROM {tbl} WHERE thread_id IN (:a, :b)"), {"a": thread_a, "b": thread_b})
            call_col.delete_many({"visit_id": {"$in": [visit_a.id, visit_b.id]}})
            detail_col.delete_many({"visit_id": {"$in": [visit_a.id, visit_b.id]}})
            dec_col.delete_many({"visit_id": {"$in": [visit_a.id, visit_b.id]}})
            for sr in session.scalars(select(FinalSchedule).where(FinalSchedule.visit_id.in_([visit_a.id, visit_b.id]))).all():
                session.delete(sr)
            session.flush()
            for cr in session.scalars(select(CallResponse).where(CallResponse.visit_id.in_([visit_a.id, visit_b.id]))).all():
                session.delete(cr)
            session.flush()
            for v in (visit_a, visit_b):
                vr = session.get(Visit, v.id)
                if vr:
                    session.delete(vr)
            session.flush()
            for c in (cust_a, cust_b):
                cr = session.get(Customer, c.id)
                if cr:
                    session.delete(cr)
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
