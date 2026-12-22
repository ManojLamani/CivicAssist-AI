from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from test_admin_status import account

from app.community_models import AuditEvent
from app.models import User
from app.priority import guidance


def test_bootstrap_is_explicit_once_only_and_audited(auth_client, monkeypatch):
    from app.manage import bootstrap_admin

    client, connection = auth_client
    headers, identifier = account(client, connection, "first@example.com")
    _, other_id = account(client, connection, "second@example.com")
    monkeypatch.setattr("app.manage.get_engine", lambda: connection)
    bootstrap_admin("first@example.com")
    assert client.get("/api/v1/auth/me", headers=headers).json()["role_name"] == "administrator"
    with pytest.raises(ValueError, match="already exists"):
        bootstrap_admin("second@example.com")
    assert connection.scalar(select(User.role_name).where(User.id == other_id)) == "citizen"
    assert (
        connection.scalar(
            select(AuditEvent.actor_id).where(AuditEvent.action == "account.bootstrap")
        )
        == identifier
    )


def test_priority_rules_are_configurable_and_never_change_approved_decisions(monkeypatch):
    row = SimpleNamespace(
        category="roads",
        created_at=datetime.now(UTC) - timedelta(hours=100),
        status="submitted",
        approved_priority="low",
    )
    monkeypatch.setenv("PRIORITY_RULES_JSON", '{"review_after_hours":72}')
    assert guidance(row)["suggested_priority"] == "high"
    assert row.approved_priority == "low"
    row.status = "resolved"
    assert guidance(row)["suggested_priority"] == "normal"
    monkeypatch.setenv("PRIORITY_RULES_JSON", '{"high_categories":["roads"]}')
    assert guidance(row)["suggested_priority"] == "high"
    monkeypatch.setenv("PRIORITY_RULES_JSON", '{"review_after_hours":0}')
    with pytest.raises(ValueError):
        guidance(row)


def test_initial_catalog_is_closed_after_signup(auth_client, monkeypatch):
    from app.manage import CATALOG, import_sources

    client, connection = auth_client
    monkeypatch.setattr("app.manage.get_engine", lambda: connection)
    with pytest.raises(ValueError, match="bundled"):
        import_sources(None, "arbitrary.json")
    account(client, connection, "only@example.com")
    with pytest.raises(ValueError, match="closed"):
        import_sources(None, CATALOG)
    with pytest.raises(ValueError, match="administrator"):
        import_sources("only@example.com", CATALOG)
