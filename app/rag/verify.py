"""Live verification script for Phase 5 RAG Knowledge System."""

from sqlalchemy import func, select, text

from app.db.models import Customer, Technician, Visit, WaitingListEntry
from app.db.postgres import get_engine, get_session_factory
from app.rag.service import RAGService
from app.schemas.rag import RagQueryInput


def main() -> None:
    with get_engine().connect() as conn:
        dims = conn.execute(text("SELECT DISTINCT vector_dims(embedding) FROM knowledge_chunks")).scalars().all()
        idx_def = conn.execute(
            text(
                "SELECT indexdef FROM pg_indexes "
                "WHERE tablename = 'knowledge_chunks' AND indexname = 'ix_knowledge_chunks_embedding_hnsw'"
            )
        ).scalar()
        print(f"STORED_VECTOR_DIMS: {dims}")
        print(f"HNSW_INDEX: {idx_def}")

    service = RAGService()
    test_questions = [
        ("FAQ", "What is your warranty policy for repairs and spare parts?"),
        ("KNOWN_PRICE", "How much does AC gas refill cost?"),
        ("UNKNOWN_PRICE", "How much does commercial wine cooler compressor replacement cost?"),
        ("IRRELEVANT", "What is the weather in Tokyo tomorrow?"),
    ]

    with get_session_factory()() as session:
        for label, question in test_questions:
            result = service.answer_question(session, RagQueryInput(question=question))
            print(f"\n[{label}] Q: {question}")
            print(
                f"  top_sim: {result.top_similarity} | "
                f"from_context: {result.answered_from_context} | "
                f"escalate: {result.needs_human_escalation}"
            )
            print(f"  sources: {[src.section_title for src in result.sources]}")
            print(f"  answer: {result.answer}")
            print(f"  reason: {result.reason}")
            if result.error_message:
                print(f"  error: {result.error_message}")

        counts = {
            "customers": session.scalar(select(func.count()).select_from(Customer)),
            "technicians": session.scalar(select(func.count()).select_from(Technician)),
            "visits": session.scalar(select(func.count()).select_from(Visit)),
            "waiting_list": session.scalar(select(func.count()).select_from(WaitingListEntry)),
        }
        print(f"\nSEED_COUNTS_UNCHANGED: {counts}")


if __name__ == "__main__":
    main()
