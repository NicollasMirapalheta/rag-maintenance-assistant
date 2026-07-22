"""Request and response models for the public API."""

from __future__ import annotations

from pydantic import BaseModel, Field


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000, examples=["What is the coupling torque?"])
    document_ids: list[str] | None = Field(
        default=None,
        description="Restrict the search to these documents. Omit to search everything.",
    )
    top_k: int | None = Field(default=None, ge=1, le=20, description="Chunks to retrieve.")


class Citation(BaseModel):
    """A source span the API resolved - not text the model wrote."""

    document_id: str
    filename: str
    page: int
    section_title: str | None
    cited_text: str = Field(description="The exact span from the source document.")
    score: float = Field(description="Cosine similarity of the chunk to the question.")


class Usage(BaseModel):
    input_tokens: int
    output_tokens: int


class AskResponse(BaseModel):
    answer: str
    found: bool = Field(
        description=(
            "False when the manuals do not cover the question. An explicit field so "
            "clients never have to detect a refusal by parsing prose."
        )
    )
    citations: list[Citation]
    model: str
    provider: str
    usage: Usage
    latency_ms: int
