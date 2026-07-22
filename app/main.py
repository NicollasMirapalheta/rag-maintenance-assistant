"""FastAPI application entrypoint."""

import contextlib
from collections.abc import AsyncIterator

import structlog
from fastapi import FastAPI

# Importing db also installs the Windows selector event loop policy - see app/db.py.
from app import __version__, db
from app.config import settings
from app.routers import ask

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

app.include_router(ask.router)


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
