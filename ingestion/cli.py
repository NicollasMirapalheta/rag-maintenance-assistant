"""Re-runnable ingestion: PDF(s) -> pages -> chunks -> embeddings -> pgvector.

    uv run python -m ingestion.cli data/raw/
    uv run python -m ingestion.cli data/raw/manual.pdf --force

Idempotent on file content, so running it twice does not duplicate the corpus.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

import structlog

from app.db import close_pool, open_pool
from app.rag.embed import OpenAIEmbeddings
from ingestion.chunk import chunk_pages
from ingestion.extract import extract, sha256_of
from ingestion.store import find_by_sha256, store

logger = structlog.get_logger()


def find_pdfs(target: Path) -> list[Path]:
    if target.is_dir():
        return sorted(target.glob("*.pdf"))
    return [target] if target.suffix.lower() == ".pdf" else []


def load_ocr():
    """Return an OCR callable, or None when Tesseract is unavailable.

    Missing OCR is not fatal: pages without a text layer are kept and simply yield
    little content. Failing the whole run over it would block ingesting digital PDFs
    on a machine that happens to lack the binary.
    """
    try:
        from ingestion.ocr import ocr_image
    except ImportError:
        logger.warning("ocr_unavailable", reason="ingestion.ocr not importable")
        return None
    return ocr_image


async def ingest_one(path: Path, provider: OpenAIEmbeddings, ocr, force: bool) -> None:
    # Check the content hash before doing any work. store() would catch a duplicate
    # anyway, but only after extraction and embedding have already been paid for -
    # on a scanned manual that is minutes of OCR plus a needless embedding bill on
    # every re-run.
    sha256 = sha256_of(path)
    if not force and await find_by_sha256(sha256):
        print(f"  skipped (already ingested) : {path.name}")
        return

    document = extract(path, ocr=ocr)
    chunks = chunk_pages(document.pages)

    if not chunks:
        logger.warning("no_chunks_produced", filename=document.filename)
        return

    embeddings = await provider.embed([c.content for c in chunks])
    result = await store(
        filename=document.filename,
        sha256=document.sha256,
        page_count=document.page_count,
        chunks=chunks,
        embeddings=embeddings,
        force=force,
    )

    if result.skipped:
        print(f"  skipped (already ingested) : {document.filename}")
    else:
        print(
            f"  ingested : {document.filename}  "
            f"{document.page_count} pages -> {result.chunk_count} chunks "
            f"({document.ocr_page_count} via OCR)"
        )


async def run(target: Path, force: bool) -> int:
    pdfs = find_pdfs(target)
    if not pdfs:
        print(f"no PDFs found at {target}", file=sys.stderr)
        return 1

    provider = OpenAIEmbeddings()
    ocr = load_ocr()

    await open_pool()
    try:
        print(f"ingesting {len(pdfs)} file(s) with {provider.model}")
        for pdf in pdfs:
            await ingest_one(pdf, provider, ocr, force)
    finally:
        await close_pool()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", type=Path, help="a PDF file, or a directory of PDFs")
    parser.add_argument(
        "--force",
        action="store_true",
        help="re-ingest even if the file's content hash is already indexed",
    )
    args = parser.parse_args()
    return asyncio.run(run(args.path, args.force))


if __name__ == "__main__":
    raise SystemExit(main())
