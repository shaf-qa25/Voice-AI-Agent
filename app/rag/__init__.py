"""Neon pgvector RAG knowledge system (halfvec(3072) + gemini-embedding-001)."""

from app.rag.service import DEFAULT_KNOWLEDGE_DOC, RAGService

__all__ = ["DEFAULT_KNOWLEDGE_DOC", "RAGService"]
