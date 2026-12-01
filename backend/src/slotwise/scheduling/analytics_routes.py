from datetime import timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from slotwise.auth.dependencies import Current, Db
from slotwise.auth.models import now
from slotwise.business.models import Location
from slotwise.catalog.models import CapacityUnit, CatalogItem
from slotwise.catalog.schemas import Kind
from slotwise.core.errors import DomainError
from slotwise.scheduling.analytics import AnalyticsQuery, export_csv, summarize
from slotwise.scheduling.bookings import BookingService
from slotwise.scheduling.models import Appointment

router = APIRouter(prefix="/workspaces/{workspace_id}/analytics", tags=["Analytics"])


async def report(
    workspace_id: UUID, query: AnalyticsQuery, request: Request, db: Db, current: Current
) -> dict[str, Any]:
    service = BookingService(db, request.app.state.settings, current)
    workspace, _ = await service.access(workspace_id, {"owner", "manager"}, lock=True)
    timezone = workspace.timezone
    if query.location_id:
        timezone = (await service.location(workspace_id, query.location_id)).timezone
    filters: tuple[tuple[Kind, UUID | None], ...] = (
        ("services", query.service_id),
        ("staff", query.employee_id),
        ("resources", query.resource_id),
    )
    for kind, value in filters:
        if value:
            await service.item(workspace_id, kind, value)
    left, right = query.bounds(timezone)
    rows = list(
        await db.scalars(
            select(Appointment)
            .where(
                Appointment.workspace_id == workspace_id,
                Appointment.starts_at < right + timedelta(days=1),
                Appointment.ends_at > left - timedelta(days=1),
            )
            .limit(10001)
        )
    )
    if len(rows) > 10000:
        raise DomainError(
            422,
            "analytics_too_large",
            "Choose a shorter date range; analytics supports 10,000 appointments per report.",
        )
    catalog = list(
        await db.scalars(
            select(CatalogItem).where(CatalogItem.workspace_id == workspace_id).limit(1001)
        )
    )
    if len(catalog) > 1000:
        raise DomainError(
            422,
            "analytics_too_large",
            "This workspace exceeds the current 1,000-item analytics limit.",
        )
    items = list(await service.views(workspace_id, catalog))
    location_rows = list(
        await db.scalars(select(Location).where(Location.workspace_id == workspace_id))
    )
    locations = await service.location_views(workspace_id, location_rows)
    units: dict[UUID, set[UUID]] = {}
    for unit in await db.scalars(
        select(CapacityUnit).where(
            CapacityUnit.workspace_id == workspace_id, CapacityUnit.active.is_(True)
        )
    ):
        units.setdefault(unit.item_id, set()).add(unit.id)
    bookings = [service.booking_view(row) for row in rows]
    computed = now()
    await db.commit()
    return await run_in_threadpool(
        summarize, query, timezone, bookings, items, locations, units, computed
    )


@router.get("")
async def analytics(
    workspace_id: UUID,
    query: Annotated[AnalyticsQuery, Query()],
    request: Request,
    db: Db,
    current: Current,
) -> dict[str, Any]:
    return await report(workspace_id, query, request, db, current)


@router.get("/export.csv")
async def download(
    workspace_id: UUID,
    query: Annotated[AnalyticsQuery, Query()],
    request: Request,
    db: Db,
    current: Current,
) -> Response:
    data = await report(workspace_id, query, request, db, current)
    return Response(
        export_csv(data),
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="slotwise-analytics.csv"',
            "X-Content-Type-Options": "nosniff",
        },
    )
