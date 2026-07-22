"""Phase 0 smoke tests.

These also keep CI honest: pytest exits with code 5 when it collects zero tests,
which would fail the workflow before any real test exists.
"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_returns_200():
    response = client.get("/health")
    assert response.status_code == 200


def test_health_reports_version_and_status():
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["version"]


def test_health_reports_a_known_database_state():
    """Must answer even with no DATABASE_URL configured — /health never raises."""
    body = client.get("/health").json()
    assert body["database"] in {"ok", "not_configured", "unreachable"}


def test_health_reports_provider_credential_presence():
    providers = client.get("/health").json()["providers"]
    assert set(providers) == {"anthropic", "openai"}
    assert all(isinstance(v, bool) for v in providers.values())
