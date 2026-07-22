"""FastAPI application entrypoint.

Phase 0: health check only. Ingestion and /ask arrive in Phases 1-2.
"""

import asyncio
import sys

import psycopg
import structlog
from fastapi import FastAPI

from app import __version__
from app.config import settings

# psycopg's async mode cannot run on Windows' default ProactorEventLoop; it raises
# rather than degrading, so every query fails. Affects local development only - the
# Linux deployment already uses a selector loop. Must run before any loop is created,
# which is why it sits at import time rather than in a startup hook.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

logger = structlog.get_logger()

app = FastAPI(
    title="Industrial Maintenance RAG Assistant",
    description=(
        "Answers technical questions about industrial equipment manuals, grounded strictly "
        "in the indexed documents, with source and page citations verified by the API."
    ),
    version=__version__,
)


async def _check_database() -> str:
    """Report database reachability without raising — /health must always answer."""
    if not settings.database_url:
        return "not_configured"

    try:
        conn = await psycopg.AsyncConnection.connect(settings.database_url, connect_timeout=5)
        async with conn:
            async with conn.cursor() as cur:
                await cur.execute("SELECT 1")
                await cur.fetchone()
    except Exception as exc:
        logger.warning("database_health_check_failed", error=str(exc))
        return "unreachable"
    return "ok"


@app.get("/health", tags=["ops"])
async def health() -> dict:
    """Liveness plus dependency reachability.

    `providers` reports whether credentials are present, not whether they are valid —
    validating them would cost a billable API call on every health check.
    """
    return {
        "status": "ok",
        "version": __version__,
        "database": await _check_database(),
        "providers": {
            "anthropic": bool(settings.anthropic_api_key),
            "openai": bool(settings.openai_api_key),
        },
    }
