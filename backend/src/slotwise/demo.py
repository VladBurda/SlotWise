"""Local-only synthetic fixture. Run with --local-demo; never overwrites existing data."""

import argparse
import asyncio
import json
from contextlib import ExitStack
from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from slotwise.auth.dependencies import Identity
from slotwise.auth.models import Session, User
from slotwise.auth.schemas import LoginInput
from slotwise.auth.security import hasher
from slotwise.business.schemas import LocationInput, Policies, ProfileInput, WeeklyInterval
from slotwise.catalog.schemas import (
    Availability,
    Requirement,
    ResourceInput,
    ServiceInput,
    StaffInput,
    Unavailable,
)
from slotwise.core.config import Settings
from slotwise.db import models  # noqa: F401
from slotwise.scheduling.bookings import BookingService
from slotwise.scheduling.schemas import (
    AvailabilityQuery,
    BookingView,
    BookInput,
    CancelInput,
    OutcomeInput,
)
from slotwise.tenants.models import Workspace
from slotwise.tenants.schemas import WorkspaceInput

EMAIL = "owner@demo.example.com"
PASSWORD = "Local-demo-only-42!"
SLUG = "auto-service-demo"


async def seed(db: AsyncSession, settings: Settings, start: date) -> dict[str, object]:
    if settings.environment != "development":
        raise ValueError("Demo data is allowed only in development")
    if start.weekday() != 0:
        raise ValueError("Demo start must be a Monday")
    LoginInput(email=EMAIL, password=PASSWORD)
    if await db.scalar(select(Workspace.id).where(Workspace.slug == SLUG)) or await db.scalar(
        select(User.id).where(User.email == EMAIL)
    ):
        raise ValueError("Demo already exists; no data was changed. Use a fresh local database.")
    owner = User(
        id=uuid4(),
        email=EMAIL,
        name="Demo Owner",
        verified=True,
        password_hash=hasher.hash(PASSWORD),
    )
    db.add(owner)
    await db.commit()
    service = BookingService(db, settings, Identity(owner, Session()))
    workspace = await service.create(
        WorkspaceInput(name="Auto Service Center", slug=SLUG, timezone="Europe/Berlin")
    )
    wid = workspace.id
    await service.save_profile(
        wid,
        ProfileInput(
            version=0,
            name=workspace.name,
            timezone=workspace.timezone,
            description="Synthetic local demonstration; no real customer data.",
            policies=Policies(minimum_notice_minutes=0, cancellation_notice_minutes=0),
        ),
    )
    weekly = [WeeklyInterval(weekday=d, start=480, end=1080) for d in range(5)]
    locations = [
        await service.save_location(
            wid, None, LocationInput(name=name, timezone="Europe/Berlin", weekly=weekly)
        )
        for name in ("Central Workshop", "North Workshop")
    ]
    clock = datetime.combine(start - timedelta(days=1), datetime.min.time(), UTC)
    # Simulate the fixture's lifecycle in this isolated CLI process. All normal
    # feasibility, locking, exclusions and outcome validation remain in force.
    with ExitStack() as stack:
        for module in ("bookings", "service", "guards"):
            stack.enter_context(patch(f"slotwise.scheduling.{module}.now", lambda: clock))
        for i in range(8):
            absent = start + timedelta(days=2 + i % 3)
            await service.save(
                wid,
                "staff",
                None,
                StaffInput(
                    name=f"Technician {i + 1:02d}",
                    location_id=locations[i % 2].id,
                    availability=Availability(
                        weekly=weekly,
                        breaks=[WeeklyInterval(weekday=d, start=720, end=750) for d in range(5)],
                        unavailable=[
                            Unavailable(
                                start=datetime.combine(absent, datetime.min.time(), UTC),
                                end=datetime.combine(
                                    absent + timedelta(days=1), datetime.min.time(), UTC
                                ),
                                reason="Demo leave",
                            )
                        ],
                    ),
                ),
            )
        for i in range(8):
            maintenance = start + timedelta(days=3)
            await service.save(
                wid,
                "resources",
                None,
                ResourceInput(
                    name=f"Repair bay {i + 1}" if i < 5 else f"Diagnostic device {i - 4}",
                    location_id=locations[i % 2].id,
                    resource_type="bay" if i < 5 else "diagnostic",
                    availability=Availability(
                        weekly=weekly,
                        unavailable=[
                            Unavailable(
                                start=datetime.combine(maintenance, datetime.min.time(), UTC),
                                end=datetime.combine(maintenance, datetime.min.time(), UTC)
                                + timedelta(hours=10),
                                reason="Demo maintenance",
                            )
                        ],
                    ),
                ),
            )
        names = [
            "Oil change",
            "Brake inspection",
            "Wheel alignment",
            "Tire rotation",
            "Battery replacement",
            "Annual inspection",
            "Engine diagnostics",
            "Emission test",
            "Air conditioning",
            "Suspension check",
            "Transmission check",
            "Pre-purchase inspection",
        ]
        services = [
            await service.save(
                wid,
                "services",
                None,
                ServiceInput(
                    name=name,
                    location_ids=[loc.id for loc in locations],
                    price_minor=3500 + i * 1200,
                    buffer_after_minutes=15,
                    requirements=[Requirement(resource_type="bay" if i < 6 else "diagnostic")],
                ),
            )
            for i, name in enumerate(names)
        ]
        receipts: list[BookingView] = []
        for day_index in range(20):
            day = start + timedelta(days=(day_index // 5) * 7 + day_index % 5)
            for n in range(12):
                selected = services[(day_index + n) % 12]
                location = locations[n % 2]
                query = AvailabilityQuery(
                    service_id=selected.id, location_id=location.id, start=day, limit=1
                )
                slots = (await service.availability(wid, query)).slots
                if not slots:
                    raise ValueError(f"Demo capacity exhausted on {day}")
                booking = await service.mutate(
                    wid,
                    uuid4(),
                    BookInput(
                        service_id=selected.id,
                        location_id=location.id,
                        starts_at=slots[0].starts_at,
                        duration_minutes=30,
                        employee_id=slots[0].employee_id,
                        customer_name=f"Demo Customer {(day_index * 12 + n) % 50 + 1:02d}",
                    ),
                )
                if len(receipts) % 11 == 0:
                    booking = await service.mutate(wid, uuid4(), CancelInput(version=1), booking.id)
                receipts.append(booking)
        # A two-week snapshot: the first half has recorded outcomes, the rest is upcoming.
        clock = datetime.combine(start + timedelta(days=13), datetime.min.time(), UTC)
        for i, booking in enumerate(receipts):
            if booking.status == "confirmed" and booking.slot.ends_at < clock:
                await service.mutate(
                    wid,
                    uuid4(),
                    OutcomeInput(
                        version=booking.version, status="no_show" if i % 9 == 0 else "completed"
                    ),
                    booking.id,
                )
    return {
        "workspace_id": str(wid),
        "slug": SLUG,
        "start": str(start),
        "snapshot_date": str(start + timedelta(days=13)),
        "appointments": len(receipts),
        "customers": 50,
        "locations": 2,
        "staff": 8,
        "repair_bays": 5,
        "diagnostic_devices": 3,
        "services": 12,
    }


async def run(start: date) -> None:
    settings = Settings()
    if settings.environment != "development":
        raise ValueError("Demo data is allowed only in development")
    engine = create_async_engine(settings.database_url.get_secret_value())
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            print(json.dumps(await seed(db, settings, start), indent=2))
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local-demo", action="store_true", required=True)
    parser.add_argument(
        "--start",
        type=date.fromisoformat,
        required=True,
        help="Monday of the four-week fixture, e.g. 2026-11-16",
    )
    args = parser.parse_args()
    asyncio.run(run(args.start))


if __name__ == "__main__":
    main()
