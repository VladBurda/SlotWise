import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from test_booking_integration import configured, send
from test_identity_integration import Harness

pytestmark = pytest.mark.skipif(
    os.getenv("SLOTWISE_INTEGRATION") != "1", reason="PostgreSQL required"
)


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> None:
    for module in ("routes", "bookings", "service", "guards"):
        monkeypatch.setattr(
            f"slotwise.scheduling.{module}.now", lambda: datetime(2026, 11, 21, tzinfo=UTC)
        )


def test_recommendations_are_advisory_and_booking_rechecks_capacity(harness: Harness) -> None:
    owner, wid, booking, _ = configured(harness)
    data = {
        "query": {
            "service_id": booking["service_id"],
            "location_id": booking["location_id"],
            "start": "2026-11-23",
        },
        "window_start": 540,
        "window_end": 600,
    }
    result = harness.post(owner, f"/workspaces/{wid}/recommendations", data)
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["recommended_score"] <= body["baseline_score"]
    assert owner.get(f"/api/v1/workspaces/{wid}/bookings").json() == []
    slot = body["slots"][0]["slot"]
    command = booking | {"starts_at": slot["starts_at"], "employee_id": slot["employee_id"]}
    assert send(owner, wid, command).status_code == 201
    assert send(owner, wid, command).status_code == 409
    refreshed = harness.post(owner, f"/workspaces/{wid}/recommendations", data).json()
    assert all(i["slot"]["starts_at"] != slot["starts_at"] for i in refreshed["slots"])


def test_recommendation_tenant_and_input_boundaries(harness: Harness) -> None:
    owner, wid, booking, _ = configured(harness)
    data = {
        "query": {
            "service_id": booking["service_id"],
            "location_id": booking["location_id"],
            "start": "2026-11-23",
        }
    }
    outsider = harness.account(email="optimizer-outsider@example.com")
    assert harness.post(outsider, f"/workspaces/{wid}/recommendations", data).status_code == 404
    assert (
        harness.post(
            owner,
            f"/workspaces/{wid}/recommendations",
            data | {"preferred_resource_ids": [str(uuid4())]},
        ).status_code
        == 404
    )
    assert (
        harness.post(
            owner, f"/workspaces/{wid}/recommendations", data | {"weights": {"workload": 11}}
        ).status_code
        == 422
    )
    assert (
        harness.post(
            owner,
            f"/workspaces/{wid}/recommendations",
            data | {"query": data["query"] | {"exclude_booking_id": str(uuid4())}},
        ).status_code
        == 404
    )
