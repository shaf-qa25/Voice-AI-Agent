from pydantic import BaseModel, Field


class RetrievedChunk(BaseModel):
    """A single retrieved knowledge-base chunk with cosine similarity score."""

    chunk_id: int
    source_doc: str
    section_title: str
    chunk_index: int
    content: str
    similarity: float = Field(..., ge=-1.0, le=1.0)


class RagQueryInput(BaseModel):
    """Input payload for querying the RAG knowledge assistant."""

    question: str = Field(..., min_length=1)
    top_k: int = Field(default=3, ge=1, le=10)
    min_similarity: float = Field(default=0.55, ge=0.0, le=1.0)
    language: str = Field(default="english")


class GroundedRagResponse(BaseModel):
    """Structured LLM output enforcing strict grounding on retrieved context."""

    answer: str = Field(..., description="Answer strictly supported by the retrieved context.")
    answered_from_context: bool = Field(
        ...,
        description="True ONLY if the retrieved context explicitly contains the requested answer or price.",
    )
    needs_human_escalation: bool = Field(
        ...,
        description="True if the exact answer or repair price is missing, ambiguous, or requires human confirmation.",
    )
    reason: str = Field(..., description="One-line reason explaining why the answer was grounded or escalated.")


class RagAnswerResult(BaseModel):
    """Full response returned by RAGService.answer_question."""

    question: str
    answer: str
    answered_from_context: bool
    needs_human_escalation: bool
    reason: str
    top_similarity: float
    sources: list[RetrievedChunk] = Field(default_factory=list)
    error_message: str | None = None
