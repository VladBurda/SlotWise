import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, update
from test_identity_integration import Harness
from test_portal_integration import guest, setup, submit

from slotwise.notifications.booking_models import BookingNotice, WaitlistEntry
from slotwise.notifications.delivery import deliver_notice
from slotwise.notifications.waitlist import match_one

pytestmark = pytest.mark.skipif(
    os.getenv("SLOTWISE_INTEGRATION") != "1", reason="PostgreSQL required"
)
NOW = datetime(2026, 11, 21, tzinfo=UTC)


@pytest.fixture(autouse=True)
def freeze_time(monkeypatch: pytest.MonkeyPatch) -> None:
    for module in (
        "scheduling.bookings",
        "scheduling.service",
        "scheduling.guards",
        "scheduling.portal",
        "notifications.delivery",
        "notifications.waitlist",
        "notifications.monitoring",
    ):
        monkeypatch.setattr(f"slotwise.{module}.now", lambda: NOW)


def post(
    client: Any, slug: str, data: dict[str, Any], suffix: str = "", key: str | None = None
) -> Any:
    return client.post(
        f"/api/v1/public/{slug}/waitlist{suffix}",
        json=data,
        headers={
            "Origin": "http://localhost:5173",
            "X-CSRF-Token": client.cookies.get("sw_csrf", ""),
            "Idempotency-Key": key or str(uuid4()),
        },
    )


def preferences(data: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in data.items() if k != "starts_at"} | {
        "start": "2026-11-23",
        "days": 1,
        "window_start": 540,
        "window_end": 570,
    }


async def notices(harness: Harness) -> list[BookingNotice]:
    async with harness.factory() as db:
        return list(await db.scalars(select(BookingNotice).order_by(BookingNotice.due_at)))


def test_transactional_notices_retry_lease_recovery_and_dedup(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, data, slug = setup(harness)
    client = guest(harness, slug, "notice@example.com")
    key = str(uuid4())
    first = submit(client, slug, data, key=key)
    assert first.status_code == 201, first.text
    assert submit(client, slug, data, key=key).json() == first.json()
    queued = asyncio.run(notices(harness))
    assert [n.kind for n in queued] == ["create", "reminder"]
    assert queued[1].due_at == datetime(2026, 11, 22, 8, tzinfo=UTC)
    assert "notice@example.com" not in queued[0].payload

    def fail(*args: Any) -> None:
        raise OSError("mail offline")

    monkeypatch.setattr("slotwise.notifications.delivery.send_mail", fail)
    assert asyncio.run(deliver_notice(harness.factory, harness.settings))
    queued = asyncio.run(notices(harness))
    assert queued[0].attempts == 1 and queued[0].last_error == "OSError"
    assert not asyncio.run(deliver_notice(harness.factory, harness.settings))

    async def abandoned() -> None:
        async with harness.factory() as db, db.begin():
            await db.execute(
                update(BookingNotice)
                .where(BookingNotice.kind == "create")
                .values(due_at=NOW, lease_token=uuid4(), lease_until=NOW - timedelta(seconds=1))
            )

    asyncio.run(abandoned())
    sent: list[UUID] = []
    monkeypatch.setattr(
        "slotwise.notifications.delivery.send_mail", lambda settings, mail: sent.append(mail.id)
    )
    assert asyncio.run(deliver_notice(harness.factory, harness.settings))
    assert not asyncio.run(deliver_notice(harness.factory, harness.settings))
    delivered = next(n for n in asyncio.run(notices(harness)) if n.kind == "create")
    assert sent == [delivered.id] and delivered.attempts == 2
    assert delivered.payload == "" and delivered.delivered_at == NOW


def test_obsolete_notices_suppressed_after_cancellation(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, data, slug = setup(harness)
    client = guest(harness, slug, "cancelnotice@example.com")
    booking = submit(client, slug, data).json()
    assert submit(client, slug, {"version": 1}, f"/{booking['id']}/cancel").status_code == 200
    sent: list[UUID] = []
    monkeypatch.setattr(
        "slotwise.notifications.delivery.send_mail", lambda settings, mail: sent.append(mail.id)
    )
    monkeypatch.setattr("slotwise.notifications.delivery.now", lambda: NOW + timedelta(days=2))
    for _ in range(4):
        asyncio.run(deliver_notice(harness.factory, harness.settings))
    rows = asyncio.run(notices(harness))
    assert len(sent) == 1
    assert next(n for n in rows if n.kind == "cancel").delivered_at is not None
    assert all(n.suppressed_at is not None for n in rows if n.kind != "cancel")


def test_waitlist_matches_released_capacity_and_atomic_acceptance(harness: Harness) -> None:
    _, _, data, slug = setup(harness)
    holder = guest(harness, slug, "holder@example.com")
    booking = submit(holder, slug, data).json()
    clients = [guest(harness, slug, f"waiting{i}@example.com") for i in range(2)]
    ids = []
    for client in clients:
        key = str(uuid4())
        joined = post(client, slug, preferences(data), key=key)
        assert joined.status_code == 201, joined.text
        ids.append(joined.json()["id"])
        assert post(client, slug, preferences(data), key=key).json() == joined.json()
        assert post(client, slug, preferences(data) | {"days": 2}, key=key).status_code == 409
        asyncio.run(match_one(harness.factory, harness.settings))
        assert client.get(f"/api/v1/public/{slug}/waitlist").json()[0]["status"] == "waiting"
    assert post(clients[1], slug, {}, f"/{ids[0]}/accept").status_code == 404
    assert submit(holder, slug, {"version": 1}, f"/{booking['id']}/cancel").status_code == 200

    async def reset_scan() -> None:
        async with harness.factory() as db, db.begin():
            await db.execute(update(WaitlistEntry).values(checked_at=None))

    asyncio.run(reset_scan())
    for _ in range(2):
        assert asyncio.run(match_one(harness.factory, harness.settings))
    for client in clients:
        offered = client.get(f"/api/v1/public/{slug}/waitlist").json()[0]
        assert offered["status"] == "offered"
        assert "offer_employee_id" not in offered
    barrier = Barrier(2)

    def accept(index: int) -> Any:
        barrier.wait()
        return post(clients[index], slug, {}, f"/{ids[index]}/accept")

    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(accept, range(2)))
    assert sorted(r.status_code for r in responses) == [200, 409]
    winner = next(i for i, r in enumerate(responses) if r.status_code == 200)
    assert (
        post(clients[winner], slug, {}, f"/{ids[winner]}/accept").json() == responses[winner].json()
    )
    assert len(clients[winner].get(f"/api/v1/public/{slug}/my-bookings").json()) == 1


def test_expired_and_withdrawn_offers_cannot_be_accepted(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, data, slug = setup(harness)
    client = guest(harness, slug, "expiry@example.com")
    entry = post(client, slug, preferences(data)).json()
    asyncio.run(match_one(harness.factory, harness.settings))
    monkeypatch.setattr("slotwise.notifications.waitlist.now", lambda: NOW + timedelta(minutes=16))
    assert post(client, slug, {}, f"/{entry['id']}/accept").status_code == 409
    asyncio.run(match_one(harness.factory, harness.settings))
    assert client.get(f"/api/v1/public/{slug}/waitlist").json()[0]["status"] == "expired"
    other = post(client, slug, preferences(data)).json()
    assert post(client, slug, {}, f"/{other['id']}/withdraw").json()["status"] == "withdrawn"
    assert post(client, slug, {}, f"/{other['id']}/accept").status_code == 409
    assert post(client, slug, preferences(data) | {"days": 8}).status_code == 422
    assert post(client, slug, preferences(data) | {"window_end": 500}).status_code == 422


def test_concurrent_dispatch_claims_once(harness: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    _, _, data, slug = setup(harness)
    client = guest(harness, slug, "dispatch@example.com")
    assert submit(client, slug, data).status_code == 201
    sent: list[UUID] = []
    monkeypatch.setattr(
        "slotwise.notifications.delivery.send_mail", lambda settings, mail: sent.append(mail.id)
    )

    async def concurrent() -> None:
        await asyncio.gather(*(deliver_notice(harness.factory, harness.settings) for _ in range(4)))

    asyncio.run(concurrent())
    assert len(sent) == 1


def test_active_lease_and_exhausted_retry_budget(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, data, slug = setup(harness)
    client = guest(harness, slug, "lease@example.com")
    submit(client, slug, data)

    async def change(**values: Any) -> None:
        async with harness.factory() as db, db.begin():
            await db.execute(
                update(BookingNotice).where(BookingNotice.kind == "create").values(**values)
            )

    asyncio.run(change(lease_token=uuid4(), lease_until=NOW + timedelta(seconds=60)))
    assert not asyncio.run(deliver_notice(harness.factory, harness.settings))
    asyncio.run(change(lease_until=NOW - timedelta(seconds=1), attempts=7))

    def fail(*args: Any) -> None:
        raise OSError("offline")

    monkeypatch.setattr("slotwise.notifications.delivery.send_mail", fail)
    assert asyncio.run(deliver_notice(harness.factory, harness.settings))
    asyncio.run(change(due_at=NOW))
    assert not asyncio.run(deliver_notice(harness.factory, harness.settings))
    row = next(n for n in asyncio.run(notices(harness)) if n.kind == "create")
    assert row.attempts == 8 and row.last_error == "OSError"


def test_afternoon_window_and_changed_configuration_are_rechecked(harness: Harness) -> None:
    owner, wid, data, slug = setup(harness)
    client = guest(harness, slug, "afternoon@example.com")
    entry = post(client, slug, preferences(data) | {"window_start": 900, "window_end": 960}).json()
    asyncio.run(match_one(harness.factory, harness.settings))
    offer = client.get(f"/api/v1/public/{slug}/waitlist").json()[0]
    assert offer["offer_starts_at"] == "2026-11-23T14:00:00Z"
    assert (
        harness.post(
            owner, f"/workspaces/{wid}/booking-page", {"enabled": False, "version": 1}, "PATCH"
        ).status_code
        == 200
    )
    assert post(client, slug, {}, f"/{entry['id']}/accept").status_code == 404
    assert post(client, slug, {}, f"/{entry['id']}/withdraw").json()["status"] == "withdrawn"


def test_monitoring_is_workspace_scoped_and_customer_private(harness: Harness) -> None:
    owner, wid, data, slug = setup(harness)
    client = guest(harness, slug, "monitor@example.com")
    submit(client, slug, data)
    path = f"/api/v1/workspaces/{wid}/notifications/status"
    status = owner.get(path)
    assert status.status_code == 200
    assert status.json()["due"] == 1 and status.json()["scheduled"] == 1
    assert "payload" not in status.text and "monitor@example.com" not in status.text
    assert client.get(path).status_code == 404
    stranger = harness.account(email="othermonitor@example.com")
    assert stranger.get(path).status_code == 404


def test_stale_worker_cannot_acknowledge_a_new_lease(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, data, slug = setup(harness)
    client = guest(harness, slug, "fenced@example.com")
    submit(client, slug, data)
    replacement = uuid4()

    async def replace_lease(notice_id: UUID) -> None:
        async with harness.factory() as db, db.begin():
            await db.execute(
                update(BookingNotice)
                .where(BookingNotice.id == notice_id)
                .values(lease_token=replacement)
            )

    def send(settings: Any, mail: Any) -> None:
        asyncio.run(replace_lease(mail.id))

    monkeypatch.setattr("slotwise.notifications.delivery.send_mail", send)
    assert asyncio.run(deliver_notice(harness.factory, harness.settings))
    row = next(n for n in asyncio.run(notices(harness)) if n.kind == "create")
    assert row.lease_token == replacement and row.delivered_at is None


def test_active_requests_remain_visible_beyond_history_limit(harness: Harness) -> None:
    _, _, data, slug = setup(harness)
    client = guest(harness, slug, "historywaitlist@example.com")
    entry = post(client, slug, preferences(data)).json()

    async def add_history() -> None:
        async with harness.factory() as db, db.begin():
            source = await db.get(WaitlistEntry, UUID(entry["id"]))
            assert source is not None
            for _ in range(100):
                db.add(
                    WaitlistEntry(
                        workspace_id=source.workspace_id,
                        customer_id=source.customer_id,
                        request_key=uuid4(),
                        service_id=source.service_id,
                        location_id=source.location_id,
                        preferences=source.preferences,
                        status="withdrawn",
                        created_at=NOW + timedelta(seconds=1),
                    )
                )

    asyncio.run(add_history())
    rows = client.get(f"/api/v1/public/{slug}/waitlist").json()
    assert len(rows) == 100 and rows[0]["id"] == entry["id"]
