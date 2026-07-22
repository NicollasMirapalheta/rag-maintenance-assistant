"""FastAPI application entrypoint.

Phase 0: health check only. Ingestion and /ask arrive in Phases 1-2.
"""

import structlog
from fastapi import FastAPI

from app import __version__
from app.config import settings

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

    import psycopg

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
