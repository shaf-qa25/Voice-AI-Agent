import hashlib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class DocumentChunk:
    """Lightweight chunk with deterministic SHA-256 hash for idempotent ingestion."""

    source_doc: str
    section_title: str
    chunk_index: int
    content: str
    content_hash: str


def compute_content_hash(source_doc: str, content: str) -> str:
    payload = f"{source_doc}::{content.strip()}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def split_markdown_by_section(file_path: str | Path) -> list[DocumentChunk]:
    """Split a markdown knowledge document into clean ## section chunks."""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Knowledge document not found: {path}")

    raw_text = path.read_text(encoding="utf-8")
    source_doc = path.name
    chunks: list[DocumentChunk] = []

    current_title = "Overview"
    current_lines: list[str] = []

    def _flush() -> None:
        body = "\n".join(current_lines).strip()
        if not body:
            return
        full_content = f"{current_title}\n{body}" if current_title else body
        chunks.append(
            DocumentChunk(
                source_doc=source_doc,
                section_title=current_title,
                chunk_index=len(chunks),
                content=full_content,
                content_hash=compute_content_hash(source_doc, full_content),
            )
        )

    for line in raw_text.splitlines():
        if line.startswith("## "):
            _flush()
            current_title = line[3:].strip()
            current_lines = []
        elif line.startswith("# "):
            # Skip top-level document heading
            continue
        else:
            current_lines.append(line)

    _flush()
    return chunks
