from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_db, workflow_with_session
from app.db.models import Customer, Visit
from app.schemas.api import WorkflowTurnRequest, WorkflowTurnResponse
from app.schemas.decision import SlotAlternative

router = APIRouter(prefix="/workflow", tags=["Workflow"])


def _derive_next_action(state: dict) -> str:
    if state.get("do_not_call"):
        return "stop_contact"
    if state.get("human_handoff_required") or state.get("status") == "escalated_human":
        return "human_review"
    if state.get("awaiting_customer_input"):
        return "await_customer_input"
    if state.get("scheduling_completed"):
        return "none"
    return "continue"


@router.post("/turn", response_model=WorkflowTurnResponse)
def run_workflow_turn(
    payload: WorkflowTurnRequest,
    db: Session = Depends(get_db),
) -> WorkflowTurnResponse:
    """Execute one stateful multi-turn step in the LangGraph Voice Agent workflow."""
    customer = db.get(Customer, payload.customer_id)
    if not customer:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found.")

    visit = db.get(Visit, payload.visit_id)
    if not visit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Visit not found.")

    if visit.customer_id != customer.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Visit does not belong to the supplied customer_id.",
        )

    dtmf_input: str | None = None
    raw_message: str | None = None
    faq_question: str | None = None
    no_answer = False

    if payload.input_type == "dtmf":
        dtmf_input = (payload.customer_input or "").strip() or None
    elif payload.input_type == "no_answer":
        no_answer = True
    elif payload.input_type == "faq":
        faq_question = (payload.customer_input or "").strip() or None
        if not faq_question:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="customer_input is required when input_type is 'faq'.",
            )
    else:
        raw_message = (payload.customer_input or "").strip() or None

    with workflow_with_session(db) as wf:
        state = wf.run_turn(
            visit_id=visit.id,
            thread_id=payload.thread_id,
            dtmf_input=dtmf_input,
            raw_message=raw_message,
            faq_question=faq_question,
            no_answer=no_answer,
            preferred_language=payload.language,
        )

    detail_res = state.get("detail_result") or {}
    decision_res = state.get("decision_result") or None
    rag_res = state.get("rag_result") or None

    raw_alts = (decision_res or {}).get("suggested_alternatives") or []
    alternatives = [SlotAlternative.model_validate(a) for a in raw_alts]

    return WorkflowTurnResponse(
        thread_id=payload.thread_id,
        visit_id=visit.id,
        customer_id=customer.id,
        status=str(state.get("status") or "unknown"),
        current_step=str(state.get("current_step") or "unknown"),
        agent_message=str(state.get("response_message") or ""),
        next_action_required=_derive_next_action(state),
        awaiting_customer_input=bool(state.get("awaiting_customer_input")),
        scheduling_completed=bool(state.get("scheduling_completed")),
        extracted_details=detail_res.get("extracted") if detail_res else None,
        scheduling_result=decision_res,
        rag_result=rag_res,
        escalation_required=bool(state.get("human_handoff_required")),
        escalation_reason=state.get("handoff_reason"),
        alternatives=alternatives,
    )
