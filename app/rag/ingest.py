"""CLI entry point to initialize pgvector halfvec(3072) schema and ingest the FAQ & price list."""

from app.db.postgres import get_session_factory
from app.rag.service import DEFAULT_KNOWLEDGE_DOC, RAGService


def main() -> None:
    service = RAGService()
    pgvec_version = service.ensure_schema()
    print(f"pgvector extension enabled (version={pgvec_version}), knowledge_chunks table ready.")

    with get_session_factory()() as session:
        summary = service.ingest_document(session, DEFAULT_KNOWLEDGE_DOC)
        print(f"Ingest summary: {summary}")


if __name__ == "__main__":
    main()
