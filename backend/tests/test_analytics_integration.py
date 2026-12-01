import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier
from typing import Any
from uuid import uuid4

import pytest
from test_booking_integration import configured, send
from test_identity_integration import Harness

pytestmark = pytest.mark.skipif(
    os.getenv("SLOTWISE_INTEGRATION") != "1", reason="PostgreSQL required"
)


@pytest.fixture(autouse=True)
def freeze(monkeypatch: pytest.MonkeyPatch) -> None:
    for module in ("bookings", "service", "guards", "analytics_routes"):
        monkeypatch.setattr(
            f"slotwise.scheduling.{module}.now", lambda: datetime(2026, 11, 21, tzinfo=UTC)
        )


def outcome(
    client: Any, wid: str, booking: dict[str, Any], status: str, key: str | None = None
) -> Any:
    return client.post(
        f"/api/v1/workspaces/{wid}/bookings/{booking['id']}/outcome",
        json={"version": booking["version"], "status": status},
        headers={
            "Origin": "http://localhost:5173",
            "X-CSRF-Token": client.cookies.get("sw_csrf", ""),
            "Idempotency-Key": key or str(uuid4()),
        },
    )


def test_outcome_permissions_replay_and_report(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, wid, data, _ = configured(harness)
    booked = send(owner, wid, data).json()
    assert outcome(owner, wid, booked, "completed").status_code == 409
    monkeypatch.setattr(
        "slotwise.scheduling.bookings.now", lambda: datetime(2026, 11, 24, tzinfo=UTC)
    )
    stranger = harness.account(email="analytics-outsider@example.com")
    assert outcome(stranger, wid, booked, "completed").status_code == 404
    key = str(uuid4())
    saved = outcome(owner, wid, booked, "completed", key)
    assert saved.status_code == 200, saved.text
    assert saved.json()["status"] == "completed" and saved.json()["version"] == 2
    assert outcome(owner, wid, booked, "completed", key).json() == saved.json()
    assert outcome(owner, wid, booked, "no_show").status_code == 409
    assert send(owner, wid, {"version": 2}, suffix=f"/{booked['id']}/cancel").status_code == 409
    path = f"/api/v1/workspaces/{wid}/analytics?start=2026-11-23&end=2026-11-23"
    report = owner.get(path)
    assert report.status_code == 200, report.text
    assert report.json()["completed"] == 1 and report.json()["no_show_rate"] == 0
    assert report.json()["timezone"] == "Europe/Berlin"
    assert report.json()["utilization"][0]["reserved_minutes"] == 45
    assert stranger.get(path).status_code == 404
    assert owner.get(path + f"&employee_id={uuid4()}").status_code == 404
    exported = owner.get(path.replace("analytics?", "analytics/export.csv?"))
    assert exported.status_code == 200 and exported.headers["content-type"].startswith("text/csv")
    assert "Customer" not in exported.text


def test_concurrent_attendance_only_records_one_outcome(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, wid, data, _ = configured(harness)
    booked = send(owner, wid, data).json()
    monkeypatch.setattr(
        "slotwise.scheduling.bookings.now", lambda: datetime(2026, 11, 24, tzinfo=UTC)
    )
    barrier = Barrier(2)

    def submit(status: str) -> Any:
        barrier.wait()
        return outcome(owner, wid, booked, status)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, ["completed", "no_show"]))
    assert sorted(r.status_code for r in results) == [200, 409]
    rows = owner.get(f"/api/v1/workspaces/{wid}/bookings").json()
    assert len(rows) == 1 and rows[0]["version"] == 2
