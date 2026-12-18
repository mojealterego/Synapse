from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from synapse_server.api import create_app
from synapse_server.config import Settings
from synapse_server.repository import SQLiteRepository
from synapse_server.service import OPERATOR_EFFECTS, SynapseService


@pytest.fixture()
def settings(tmp_path):
    return Settings(
        app_env="test",
        database_path=str(tmp_path / "synapse-test.sqlite3"),
        jwt_secret="test-secret-with-more-than-thirty-two-bytes",
        jwt_ttl_seconds=3600,
        cors_origins=("http://localhost",),
        rate_limit_requests=1000,
        rate_limit_window_seconds=60,
    )


@pytest.fixture()
def repository(settings):
    return SQLiteRepository(settings.database_path)


@pytest.fixture()
def service(repository, settings):
    return SynapseService(repository, jwt_secret=settings.jwt_secret, jwt_ttl_seconds=settings.jwt_ttl_seconds)


@pytest.fixture()
def app(settings, repository):
    return create_app(settings, repository)


@pytest.fixture()
def client(app):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def host_session(client):
    response = client.post("/v1/sessions", json={"display_name": "Host", "scenario_id": "HARMONY"})
    assert response.status_code == 201
    return response.json()


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def allowed_rule_payload(session: dict, *, name: str = "Test law", trigger: str = "ALWAYS") -> dict:
    operator = session["private_view"]["operator"]
    effect = sorted(OPERATOR_EFFECTS[operator])[0]
    if operator == "TIME":
        trigger, cooldown = "ALWAYS", 1
    elif operator == "MEMORY":
        trigger, cooldown = "NODE_CHANGED", 0
    else:
        cooldown = 0
    return {
        "name": name, "trigger": trigger, "effect": effect,
        "threshold": 60, "magnitude": 5, "priority": 2, "cooldown": cooldown,
    }
