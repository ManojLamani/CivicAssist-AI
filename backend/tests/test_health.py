import os

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health():
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness_does_not_leak_dependency_errors(monkeypatch):
    def fail():
        raise RuntimeError("private configuration")

    monkeypatch.setattr("app.main.get_engine", fail)
    response = client.get("/api/v1/ready")
    assert response.status_code == 503
    assert response.json() == {"detail": "Service not ready"}


def test_cors():
    origin = os.getenv("FRONTEND_URL", "http://localhost:3000")
    allowed = client.get("/api/v1/health", headers={"Origin": origin})
    assert allowed.headers["access-control-allow-origin"] == origin
    denied = client.get("/api/v1/health", headers={"Origin": "https://untrusted.example"})
    assert "access-control-allow-origin" not in denied.headers
