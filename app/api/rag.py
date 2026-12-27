from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencies import get_db, get_rag_service
from app.rag.service import RAGService
from app.schemas.api import RagApiRequest, RagApiResponse
from app.schemas.rag import RagQueryInput

router = APIRouter(prefix="/rag", tags=["RAG Knowledge"])


@router.post("/query", response_model=RagApiResponse)
def query_rag(
    payload: RagApiRequest,
    db: Session = Depends(get_db),
    rag_service: RAGService = Depends(get_rag_service),
) -> RagApiResponse:
    """Answer FAQ/price questions strictly from Neon pgvector knowledge base."""
    result = rag_service.answer_question(
        db,
        RagQueryInput(
            question=payload.question,
            top_k=payload.top_k,
            language=payload.language,
        ),
    )
    return RagApiResponse(
        question=result.question,
        answer=result.answer,
        answered_from_context=result.answered_from_context,
        escalation_required=result.needs_human_escalation,
        escalation_reason=result.reason if result.needs_human_escalation else None,
        top_similarity=result.top_similarity,
        sources=[s.model_dump() for s in result.sources],
    )
