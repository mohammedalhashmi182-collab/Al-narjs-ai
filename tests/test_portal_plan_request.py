"""Plan requests must retain the buyer's billing period before any payment."""

import pytest
from fastapi.testclient import TestClient
from src.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as portal:
        yield portal


REQUEST = {"client_name": "Test store", "phone": "0500000000", "package": "bidaya"}


@pytest.mark.parametrize(
    "selection,expected", [({}, "monthly"), ({"billing_period": "annual"}, "annual")]
)
def test_plan_request_keeps_billing_period(client, selection, expected):
    response = client.post("/api/portal/projects", json={**REQUEST, **selection})
    assert response.status_code == 200
    project = response.json()
    assert project["billing_period"] == expected
    assert project["status"] == "pending"
    saved = client.get(f"/api/portal/projects/{project['project_id']}")
    assert saved.status_code == 200
    assert saved.json()["billing_period"] == expected


def test_plan_request_rejects_unknown_period(client):
    response = client.post("/api/portal/projects", json={**REQUEST, "billing_period": "weekly"})
    assert response.status_code == 422
