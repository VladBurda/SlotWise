from datetime import timedelta
from typing import Annotated, Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, Request
from pydantic import Field, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from slotwise.auth.dependencies import Current, Db, rate_limit
from slotwise.auth.models import User, now
from slotwise.core.config import Settings
from slotwise.core.errors import DomainError
from slotwise.notifications.booking_models import WaitlistEntry
from slotwise.notifications.delivery import notice
from slotwise.scheduling.engine import SearchTooComplex, feasible_slots
from slotwise.scheduling.portal import CustomerBooking, CustomerBookingService, workspace_by_slug
from slotwise.scheduling.schemas import AvailabilityQuery, BookingView, BookInput
from slotwise.scheduling.service import SchedulingService
from slotwise.tenants.models import Workspace

router = APIRouter(
    prefix="/public/{slug}/waitlist", tags=["Waitlist"], dependencies=[Depends(rate_limit)]
)


class Preferences(AvailabilityQuery):
    duration_minutes: int = Field(ge=5, le=1440)
    customer_name: str = Field(min_length=1, max_length=100)
    window_start: int = Field(default=540, ge=0, le=1439)
    window_end: int = Field(default=1020, ge=1, le=1440)

    @model_validator(mode="after")
    def valid_window(self) -> "Preferences":
        if self.window_end <= self.window_start or self.exclude_booking_id is not None:
            raise ValueError("Choose a valid daily window for a new appointment.")
        return self


def view(row: WaitlistEntry) -> dict[str, Any]:
    return {
        "id": row.id,
        "status": row.status,
        "preferences": row.preferences,
        "offer_starts_at": row.offer_starts_at,
        "offer_expires_at": row.offer_expires_at,
        "booking_id": row.booking_id,
    }


async def owned(
    db: AsyncSession, workspace_id: UUID, customer_id: UUID, entry_id: UUID
) -> WaitlistEntry:
    row = await db.scalar(
        select(WaitlistEntry)
        .where(
            WaitlistEntry.workspace_id == workspace_id,
            WaitlistEntry.customer_id == customer_id,
            WaitlistEntry.id == entry_id,
        )
        .with_for_update()
    )
    if row is None:
        raise DomainError(404, "waitlist_not_found", "Waitlist request not found.")
    return row


@router.post("", status_code=201)
async def join(
    slug: str,
    data: Preferences,
    request: Request,
    db: Db,
    current: Current,
    idempotency_key: Annotated[UUID, Header()],
) -> dict[str, Any]:
    service = CustomerBookingService(db, request.app.state.settings, current)
    workspace = await workspace_by_slug(db, slug)
    await service.booking_access(workspace.id, None)
    previous = await db.scalar(
        select(WaitlistEntry).where(
            WaitlistEntry.workspace_id == workspace.id,
            WaitlistEntry.customer_id == current.user.id,
            WaitlistEntry.request_key == idempotency_key,
        )
    )
    if previous:
        if previous.preferences != data.model_dump(mode="json"):
            raise DomainError(409, "idempotency_conflict", "This key was used for another request.")
        return view(previous)
    snapshot = await service.snapshot(workspace.id, data, None)
    today = now().astimezone(ZoneInfo(snapshot.location.timezone)).date()
    if data.start < today or data.start > today + timedelta(
        days=snapshot.policies.booking_horizon_days
    ):
        raise DomainError(422, "invalid_dates", "Choose upcoming dates within the booking horizon.")
    try:
        feasible_slots(snapshot, data, now(), local_window=(data.window_start, data.window_end))
    except (ValueError, SearchTooComplex) as error:
        raise DomainError(
            422, "invalid_preferences", "Choose another service, duration or date range."
        ) from error
    count = await db.scalar(
        select(func.count())
        .select_from(WaitlistEntry)
        .where(
            WaitlistEntry.workspace_id == workspace.id,
            WaitlistEntry.customer_id == current.user.id,
            WaitlistEntry.status.in_(["waiting", "offered"]),
        )
    )
    if count is not None and count >= 10:
        raise DomainError(
            409, "waitlist_limit", "Withdraw an existing request before joining again."
        )
    row = WaitlistEntry(
        id=uuid4(),
        workspace_id=workspace.id,
        customer_id=current.user.id,
        request_key=idempotency_key,
        service_id=data.service_id,
        location_id=data.location_id,
        preferences=data.model_dump(mode="json"),
        status="waiting",
    )
    db.add(row)
    await db.commit()
    return view(row)


@router.get("")
async def listing(slug: str, request: Request, db: Db, current: Current) -> list[dict[str, Any]]:
    CustomerBookingService(db, request.app.state.settings, current)
    workspace = await workspace_by_slug(db, slug, published=False)
    rows = await db.scalars(
        select(WaitlistEntry)
        .where(
            WaitlistEntry.workspace_id == workspace.id,
            WaitlistEntry.customer_id == current.user.id,
        )
        .order_by(
            WaitlistEntry.status.in_(["waiting", "offered"]).desc(),
            WaitlistEntry.created_at.desc(),
            WaitlistEntry.id,
        )
        .limit(100)
    )
    return [view(row) for row in rows]


@router.post("/{entry_id}/withdraw")
async def withdraw(
    slug: str, entry_id: UUID, request: Request, db: Db, current: Current
) -> dict[str, Any]:
    service = CustomerBookingService(db, request.app.state.settings, current)
    workspace = await workspace_by_slug(db, slug, published=False)
    await service.booking_access(workspace.id, entry_id)
    row = await owned(db, workspace.id, current.user.id, entry_id)
    if row.status in {"waiting", "offered"}:
        row.status = "withdrawn"
    await db.commit()
    return view(row)


class OfferBookingService(CustomerBookingService):
    entry: WaitlistEntry

    @property
    def request_scope(self) -> str:
        return f"waitlist:{self.entry.id}"

    async def before_commit(self, receipt: BookingView) -> None:
        self.entry.status, self.entry.booking_id = "accepted", receipt.id


@router.post("/{entry_id}/accept", response_model=CustomerBooking)
async def accept(
    slug: str,
    entry_id: UUID,
    request: Request,
    db: Db,
    current: Current,
    idempotency_key: Annotated[UUID, Header()],
) -> CustomerBooking:
    service = OfferBookingService(db, request.app.state.settings, current)
    workspace = await workspace_by_slug(db, slug)
    await service.booking_access(workspace.id, None)
    row = await owned(db, workspace.id, current.user.id, entry_id)
    if row.status == "accepted" and row.booking_id:
        return CustomerBooking.receipt(
            service.booking_view(await service.get(workspace.id, row.booking_id))
        )
    if row.status != "offered" or row.offer_expires_at is None or row.offer_expires_at <= now():
        raise DomainError(409, "offer_unavailable", "This offer is no longer available.")
    assert row.offer_starts_at is not None
    data = Preferences.model_validate(row.preferences)
    service.entry = row
    receipt = await service.mutate(
        workspace.id,
        idempotency_key,
        BookInput(
            service_id=row.service_id,
            location_id=row.location_id,
            customer_name=data.customer_name,
            duration_minutes=data.duration_minutes,
            employee_id=row.offer_employee_id,
            starts_at=row.offer_starts_at,
        ),
    )
    return CustomerBooking.receipt(receipt)


async def match_one(factory: async_sessionmaker[AsyncSession], settings: Settings) -> bool:
    # Scan cursor rotates even impossible requests; workspace lock always precedes entry lock.
    async with factory() as db:
        candidate = await db.scalar(
            select(WaitlistEntry)
            .join(Workspace)
            .where(
                WaitlistEntry.status.in_(["waiting", "offered"]),
                Workspace.suspended.is_(False),
                Workspace.public_booking_enabled.is_(True),
                or_(
                    WaitlistEntry.checked_at.is_(None),
                    WaitlistEntry.checked_at <= now() - timedelta(seconds=5),
                ),
            )
            .order_by(
                WaitlistEntry.checked_at.asc().nullsfirst(),
                WaitlistEntry.created_at,
                WaitlistEntry.id,
            )
            .limit(1)
        )
        if candidate is None:
            return False
        workspace = await db.scalar(
            select(Workspace).where(Workspace.id == candidate.workspace_id).with_for_update()
        )
        row = await db.scalar(
            select(WaitlistEntry)
            .where(WaitlistEntry.id == candidate.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            row is None
            or workspace is None
            or workspace.suspended
            or not workspace.public_booking_enabled
        ):
            return True
        row.checked_at = now()
        if row.status == "offered":
            if row.offer_expires_at is not None and row.offer_expires_at <= now():
                row.status = "expired"
        elif row.status == "waiting":
            data = Preferences.model_validate(row.preferences)
            service = SchedulingService(db, settings, None)
            try:
                snapshot = await service.snapshot(workspace.id, data, None)
                today = now().astimezone(ZoneInfo(snapshot.location.timezone)).date()
                if data.start + timedelta(days=data.days) <= today:
                    row.status = "expired"
                else:
                    result = feasible_slots(
                        snapshot,
                        data.model_copy(update={"limit": 1}),
                        now(),
                        local_window=(data.window_start, data.window_end),
                    )
                    if result.slots:
                        slot = result.slots[0]
                        row.status, row.offer_starts_at, row.offer_employee_id = (
                            "offered",
                            slot.starts_at,
                            slot.employee_id,
                        )
                        row.offer_expires_at = min(now() + timedelta(minutes=15), slot.starts_at)
                        user = await db.get(User, row.customer_id)
                        assert user is not None
                        notice(
                            db,
                            settings,
                            user.email,
                            "A waitlist appointment is available",
                            f"A time at {workspace.name} is available:\n"
                            f"{slot.starts_at.isoformat()}.\n"
                            f"Accept before {row.offer_expires_at.isoformat()}.\n"
                            "Availability is rechecked when you accept.\n"
                            f"{settings.public_url}/book/{workspace.slug}",
                            workspace=workspace,
                            kind="offer",
                            key=f"waitlist:{row.id}",
                            due=now(),
                            waitlist=row,
                        )
            except (DomainError, ValueError, SearchTooComplex):
                # Configuration may temporarily be inactive; keep rotating until dates expire.
                if data.start + timedelta(days=data.days + 1) < now().date():
                    row.status = "expired"
        await db.commit()
        return True
