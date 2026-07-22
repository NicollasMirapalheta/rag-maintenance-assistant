"""POST /ask - the question-answering endpoint."""

from __future__ import annotations

import time

import structlog
from fastapi import APIRouter

from app.rag.embed import OpenAIEmbeddings
from app.rag.generate import AnthropicGenerator, refusal
from app.rag.retrieve import above_floor, search
from app.schemas import AskRequest, AskResponse, Citation, Usage

logger = structlog.get_logger()

router = APIRouter(tags=["rag"])

_embeddings = OpenAIEmbeddings()
_generator = AnthropicGenerator()


@router.post("/ask", response_model=AskResponse)
async def ask(request: AskRequest) -> AskResponse:
    """Answer a question from the indexed manuals.

    Anti-hallucination runs in two layers. First the score floor: if the best chunk is
    too dissimilar, the answer is a refusal and the LLM is never called - deterministic,
    and one fewer billable request. Second the prompt, plus the rule in the generator
    that an uncited affirmative answer is downgraded to a refusal.
    """
    started = time.perf_counter()

    query_vector = await _embeddings.embed_one(request.question)
    chunks = await search(query_vector, top_k=request.top_k, document_ids=request.document_ids)

    if not above_floor(chunks):
        best = chunks[0].score if chunks else None
        logger.info("refused_below_score_floor", question=request.question, best_score=best)
        answer = refusal(_generator.model, _generator.provider)
    else:
        answer = await _generator.generate(request.question, chunks)

    latency_ms = int((time.perf_counter() - started) * 1000)
    logger.info(
        "ask_completed",
        found=answer.found,
        citations=len(answer.citations),
        provider=answer.provider,
        latency_ms=latency_ms,
    )

    return AskResponse(
        answer=answer.text,
        found=answer.found,
        citations=[
            Citation(
                document_id=c.document_id,
                filename=c.filename,
                page=c.page,
                section_title=c.section_title,
                cited_text=c.cited_text,
                score=round(c.score, 4),
            )
            for c in answer.citations
        ],
        model=answer.model,
        provider=answer.provider,
        usage=Usage(input_tokens=answer.input_tokens, output_tokens=answer.output_tokens),
        latency_ms=latency_ms,
    )
