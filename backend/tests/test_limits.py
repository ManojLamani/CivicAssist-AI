import os

from fastapi.testclient import TestClient

from app.main import app


class FakeRedis:
    def __init__(self):
        self.keys = {}

    def eval(self, script, count, key):
        self.keys[key] = self.keys.get(key, 0) + 1
        return self.keys[key]


def test_auth_rate_limit_and_cors(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    fake = FakeRedis()
    monkeypatch.setattr("app.limits.limit_store", lambda: fake)
    client = TestClient(app)
    for _ in range(10):
        assert client.post("/api/v1/auth/login", json={}).status_code == 422
    response = client.post(
        "/api/v1/auth/login",
        json={},
        headers={"Origin": os.getenv("FRONTEND_URL", "http://localhost:3000")},
    )
    assert response.status_code == 429 and response.headers["retry-after"] == "60"
    assert "access-control-allow-origin" in response.headers


def test_limiter_fails_closed_and_chunked_bodies_are_bounded(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")

    def unavailable():
        raise RuntimeError("test redis unavailable")

    monkeypatch.setattr("app.limits.limit_store", unavailable)
    assert TestClient(app).post("/api/v1/auth/login", json={}).status_code == 503
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")
    response = TestClient(app).post(
        "/api/v1/auth/login", content=iter([b"x" * (1024 * 1024), b"x"])
    )
    assert response.status_code == 413
