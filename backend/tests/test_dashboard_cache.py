import os
from unittest.mock import Mock
from uuid import uuid4

import pytest
from redis import Redis, RedisError
from test_admin_status import account
from test_departments import change

from app import cache, community


@pytest.fixture
def store(monkeypatch):
    if not os.getenv("TEST_REDIS_URL"):
        pytest.skip("Set TEST_REDIS_URL to run dashboard cache tests")
    with Redis.from_url(os.environ["TEST_REDIS_URL"]) as client:
        monkeypatch.setattr(cache, "redis_client", lambda: client)
        monkeypatch.setattr(cache, "PREFIX", f"test:dashboard:{uuid4()}")
        monkeypatch.setattr(cache, "TTL", 30)
        yield client


def test_cache_is_scoped_and_invalidated_after_writes(auth_client, store, monkeypatch):
    client, connection = auth_client
    owner, _ = account(client, connection, "owner@example.com")
    other, _ = account(client, connection, "other@example.com")
    admin, _ = account(client, connection, "admin@example.com", "administrator")
    count = Mock(wraps=community.dashboard_stats)
    monkeypatch.setattr(community, "dashboard_stats", count)

    def dashboard(headers):
        response = client.get("/api/v1/dashboard", headers=headers)
        assert response.headers["cache-control"] == "no-store"
        return response.json()

    assert dashboard(owner) == dashboard(owner)
    assert count.call_count == 1
    assert dashboard(admin)["total"] == dashboard(other)["total"] == 0
    data = {
        "submission_id": str(uuid4()),
        "title": "Private report",
        "description": "Private description of a pothole",
        "category": "roads",
        "location": "Private address",
    }
    receipt = client.post("/api/v1/complaints", headers=owner, json=data).json()
    assert dashboard(owner)["unread"] == 1
    assert dashboard(admin)["total"] == 1
    assert dashboard(other)["total"] == 0
    assert count.call_count == 5
    assert client.post("/api/v1/complaints", headers=owner, json=data).status_code == 200
    notice = client.get("/api/v1/notifications", headers=owner).json()[0]
    client.patch(f"/api/v1/notifications/{notice['id']}/read", headers=owner)
    assert dashboard(owner)["unread"] == 0 and count.call_count == 5
    for key in store.scan_iter(f"{cache.PREFIX}:*"):
        assert 0 < store.ttl(key) <= 2 * cache.TTL
        if key.endswith(b":citizen"):
            assert store.ttl(key) <= cache.TTL
        assert b"Private" not in store.get(key)

    path = f"/api/v1/admin/complaints/{receipt['id']}"
    status = {"expected_status": "submitted", "status": "acknowledged", "note": "Reviewed."}
    assert client.patch(path + "/status", headers=admin, json=status).status_code == 200
    assert dashboard(owner)["statuses"] == {"acknowledged": 1}
    department = client.post(
        "/api/v1/admin/departments", headers=admin, json={"name": "Streets", "city": "Test City"}
    ).json()
    membership = f"/api/v1/admin/departments/{department['id']}/operators"
    operator = client.post(membership, headers=admin, json={"email": "other@example.com"}).json()
    assert dashboard(other)["total"] == 0
    assignment = {"expected_department_id": None, "department_id": department["id"]}
    assert client.patch(path + "/department", headers=admin, json=assignment).status_code == 200
    assert dashboard(other)["statuses"] == {"assigned": 1}
    assert change(client, headers=admin, original=department, name="Roads").status_code == 200
    assert dashboard(other)["departments"][0]["department"] == "Roads"
    client.delete(f"{membership}/{operator['id']}", headers=admin)
    assert dashboard(other)["total"] == 0


def test_invalidation_during_a_miss_cannot_restore_stale_results(store):
    def slow_read():
        cache.invalidate_dashboard()
        return {"total": 1}

    cache.cached_dashboard("staff", "administrator", slow_read)
    assert cache.cached_dashboard("staff", "administrator", lambda: {"total": 2}) == {"total": 2}


def test_cache_failure_does_not_block_reads_or_writes(monkeypatch):
    monkeypatch.setattr(cache, "TTL", 30)
    monkeypatch.setattr(cache, "redis_client", Mock(side_effect=RedisError()))
    assert cache.cached_dashboard("staff", "administrator", lambda: {"total": 1}) == {"total": 1}
    cache.invalidate_dashboard(uuid4())

    store = Mock()
    store.get.return_value = None
    store.set.side_effect = [None, RedisError()]
    monkeypatch.setattr(cache, "redis_client", lambda: store)
    load = Mock(return_value={"total": 2})
    assert cache.cached_dashboard("staff", "administrator", load) == {"total": 2}
    load.assert_called_once()
