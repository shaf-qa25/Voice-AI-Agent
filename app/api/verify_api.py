"""Reusable live verification suite for Phase 8 FastAPI Backend API."""

import time
from datetime import date, timedelta

from fastapi.testclient import TestClient
from langchain_core.tracers.langchain import wait_for_all_tracers
from sqlalchemy import func, select, text

from app.db.models import CallResponse, Customer, FinalSchedule, Technician, Visit, WaitingListEntry
from app.db.mongo import (
    get_agent_decision_logs_collection,
    get_call_transcripts_collection,
    get_extracted_details_collection,
)
from app.db.postgres import get_engine, get_session_factory
from app.main import app


def main() -> None:
    test_date = date.today() + timedelta(days=60)
    thread_id = "p8-api-verify-thread-1"
    call_col = get_call_transcripts_collection()
    detail_col = get_extracted_details_collection()
    dec_col = get_agent_decision_logs_collection()

    with get_session_factory()() as s:
        c1 = Customer(name="Phase8 Temp 1", phone="+910000440001", address="Temp Road 1", landmark="City Mall", preferred_language="english")
        c2 = Customer(name="Phase8 Temp 2", phone="+910000440002", address="Temp Road 2", landmark="Metro Gate 2", preferred_language="english")
        s.add_all([c1, c2])
        s.flush()
        v1 = Visit(customer_id=c1.id, scheduled_date=test_date, time_slot="14:00-16:00", appliance_type="AC", status="scheduled")
        v2 = Visit(customer_id=c2.id, scheduled_date=test_date, time_slot="11:00-13:00", appliance_type="Washing Machine", issue_description="Burning smell", status="escalated", priority="urgent")
        s.add_all([v1, v2])
        s.commit()
        c1_id, c2_id, v1_id, v2_id = c1.id, c2.id, v1.id, v2.id

    try:
        with TestClient(app) as client:
            # 1. /health and /api/health
            r_h = client.get("/health")
            r_ah = client.get("/api/health")
            print("1. HEALTH:", r_h.status_code, "| API_HEALTH:", r_ah.status_code, r_ah.json())
            assert r_h.status_code == 200 and r_ah.status_code == 200
            assert r_ah.json()["status"] == "healthy"

            # 2. Customers list, detail, invalid ID
            rc = client.get("/api/customers?limit=5&offset=0")
            rc_one = client.get(f"/api/customers/{c1_id}")
            rc_404 = client.get("/api/customers/999999")
            print("2. CUSTOMERS:", rc.status_code, "total=", rc.json()["total"], "| one:", rc_one.status_code, "| 404:", rc_404.status_code)
            assert rc.status_code == 200 and rc_one.status_code == 200 and rc_404.status_code == 404

            # 3. Visits list, filters, detail, invalid ID
            rv = client.get(f"/api/visits?scheduled_date={test_date.isoformat()}&status=scheduled")
            rv_one = client.get(f"/api/visits/{v1_id}")
            rv_404 = client.get("/api/visits/999999")
            print("3. VISITS:", rv.status_code, "filtered=", rv.json()["total"], "| one:", rv_one.status_code, "| 404:", rv_404.status_code)
            assert rv.status_code == 200 and rv.json()["total"] == 1 and rv_one.status_code == 200 and rv_404.status_code == 404

            # 4. Technicians list & availability
            rt = client.get("/api/technicians")
            tech_id = rt.json()[0]["id"]
            rt_av = client.get(f"/api/technicians/{tech_id}/availability?scheduled_date={test_date.isoformat()}")
            print("4. TECHNICIANS:", rt.status_code, "count=", len(rt.json()), "| avail:", rt_av.status_code, "slots=", len(rt_av.json()["slots"]))
            assert rt.status_code == 200 and rt_av.status_code == 200

            # 5. Waiting list APIs
            rw = client.get("/api/waiting-list?status=waiting")
            wl_id = rw.json()[0]["id"]
            rw_one = client.get(f"/api/waiting-list/{wl_id}")
            print("5. WAITING_LIST:", rw.status_code, "count=", len(rw.json()), "| one:", rw_one.status_code)
            assert rw.status_code == 200 and rw_one.status_code == 200

            # 6 & 7. Multi-turn workflow via API (turn 1: DTMF 1 -> turn 2: complete details -> turn 3: duplicate resume)
            w1 = client.post("/api/workflow/turn", json={
                "customer_id": c1_id,
                "visit_id": v1_id,
                "thread_id": thread_id,
                "customer_input": "1",
                "input_type": "dtmf",
            })
            print("6. WORKFLOW_TURN1:", w1.status_code, "| step:", w1.json()["current_step"], "| status:", w1.json()["status"])
            assert w1.status_code == 200 and w1.json()["awaiting_customer_input"] is True

            w2 = client.post("/api/workflow/turn", json={
                "customer_id": c1_id,
                "visit_id": v1_id,
                "thread_id": thread_id,
                "customer_input": "My AC is not cooling. Landmark is City Mall. Please come 14:00-16:00.",
                "input_type": "free_text",
            })
            print("7. WORKFLOW_TURN2:", w2.status_code, "| step:", w2.json()["current_step"], "| status:", w2.json()["status"], "| sched_done:", w2.json()["scheduling_completed"])
            assert w2.status_code == 200 and w2.json()["scheduling_completed"] is True

            # Duplicate resume check
            w3 = client.post("/api/workflow/turn", json={
                "customer_id": c1_id,
                "visit_id": v1_id,
                "thread_id": thread_id,
                "customer_input": "My AC is not cooling. Landmark is City Mall. Please come 14:00-16:00.",
                "input_type": "free_text",
            })
            assert w3.status_code == 200 and w3.json()["scheduling_completed"] is True

            # 8 & 9. Invalid IDs & mismatched customer_id/visit_id
            w_bad_cust = client.post("/api/workflow/turn", json={"customer_id": 999999, "visit_id": v1_id, "thread_id": "bad", "customer_input": "1", "input_type": "dtmf"})
            w_bad_visit = client.post("/api/workflow/turn", json={"customer_id": c1_id, "visit_id": 999999, "thread_id": "bad", "customer_input": "1", "input_type": "dtmf"})
            w_mismatch = client.post("/api/workflow/turn", json={"customer_id": c2_id, "visit_id": v1_id, "thread_id": "bad", "customer_input": "1", "input_type": "dtmf"})
            print("8-9. VALIDATION:", w_bad_cust.status_code, w_bad_visit.status_code, w_mismatch.status_code)
            assert w_bad_cust.status_code == 404 and w_bad_visit.status_code == 404 and w_mismatch.status_code == 400

            # 10 & 11. RAG known FAQ & unknown price
            rag_ok = client.post("/api/rag/query", json={"question": "What is your warranty policy?"})
            rag_unk = client.post("/api/rag/query", json={"question": "How much does commercial wine cooler compressor replacement cost?"})
            print("10. RAG_KNOWN:", rag_ok.status_code, "| from_ctx:", rag_ok.json()["answered_from_context"], "| escalate:", rag_ok.json()["escalation_required"])
            print("11. RAG_UNKNOWN:", rag_unk.status_code, "| from_ctx:", rag_unk.json()["answered_from_context"], "| escalate:", rag_unk.json()["escalation_required"])
            assert rag_ok.status_code == 200 and rag_ok.json()["answered_from_context"] is True
            assert rag_unk.status_code == 200 and rag_unk.json()["escalation_required"] is True

            # 12. Schedule retrieval & idempotent schedule build
            rs_build = client.post("/api/schedule/build", json={"scheduled_date": test_date.isoformat()})
            rs_get = client.get(f"/api/schedule?scheduled_date={test_date.isoformat()}")
            print("12. SCHEDULE:", rs_build.status_code, "| rows:", len(rs_get.json()), "| expected: 1")
            assert rs_build.status_code == 200 and rs_get.status_code == 200 and len(rs_get.json()) == 1

            # 13. Human review list & detail
            rh_list = client.get("/api/human-review")
            rh_det = client.get(f"/api/human-review/{v2_id}")
            print("13. HUMAN_REVIEW:", rh_list.status_code, "count=", len(rh_list.json()), "| detail:", rh_det.status_code)
            assert rh_list.status_code == 200 and rh_det.status_code == 200

            # 14. Invalid payload validation (422)
            r_422 = client.post("/api/workflow/turn", json={"customer_id": -1, "visit_id": v1_id, "thread_id": "", "input_type": "invalid"})
            print("14. INVALID_PAYLOAD:", r_422.status_code)
            assert r_422.status_code == 422

            # Flush LangSmith background tracer
            wait_for_all_tracers()
            time.sleep(1)

            # 16. Verify PostgresSaver checkpoint row exists from API calls
            with get_engine().connect() as conn:
                ckpt = conn.execute(text("SELECT COUNT(*) FROM checkpoints WHERE thread_id = :t"), {"t": thread_id}).scalar()
            print("16. CHECKPOINTS_FROM_API:", ckpt)
            assert ckpt and ckpt > 0

            # Print sample JSON for final report
            print("\nSAMPLE_WORKFLOW_RESPONSE:", w2.json())
            print("ALL PHASE 8 API VERIFICATION CHECKS PASSED!")
    finally:
        with get_engine().begin() as conn:
            for tbl in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
                conn.execute(text(f"DELETE FROM {tbl} WHERE thread_id = :t"), {"t": thread_id})
        call_col.delete_many({"visit_id": {"$in": [v1_id, v2_id]}})
        detail_col.delete_many({"visit_id": {"$in": [v1_id, v2_id]}})
        dec_col.delete_many({"visit_id": {"$in": [v1_id, v2_id]}})
        with get_session_factory()() as s:
            for sr in s.scalars(select(FinalSchedule).where(FinalSchedule.scheduled_date == test_date)).all():
                s.delete(sr)
            s.flush()
            for cr in s.scalars(select(CallResponse).where(CallResponse.visit_id.in_([v1_id, v2_id]))).all():
                s.delete(cr)
            s.flush()
            for vid in (v1_id, v2_id):
                vr = s.get(Visit, vid)
                if vr:
                    s.delete(vr)
            s.flush()
            for cid in (c1_id, c2_id):
                cr = s.get(Customer, cid)
                if cr:
                    s.delete(cr)
            s.commit()

            counts = {
                "customers": s.scalar(select(func.count()).select_from(Customer)),
                "technicians": s.scalar(select(func.count()).select_from(Technician)),
                "visits": s.scalar(select(func.count()).select_from(Visit)),
                "waiting_list": s.scalar(select(func.count()).select_from(WaitingListEntry)),
                "final_schedule": s.scalar(select(func.count()).select_from(FinalSchedule)),
            }
            print("CLEAN_SEED_COUNTS:", counts)


if __name__ == "__main__":
    main()
