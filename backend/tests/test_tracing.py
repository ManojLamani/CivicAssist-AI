import json
import os
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.main import app
from app.tracing import RequestTracingMiddleware, logger, server_error


@pytest.fixture
def events(caplog, monkeypatch):
    monkeypatch.setattr(logger, "handlers", [caplog.handler])
    return caplog


def test_request_id_is_exposed_and_logged_once(events):
    request_id = str(uuid4())
    response = TestClient(app).get(
        "/api/v1/health",
        headers={
            "X-Request-ID": request_id,
            "Origin": os.getenv("FRONTEND_URL", "http://localhost:3000"),
        },
    )
    assert response.headers["x-request-id"] == request_id
    assert "X-Request-ID" in response.headers["access-control-expose-headers"]
    [message] = events.messages
    row = json.loads(message)
    assert row["request_id"] == request_id
    assert row["status"] == 200 and row["method"] == "GET"
    assert row["route"] == "/api/v1/health" and row["duration_ms"] >= 0


def test_no_raw_request_data_and_uncaught_error_is_correlated(events):
    api = FastAPI()
    api.add_middleware(RequestTracingMiddleware)
    api.add_exception_handler(Exception, server_error)
    seen_ids = []

    @api.post("/reports/{identifier}")
    async def fail(request: Request):
        seen_ids.append(request.state.request_id)
        raise RuntimeError("private-error")

    response = TestClient(api, raise_server_exceptions=False).post(
        "/reports/private-id?token=private-query",
        headers={"Authorization": "Bearer private-token", "X-Request-ID": "private-header"},
        json={"description": "private-body"},
    )
    assert response.status_code == 500
    [message] = events.messages
    assert "private" not in message and "private" not in response.text
    row = json.loads(message)
    assert row["request_id"] == response.headers["x-request-id"]
    assert seen_ids == [row["request_id"]]
    assert UUID(row["request_id"]).version == 4
    assert row["route"] == "/reports/{identifier}"
    assert row["status"] == 500 and row["level"] == "ERROR"


def test_unmatched_and_early_rejections_have_distinct_ids(events):
    client = TestClient(app)
    missing = client.get("/private-path")
    rejected = client.post("/api/v1/auth/login", headers={"content-length": "30000000"})
    rows = [json.loads(message) for message in events.messages]
    assert [row["status"] for row in rows] == [404, 413]
    assert all(row["route"] is None for row in rows)
    assert [row["request_id"] for row in rows] == [
        missing.headers["x-request-id"],
        rejected.headers["x-request-id"],
    ]
    assert rows[0]["request_id"] != rows[1]["request_id"]
