import csv
import io
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from slotwise.business.schemas import ExceptionInput, LocationView, WeeklyInterval
from slotwise.catalog.schemas import (
    Availability,
    CatalogView,
    Qualification,
    ResourceInput,
    ServiceInput,
    SkillInput,
    StaffInput,
    Unavailable,
)
from slotwise.scheduling.analytics import AnalyticsQuery, export_csv, summarize
from slotwise.scheduling.schemas import BookingView, ResourceAssignment, Slot

DAY = date(2026, 11, 23)
LOC, STAFF, RESOURCE, SERVICE = [UUID(int=i) for i in range(1, 5)]
STAFF_UNIT, ROOM_UNIT = UUID(int=11), UUID(int=12)
NOW = datetime(2026, 11, 24, tzinfo=UTC)


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, 23, hour, minute, tzinfo=UTC)


def booking(
    hour: int = 9, status: str = "confirmed", currency: str = "EUR", price: int = 2500
) -> BookingView:
    return BookingView.model_validate(
        dict(
            id=uuid4(),
            service_id=SERVICE,
            location_id=LOC,
            customer_name="Private customer",
            status=status,
            version=1,
            service_name="=HYPERLINK(1)",
            price_minor=price,
            currency=currency,
            slot=Slot(
                starts_at=at(hour),
                ends_at=at(hour) + timedelta(minutes=30),
                occupied_from=at(hour),
                occupied_until=at(hour) + timedelta(minutes=45),
                employee_id=STAFF,
                employee_unit_id=STAFF_UNIT,
                resources=(ResourceAssignment(resource_id=RESOURCE, unit_ids=(ROOM_UNIT,)),),
            ),
        )
    )


def fixture() -> tuple[list[CatalogView], list[LocationView], dict[UUID, set[UUID]]]:
    hours = [WeeklyInterval(weekday=0, start=540, end=1020)]
    availability = Availability(
        weekly=hours,
        breaks=[WeeklyInterval(weekday=0, start=720, end=780)],
        unavailable=[Unavailable(start=at(15), end=at(16), reason="Leave")],
    )
    items = [
        CatalogView(
            id=STAFF,
            data=StaffInput(name="Alex", location_id=LOC, capacity=2, availability=availability),
        ),
        CatalogView(
            id=RESOURCE,
            data=ResourceInput(
                name="Room", location_id=LOC, resource_type="room", availability=availability
            ),
        ),
    ]
    return (
        items,
        [LocationView(id=LOC, name="Office", timezone="UTC", weekly=hours)],
        {STAFF: {STAFF_UNIT, UUID(int=13)}, RESOURCE: {ROOM_UNIT}},
    )


def test_counts_rates_revenue_and_eligible_denominators_are_independent() -> None:
    items, locations, units = fixture()
    rows = [
        booking(9, "completed"),
        booking(10, "no_show"),
        booking(11, "cancelled"),
        booking(14, "confirmed", "USD", 1000),
    ]
    report = summarize(
        AnalyticsQuery(start=DAY, end=DAY), "UTC", rows, items, locations, units, NOW
    )
    assert (report["total"], report["completed"], report["no_show"], report["unrecorded_past"]) == (
        4,
        1,
        1,
        1,
    )
    assert report["cancellation_rate"] == 25 and report["no_show_rate"] == 50
    assert report["estimated_revenue"] == [
        {"currency": "EUR", "minor_units": 2500},
        {"currency": "USD", "minor_units": 1000},
    ]
    staff, room = report["utilization"]
    # 8 hours - 1 hour break - 1 hour leave = 6 hours per capacity unit.
    assert staff["eligible_minutes"] == 720 and room["eligible_minutes"] == 360
    assert staff["reserved_minutes"] == room["reserved_minutes"] == 135
    assert staff["utilization_percent"] == 18.75 and room["utilization_percent"] == 37.5
    assert report["services"][0]["appointments"] == 3
    assert sum(r["appointments"] for r in report["hours"]) == 3
    assert report["trends"][0]["total"] == 4


def test_zero_denominator_outside_time_and_empty_rates_are_not_zero_percent() -> None:
    items, locations, units = fixture()
    items[0].data.active = False
    report = summarize(
        AnalyticsQuery(start=DAY, end=DAY), "UTC", [booking(9)], items, locations, units, NOW
    )
    assert report["utilization"][0]["utilization_percent"] is None
    assert report["utilization"][0]["outside_eligible_minutes"] == 45
    assert report["no_show_rate"] is None
    empty = summarize(AnalyticsQuery(start=DAY, end=DAY), "UTC", [], items, locations, units, NOW)
    assert empty["cancellation_rate"] is None and empty["no_show_rate"] is None


def test_range_clipping_filters_and_formula_safe_csv() -> None:
    items, locations, units = fixture()
    row = booking(9)
    row.slot.occupied_from = at(0) - timedelta(minutes=15)
    row.slot.starts_at = at(0) - timedelta(minutes=10)
    row.slot.occupied_until = at(0, 30)
    report = summarize(
        AnalyticsQuery(start=DAY, end=DAY), "UTC", [row], items, locations, units, NOW
    )
    assert report["total"] == 0 and report["utilization"][0]["reserved_minutes"] == 30
    filtered = summarize(
        AnalyticsQuery(start=DAY, end=DAY, employee_id=uuid4()),
        "UTC",
        [booking()],
        items,
        locations,
        units,
        NOW,
    )
    assert filtered["total"] == 0 and all(r["kind"] != "staff" for r in filtered["utilization"])
    report = summarize(
        AnalyticsQuery(start=DAY, end=DAY), "UTC", [booking()], items, locations, units, NOW
    )
    parsed = list(csv.reader(io.StringIO(export_csv(report))))
    assert next(r for r in parsed if r[0] == "service")[1] == "'=HYPERLINK(1)"
    assert "Private customer" not in export_csv(report)


@pytest.mark.parametrize("day,hours", [(date(2026, 3, 29), 23), (date(2026, 10, 25), 25)])
def test_dst_denominator_uses_elapsed_time(day: date, hours: int) -> None:
    weekly = [WeeklyInterval(weekday=6, start=0, end=1440)]
    location = LocationView(id=LOC, name="Office", timezone="Europe/Berlin", weekly=weekly)
    staff = CatalogView(
        id=STAFF,
        data=StaffInput(name="Alex", location_id=LOC, availability=Availability(weekly=weekly)),
    )
    report = summarize(
        AnalyticsQuery(start=day, end=day),
        "Europe/Berlin",
        [],
        [staff],
        [location],
        {STAFF: {STAFF_UNIT}},
        NOW,
    )
    assert report["utilization"][0]["eligible_minutes"] == hours * 60


@pytest.mark.parametrize(
    "name", ["=1+1", "+cmd", "-1+2", "@SUM(1)", "  =1", "\t=1", "\r=1", "\n=1"]
)
def test_csv_defends_formula_prefixes(name: str) -> None:
    items, locations, units = fixture()
    items[0].data.name = name
    report = summarize(AnalyticsQuery(start=DAY, end=DAY), "UTC", [], items, locations, units, NOW)
    rows = list(csv.reader(io.StringIO(export_csv(report))))
    assert all(r[1].startswith("'") for r in rows if r[0] == "staff")


def test_range_validation() -> None:
    with pytest.raises(ValidationError):
        AnalyticsQuery(start=DAY, end=DAY + timedelta(days=93))
    with pytest.raises(ValidationError):
        AnalyticsQuery(start=DAY, end=DAY - timedelta(days=1))


def test_service_filter_uses_current_qualifications_and_closures() -> None:
    items, locations, units = fixture()
    skill = UUID(int=99)
    staff = items[0].data
    assert isinstance(staff, StaffInput)
    staff.qualifications = [Qualification(skill_id=skill, valid_until=DAY - timedelta(days=1))]
    items.extend(
        [
            CatalogView(id=skill, data=SkillInput(name="Qualified")),
            CatalogView(
                id=SERVICE, data=ServiceInput(name="Visit", location_ids=[LOC], skill_ids=[skill])
            ),
        ]
    )
    report = summarize(
        AnalyticsQuery(start=DAY, end=DAY, service_id=SERVICE),
        "UTC",
        [booking()],
        items,
        locations,
        units,
        NOW,
    )
    assert report["total"] == 1
    assert report["utilization"][0]["eligible_minutes"] == 0
    assert report["utilization"][0]["outside_eligible_minutes"] == 45
    locations[0].exceptions = [ExceptionInput(day=DAY, kind="holiday", intervals=[])]
    closed = summarize(
        AnalyticsQuery(start=DAY, end=DAY), "UTC", [booking()], items, locations, units, NOW
    )
    assert all(row["eligible_minutes"] == 0 for row in closed["utilization"])
