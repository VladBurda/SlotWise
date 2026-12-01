from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from slotwise.auth.dependencies import Current, Db
from slotwise.auth.models import now
from slotwise.core.errors import DomainError
from slotwise.scheduling.bookings import BookingService
from slotwise.scheduling.engine import SearchTooComplex
from slotwise.scheduling.models import Appointment
from slotwise.scheduling.optimization import RecommendationInput, Recommendations, recommend
from slotwise.scheduling.schemas import (
    AvailabilityQuery,
    AvailabilityResult,
    BookingListQuery,
    BookingView,
    BookInput,
    CancelInput,
    OutcomeInput,
    RescheduleInput,
)
from slotwise.scheduling.service import SchedulingService

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["Availability"])


@router.post("/bookings/{appointment_id}/outcome", response_model=BookingView)
async def outcome(
    workspace_id: UUID,
    appointment_id: UUID,
    data: OutcomeInput,
    request: Request,
    db: Db,
    current: Current,
    idempotency_key: Annotated[UUID, Header()],
) -> BookingView:
    return await BookingService(db, request.app.state.settings, current).mutate(
        workspace_id, idempotency_key, data, appointment_id
    )


@router.post("/recommendations", response_model=Recommendations)
async def recommendations(
    workspace_id: UUID, data: RecommendationInput, request: Request, db: Db, current: Current
) -> Recommendations:
    service = BookingService(db, request.app.state.settings, current)
    await service.access(workspace_id, {"owner", "manager"}, lock=True)
    if data.query.exclude_booking_id:
        row = await service.get(workspace_id, data.query.exclude_booking_id)
        if row.status != "confirmed":
            raise DomainError(409, "booking_cancelled", "Only active bookings can be rescheduled.")
    if data.preferred_employee_id:
        await service.item(workspace_id, "staff", data.preferred_employee_id)
    for resource_id in set(data.preferred_resource_ids):
        await service.item(workspace_id, "resources", resource_id)
    snapshot = await service.snapshot(workspace_id, data.query, data.query.exclude_booking_id)
    computed = now()
    await db.commit()
    try:
        return await run_in_threadpool(recommend, snapshot, data, computed)
    except (SearchTooComplex, ValueError) as error:
        raise DomainError(422, "invalid_recommendations", str(error)) from error


@router.get("/availability", response_model=AvailabilityResult)
async def availability(
    workspace_id: UUID,
    query: Annotated[AvailabilityQuery, Query()],
    request: Request,
    db: Db,
    current: Current,
) -> AvailabilityResult:
    return await SchedulingService(db, request.app.state.settings, current).availability(
        workspace_id, query
    )


@router.post("/bookings", response_model=BookingView, status_code=201)
async def book(
    workspace_id: UUID,
    data: BookInput,
    request: Request,
    db: Db,
    current: Current,
    idempotency_key: Annotated[UUID, Header()],
) -> BookingView:
    return await BookingService(db, request.app.state.settings, current).mutate(
        workspace_id, idempotency_key, data
    )


@router.post("/bookings/{appointment_id}/reschedule", response_model=BookingView)
async def reschedule(
    workspace_id: UUID,
    appointment_id: UUID,
    data: RescheduleInput,
    request: Request,
    db: Db,
    current: Current,
    idempotency_key: Annotated[UUID, Header()],
) -> BookingView:
    return await BookingService(db, request.app.state.settings, current).mutate(
        workspace_id, idempotency_key, data, appointment_id
    )


@router.post("/bookings/{appointment_id}/cancel", response_model=BookingView)
async def cancel(
    workspace_id: UUID,
    appointment_id: UUID,
    data: CancelInput,
    request: Request,
    db: Db,
    current: Current,
    idempotency_key: Annotated[UUID, Header()],
) -> BookingView:
    return await BookingService(db, request.app.state.settings, current).mutate(
        workspace_id, idempotency_key, data, appointment_id
    )


@router.get("/bookings", response_model=list[BookingView])
async def bookings(
    workspace_id: UUID,
    request: Request,
    db: Db,
    current: Current,
    query: Annotated[BookingListQuery, Query()],
) -> list[BookingView]:
    service = BookingService(db, request.app.state.settings, current)
    await service.access(workspace_id, {"owner", "manager"})
    statement = select(Appointment).where(Appointment.workspace_id == workspace_id)
    if query.after is not None and query.before is not None:
        statement = statement.where(
            Appointment.ends_at > query.after, Appointment.starts_at < query.before
        )
    if query.location_id is not None:
        statement = statement.where(Appointment.location_id == query.location_id)
    if query.status is not None:
        statement = statement.where(Appointment.status == query.status)
    if query.employee_id is not None:
        statement = statement.where(
            Appointment.details["slot"]["employee_id"].astext == str(query.employee_id)
        )
    if query.resource_id is not None:
        statement = statement.where(
            Appointment.details.contains(
                {"slot": {"resources": [{"resource_id": str(query.resource_id)}]}}
            )
        )
    rows = await db.scalars(
        statement.order_by(Appointment.starts_at, Appointment.id)
        .offset(query.offset)
        .limit(query.limit)
    )
    return [service.booking_view(row) for row in rows]
