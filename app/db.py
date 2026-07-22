"""Pooled database access with the pgvector type registered.

A pool rather than per-request connections: round-trip latency to us-east-1 is
~159 ms and a fresh TLS handshake on every request would multiply that.

`min_size` defaults to 0 deliberately. Neon's free tier suspends the compute after
a few minutes of inactivity, and holding an idle connection open can keep it awake
and burn the compute allowance. The cost is a slower first request after an idle
period, which is already a documented caveat of the free tier.
"""

from __future__ import annotations

import asyncio
import contextlib
import sys
from collections.abc import AsyncIterator

import structlog
from pgvector.psycopg import register_vector_async
from psycopg_pool import AsyncConnectionPool

from app.config import settings

# psycopg's async mode cannot run on Windows' default ProactorEventLoop; it raises
# rather than degrading, so every query fails with an error that points nowhere near
# the cause. Local development only - Linux deployments already use a selector loop.
# Lives here rather than in an entrypoint so that every consumer of the database
# (the API, the ingestion CLI, tests) gets it by importing this module.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

logger = structlog.get_logger()

_pool: AsyncConnectionPool | None = None


async def _configure(conn) -> None:
    """Per-connection setup. Registers `vector` so it round-trips as a Python list."""
    await register_vector_async(conn)


def build_pool(dsn: str | None = None, min_size: int = 0, max_size: int = 5):
    """Construct an unopened pool. Caller opens it - see `open_pool`."""
    return AsyncConnectionPool(
        conninfo=dsn or settings.database_url,
        min_size=min_size,
        max_size=max_size,
        configure=_configure,
        open=False,
    )


async def open_pool() -> AsyncConnectionPool:
    global _pool
    if _pool is None:
        _pool = build_pool()
        await _pool.open()
        logger.info("db_pool_opened")
    return _pool


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None
        logger.info("db_pool_closed")


def get_pool() -> AsyncConnectionPool:
    if _pool is None:
        raise RuntimeError("database pool is not open; call open_pool() during startup")
    return _pool


@contextlib.asynccontextmanager
async def connection() -> AsyncIterator:
    """Borrow a connection from the pool for the duration of the block."""
    async with get_pool().connection() as conn:
        yield conn


async def healthcheck() -> str:
    """Reachability for /health. Never raises - the endpoint must always answer.

    Distinguishes three failures that are easy to confuse:
      not_configured - no DATABASE_URL
      not_started    - configured, but the pool was never opened (a startup-wiring
                       bug, not a database problem; reporting it as "unreachable"
                       sends people to debug the network for nothing)
      unreachable    - pool is open but the database did not answer
    """
    if not settings.database_url:
        return "not_configured"
    if _pool is None:
        return "not_started"
    try:
        async with connection() as conn, conn.cursor() as cur:
            await cur.execute("SELECT 1")
            await cur.fetchone()
    except Exception as exc:
        logger.warning("database_health_check_failed", error=str(exc))
        return "unreachable"
    return "ok"
