import asyncio
from uuid import UUID

from fastapi import APIRouter, Request
from redis.exceptions import RedisError
from sqlalchemy import func, select

from slotwise.auth.dependencies import Current, Db
from slotwise.auth.models import now
from slotwise.notifications.booking_models import BookingNotice, WaitlistEntry
from slotwise.tenants.service import TenantService

router = APIRouter(tags=["Notifications"])
HEARTBEAT_KEY = "slotwise:notifications:last_success"


@router.get("/workspaces/{workspace_id}/notifications/status")
async def status(
    workspace_id: UUID, request: Request, db: Db, current: Current
) -> dict[str, int | bool]:
    await TenantService(db, request.app.state.settings, current).access(
        workspace_id, {"owner", "manager"}
    )
    pending = (BookingNotice.delivered_at.is_(None), BookingNotice.suppressed_at.is_(None))
    query = select(
        func.count().filter(*pending, BookingNotice.attempts < 8, BookingNotice.due_at <= now()),
        func.count().filter(*pending, BookingNotice.attempts < 8, BookingNotice.due_at > now()),
        func.count().filter(*pending, BookingNotice.attempts >= 8),
        func.count().filter(BookingNotice.delivered_at.is_not(None)),
    ).where(BookingNotice.workspace_id == workspace_id)
    counts = (await db.execute(query)).one()
    active = await db.scalar(
        select(func.count())
        .select_from(WaitlistEntry)
        .where(
            WaitlistEntry.workspace_id == workspace_id,
            WaitlistEntry.status.in_(["waiting", "offered"]),
        )
    )
    try:
        async with asyncio.timeout(2):
            recent = bool(await request.app.state.redis.exists(HEARTBEAT_KEY))
    except (RedisError, TimeoutError):
        recent = False
    return dict(zip(("due", "scheduled", "failed", "delivered"), counts, strict=True)) | {
        "active_waitlist": int(active or 0),
        "worker_recent": recent,
    }
