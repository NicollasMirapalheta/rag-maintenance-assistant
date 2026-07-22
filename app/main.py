"""FastAPI application entrypoint."""

import asyncio
import contextlib
import sys
from collections.abc import AsyncIterator

import structlog
from fastapi import FastAPI

from app import __version__, db
from app.config import settings

# psycopg's async mode cannot run on Windows' default ProactorEventLoop; it raises
# rather than degrading, so every query fails. Affects local development only - the
# Linux deployment already uses a selector loop. Must run before any loop is created,
# which is why it sits at import time rather than in a startup hook.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

logger = structlog.get_logger()


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Own the connection pool for the process lifetime.

    Opening per request would pay a TLS handshake on top of ~159 ms of round-trip
    latency every time. Startup tolerates an unreachable database so the service can
    boot and report its own degradation through /health rather than crash-looping.
    """
    if settings.database_url:
        try:
            await db.open_pool()
        except Exception as exc:
            logger.error("db_pool_open_failed", error=str(exc))
    try:
        yield
    finally:
        await db.close_pool()


app = FastAPI(
    title="Industrial Maintenance RAG Assistant",
    description=(
        "Answers technical questions about industrial equipment manuals, grounded strictly "
        "in the indexed documents, with source and page citations verified by the API."
    ),
    version=__version__,
    lifespan=lifespan,
)


@app.get("/health", tags=["ops"])
async def health() -> dict:
    """Liveness plus dependency reachability.

    `providers` reports whether credentials are present, not whether they are valid -
    validating them would cost a billable API call on every health check.
    """
    return {
        "status": "ok",
        "version": __version__,
        "database": await db.healthcheck(),
        "providers": {
            "anthropic": bool(settings.anthropic_api_key),
            "openai": bool(settings.openai_api_key),
        },
    }
