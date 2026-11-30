"""Run in the test image: python benchmarks/optimization.py. Synthetic data only."""

import json
import platform
from dataclasses import replace
from datetime import UTC, date, datetime
from statistics import median
from uuid import UUID

import ortools

from slotwise.business.schemas import LocationView, Policies, WeeklyInterval
from slotwise.catalog.schemas import Availability, CatalogView, ServiceInput, StaffInput
from slotwise.scheduling.engine import Occupied, Snapshot, Unit
from slotwise.scheduling.optimization import RecommendationInput, Weights, recommend
from slotwise.scheduling.schemas import AvailabilityQuery


def run() -> None:
    weekly = [WeeklyInterval(weekday=d, start=540, end=1020) for d in range(7)]
    location = LocationView(
        id=UUID(int=1), name="Benchmark", timezone="Europe/Berlin", weekly=weekly
    )
    staff = tuple(
        CatalogView(
            id=UUID(int=10 + i),
            data=StaffInput(
                name=f"Staff {i}", location_id=location.id, availability=Availability(weekly=weekly)
            ),
        )
        for i in range(10)
    )
    units = tuple(Unit(UUID(int=100 + i), item.id) for i, item in enumerate(staff))
    blocks = tuple(
        Occupied(
            unit.id,
            datetime(2026, 12, 7, 8, tzinfo=UTC),
            datetime(2026, 12, 7, 10 + i % 3, tzinfo=UTC),
        )
        for i, unit in enumerate(units[:8])
    )
    snapshot = Snapshot(
        ServiceInput(name="Visit", location_ids=[location.id]),
        location,
        Policies(minimum_notice_minutes=0),
        staff,
        units,
        blocks,
    )
    query = AvailabilityQuery(
        service_id=UUID(int=2), location_id=location.id, start=date(2026, 12, 7)
    )
    now = datetime(2026, 12, 6, tzinfo=UTC)
    cases = [
        (
            "customer-time",
            replace(snapshot, occupied=()),
            RecommendationInput(
                query=query,
                preferred_minute=840,
                weights=Weights(gaps=0, workload=0, switching=0, resources=0, preference=10),
            ),
        ),
        (
            "workload",
            snapshot,
            RecommendationInput(
                query=query,
                window_start=780,
                window_end=1020,
                weights=Weights(gaps=0, workload=10, switching=0, resources=0, preference=0),
            ),
        ),
        ("bounded-week", snapshot, RecommendationInput(query=query.model_copy(update={"days": 7}))),
    ]
    reports = []
    for name, state, data in cases:
        recommend(state, data, now)  # warm native solver/runtime
        results = [recommend(state, data, now) for _ in range(10)]
        assert all(r.recommended_score <= r.baseline_score for r in results)
        timings = sorted(r.elapsed_ms for r in results)
        last = results[-1]
        reports.append(
            {
                "case": name,
                "runs": len(results),
                "median_ms": median(timings),
                "p95_ms": timings[-1],
                "candidates": last.candidate_count,
                "truncated": last.truncated,
                "status": last.status,
                "baseline_score": last.baseline_score,
                "recommended_score": last.recommended_score,
            }
        )
    print(
        json.dumps(
            {
                "python": platform.python_version(),
                "platform": platform.platform(),
                "ortools": ortools.__version__,
                "cases": reports,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    run()
