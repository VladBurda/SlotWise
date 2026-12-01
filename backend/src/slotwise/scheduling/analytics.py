"""Explicit appointment cohorts and current-configuration capacity denominators."""

import csv
import io
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any, Self
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import field_validator, model_validator

from slotwise.business.schemas import Input, LocationView
from slotwise.catalog.availability import Window, merge, operating_windows
from slotwise.catalog.eligibility import eligible_staff
from slotwise.catalog.schemas import CatalogView, PoolInput, ResourceInput, ServiceInput, StaffInput
from slotwise.scheduling.engine import resource_matches
from slotwise.scheduling.schemas import BookingView


class AnalyticsQuery(Input):
    start: date
    end: date
    location_id: UUID | None = None
    service_id: UUID | None = None
    employee_id: UUID | None = None
    resource_id: UUID | None = None

    @field_validator("start", "end")
    @classmethod
    def bounded(cls, value: date) -> date:
        if not 1901 <= value.year <= 2099:
            raise ValueError("Choose dates between 1901 and 2099")
        return value

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if not 0 <= (self.end - self.start).days < 93:
            raise ValueError("Choose an inclusive range of 1 to 93 days")
        return self

    def bounds(self, timezone: str) -> tuple[datetime, datetime]:
        zone = ZoneInfo(timezone)
        return (
            datetime.combine(self.start, datetime.min.time(), zone).astimezone(UTC),
            datetime.combine(self.end + timedelta(days=1), datetime.min.time(), zone).astimezone(
                UTC
            ),
        )


def clip(windows: list[Window], left: datetime, right: datetime) -> list[Window]:
    return merge([(max(a, left), min(b, right)) for a, b in windows if a < right and b > left])


def minutes(windows: list[Window]) -> float:
    return sum((b - a).total_seconds() / 60 for a, b in merge(windows))


def percent(part: float, whole: float) -> float | None:
    return round(part / whole * 100, 2) if whole else None


def summarize(
    query: AnalyticsQuery,
    timezone: str,
    bookings: list[BookingView],
    items: list[CatalogView],
    locations: list[LocationView],
    active_units: dict[UUID, set[UUID]],
    computed_at: datetime,
) -> dict[str, Any]:
    left, right = query.bounds(timezone)
    zone = ZoneInfo(timezone)
    matching = [
        b
        for b in bookings
        if (query.location_id is None or b.location_id == query.location_id)
        and (query.service_id is None or b.service_id == query.service_id)
        and (query.employee_id is None or b.slot.employee_id == query.employee_id)
        and (
            query.resource_id is None
            or any(r.resource_id == query.resource_id for r in b.slot.resources)
        )
    ]
    cohort = [b for b in matching if left <= b.slot.starts_at < right]
    counts = {
        status: sum(b.status == status for b in cohort)
        for status in ("confirmed", "cancelled", "completed", "no_show")
    }
    revenue: dict[str, int] = defaultdict(int)
    popular: dict[UUID, dict[str, Any]] = {}
    trends: dict[str, dict[str, Any]] = {
        str(query.start + timedelta(days=i)): {
            "day": str(query.start + timedelta(days=i)),
            "total": 0,
            "completed": 0,
            "cancelled": 0,
            "no_show": 0,
        }
        for i in range((query.end - query.start).days + 1)
    }
    hours: list[dict[str, Any]] = [{"hour": f"{i:02d}:00", "appointments": 0} for i in range(24)]
    for booking in cohort:
        day_key = str(booking.slot.starts_at.astimezone(zone).date())
        trends[day_key]["total"] += 1
        if booking.status != "confirmed":
            trends[day_key][booking.status] += 1
        if booking.status in {"confirmed", "completed"}:
            revenue[booking.currency] += booking.price_minor
        if booking.status != "cancelled":
            hours[booking.slot.starts_at.astimezone(zone).hour]["appointments"] += 1
            row = popular.setdefault(
                booking.service_id,
                {"id": str(booking.service_id), "name": booking.service_name, "appointments": 0},
            )
            row["appointments"] += 1
    # Read receipt snapshots, not live allocation rows, so cancelled/outcome history is retained.
    reserved: dict[UUID, dict[UUID, list[Window]]] = defaultdict(lambda: defaultdict(list))
    for booking in matching:
        if booking.status == "cancelled":
            continue
        window = clip([(booking.slot.occupied_from, booking.slot.occupied_until)], left, right)
        reserved[booking.slot.employee_id][booking.slot.employee_unit_id].extend(window)
        for assignment in booking.slot.resources:
            for unit in assignment.unit_ids:
                reserved[assignment.resource_id][unit].extend(window)
    location_map = {location.id: location for location in locations}
    skills = {i.id for i in items if i.data.kind == "skills" and i.data.active}
    pools = {i.id: i.data for i in items if isinstance(i.data, PoolInput)}
    service = next(
        (i.data for i in items if i.id == query.service_id and isinstance(i.data, ServiceInput)),
        None,
    )
    utilization = []
    warnings: set[str] = set()
    for item in items:
        data = item.data
        if not isinstance(data, (StaffInput, ResourceInput)):
            continue
        if query.location_id and data.location_id != query.location_id:
            continue
        if isinstance(data, StaffInput) and query.employee_id and item.id != query.employee_id:
            continue
        if isinstance(data, ResourceInput) and query.resource_id and item.id != query.resource_id:
            continue
        location = location_map[data.location_id]
        local_left, local_right = (
            left.astimezone(ZoneInfo(location.timezone)),
            (right - timedelta(microseconds=1)).astimezone(ZoneInfo(location.timezone)),
        )
        eligible: list[Window] = []
        for offset in range((local_right.date() - local_left.date()).days + 1):
            day = local_left.date() + timedelta(days=offset)
            if not data.active:
                continue
            if service is not None:
                if isinstance(data, StaffInput) and not eligible_staff(
                    service, item.id, data, location.id, day, skills
                ):
                    continue
                if isinstance(data, ResourceInput) and (
                    not service.active
                    or location.id not in service.location_ids
                    or not any(
                        resource_matches(service, requirement, item.id, data, location.id, pools)
                        for requirement in service.requirements
                    )
                ):
                    continue
            try:
                eligible.extend(operating_windows(day, location, data.availability))
            except ValueError:
                warnings.add(
                    f"Could not evaluate {data.name} on {day}; utilization is unavailable."
                )
                eligible = []
                break
        eligible = clip(eligible, left, right)
        units = active_units.get(item.id, set())
        denominator = minutes(eligible) * len(units)
        used, covered = 0.0, 0.0
        for unit_id, blocks in reserved.get(item.id, {}).items():
            used += minutes(blocks)
            if unit_id in units:
                covered += minutes(
                    [
                        (max(a, c), min(b, d))
                        for a, b in merge(blocks)
                        for c, d in eligible
                        if max(a, c) < min(b, d)
                    ]
                )
        utilization.append(
            {
                "id": str(item.id),
                "name": data.name,
                "kind": data.kind,
                "eligible_minutes": round(denominator, 2),
                "reserved_minutes": round(used, 2),
                "eligible_reserved_minutes": round(covered, 2),
                "outside_eligible_minutes": round(used - covered, 2),
                "utilization_percent": percent(covered, denominator),
            }
        )
    return {
        "timezone": timezone,
        "start": query.start,
        "end": query.end,
        "computed_at": computed_at,
        "total": len(cohort),
        **counts,
        "unrecorded_past": sum(
            b.status == "confirmed" and b.slot.ends_at <= computed_at for b in cohort
        ),
        "cancellation_rate": percent(counts["cancelled"], len(cohort)),
        "no_show_rate": percent(counts["no_show"], counts["completed"] + counts["no_show"]),
        "estimated_revenue": [
            {"currency": currency, "minor_units": amount}
            for currency, amount in sorted(revenue.items())
        ],
        "trends": list(trends.values()),
        "hours": hours,
        "services": sorted(popular.values(), key=lambda i: (-i["appointments"], i["id"])),
        "utilization": utilization,
        "warnings": sorted(warnings),
    }


def safe_cell(value: object) -> str:
    text = str(value)
    # Quote-triggered formulas, including leading whitespace/control characters, stay inert.
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")):
        return "'" + text
    return text


def export_csv(report: dict[str, Any]) -> str:
    output = io.StringIO(newline="")
    writer = csv.writer(output, quoting=csv.QUOTE_ALL)

    def row(*values: object) -> None:
        writer.writerow([safe_cell(v) if v is not None else "" for v in values])

    row("section", "name", "value", "unit", "details")
    row("range", report["start"], report["end"], report["timezone"], report["computed_at"])
    for name in ("total", "confirmed", "completed", "cancelled", "no_show", "unrecorded_past"):
        row("summary", name, report[name], "appointments", "starts in selected date range")
    for name in ("cancellation_rate", "no_show_rate"):
        row("summary", name, report[name], "percent", "see metric definitions")
    for revenue in report["estimated_revenue"]:
        row(
            "estimated_revenue",
            revenue["currency"],
            revenue["minor_units"],
            "minor units",
            "confirmed + completed; not payments",
        )
    for item in report["trends"]:
        for key in ("total", "completed", "cancelled", "no_show"):
            row("trend", item["day"], item[key], "appointments", key)
    for item in report["hours"]:
        row(
            "start_hour",
            item["hour"],
            item["appointments"],
            "appointments",
            "excludes cancellations",
        )
    for item in report["services"]:
        row("service", item["name"], item["appointments"], "appointments", item["id"])
    for item in report["utilization"]:
        for key in (
            "eligible_minutes",
            "reserved_minutes",
            "eligible_reserved_minutes",
            "outside_eligible_minutes",
            "utilization_percent",
        ):
            row(item["kind"], item["name"], item[key], key, item["id"])
    for warning in report["warnings"]:
        row("warning", warning)
    return output.getvalue()
