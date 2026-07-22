"""/health through the real startup path.

The unit tests use a bare TestClient, which does not run the lifespan, so they can
only observe the un-started pool. This exercises the wiring an actual deployment
uses: lifespan opens the pool, /health reports "ok", shutdown closes it.
"""

import pytest
from fastapi.testclient import TestClient

from app import db
from app.config import settings
from app.main import app

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not settings.database_url, reason="DATABASE_URL not configured"),
]


def test_lifespan_opens_the_pool_and_health_reports_ok():
    with TestClient(app) as client:
        body = client.get("/health").json()

    assert body["status"] == "ok"
    assert body["database"] == "ok"


def test_pool_is_closed_after_shutdown():
    """A leaked pool would hold connections against Neon's free-tier compute budget."""
    with TestClient(app) as client:
        client.get("/health")

    assert db._pool is None
