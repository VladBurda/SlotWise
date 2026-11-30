from dataclasses import replace
from datetime import UTC, date, datetime
from uuid import UUID

import pytest
from pydantic import ValidationError
from test_scheduling import NOW, fixture

from slotwise.catalog.schemas import CatalogView, Requirement, ResourceInput
from slotwise.scheduling.engine import Occupied, Unit, feasible_slots
from slotwise.scheduling.optimization import RecommendationInput, Weights, recommend


def test_customer_preference_improves_baseline_without_breaking_hard_window() -> None:
    snapshot, query = fixture()
    data = RecommendationInput(
        query=query,
        window_start=540,
        window_end=1020,
        preferred_minute=840,
        weights=Weights(gaps=0, workload=0, switching=0, resources=0, preference=10),
    )
    result = recommend(snapshot, data, NOW)
    assert result.status == "optimal"
    assert result.recommended_score < result.baseline_score
    assert result.slots[0].slot.starts_at.hour == 14
    feasible = feasible_slots(snapshot, query, NOW, local_window=(540, 1020)).slots
    assert all(item.slot in feasible for item in result.slots)
    assert result.elapsed_ms >= result.solver_ms >= 0


def test_workload_balancing_chooses_less_loaded_qualified_employee() -> None:
    snapshot, query = fixture()
    second = CatalogView(
        id=UUID(int=5), data=snapshot.items[0].data.model_copy(update={"name": "Sam"})
    )
    snapshot = replace(
        snapshot,
        items=(*snapshot.items, second),
        units=(*snapshot.units, Unit(UUID(int=6), second.id)),
        occupied=(
            Occupied(
                UUID(int=3),
                datetime(2026, 11, 23, 6, tzinfo=UTC),
                datetime(2026, 11, 23, 9, tzinfo=UTC),
            ),
        ),
    )
    data = RecommendationInput(
        query=query,
        window_start=600,
        window_end=720,
        weights=Weights(gaps=0, workload=10, switching=0, resources=0, preference=0),
    )
    result = recommend(snapshot, data, NOW)
    assert result.recommended_score < result.baseline_score
    assert all(item.slot.employee_id == second.id for item in result.slots)
    assert len({i.slot.starts_at for i in result.slots}) == len(result.slots)
    # A required employee is a hard constraint, even with an opposing soft preference.
    data.query.employee_id = UUID(int=2)
    data.preferred_employee_id = second.id
    assert all(i.slot.employee_id == UUID(int=2) for i in recommend(snapshot, data, NOW).slots)


def test_gap_preference_uses_buffered_occupancy() -> None:
    snapshot, query = fixture()
    snapshot.service.buffer_before_minutes = 15
    snapshot = replace(
        snapshot,
        occupied=(
            Occupied(
                UUID(int=3),
                datetime(2026, 11, 23, 9, tzinfo=UTC),
                datetime(2026, 11, 23, 10, tzinfo=UTC),
            ),
        ),
    )
    data = RecommendationInput(
        query=query,
        window_start=600,
        window_end=720,
        count=1,
        weights=Weights(gaps=10, workload=0, switching=0, resources=0, preference=0),
    )
    result = recommend(snapshot, data, NOW)
    assert result.slots[0].slot.starts_at == datetime(2026, 11, 23, 10, 15, tzinfo=UTC)
    assert result.slots[0].components["gaps"] == 0


def test_timeout_fallback_and_empty_search() -> None:
    snapshot, query = fixture()
    data = RecommendationInput(query=query)
    result = recommend(snapshot, data, NOW, solver_seconds=0)
    assert result.status == "fallback" and result.slots == result.baseline
    data.query.employee_id = UUID(int=999)
    empty = recommend(snapshot, data, NOW)
    assert empty.status == "empty" and not empty.slots


@pytest.mark.parametrize("day", [date(2026, 3, 29), date(2026, 10, 25)])
def test_dst_recommendations_preserve_feasible_instants(day: date) -> None:
    snapshot, query = fixture("Europe/Berlin")
    query.start = day
    now = datetime(day.year, day.month, day.day - 1, tzinfo=UTC)
    data = RecommendationInput(query=query, window_start=60, window_end=240, count=10)
    result = recommend(snapshot, data, now)
    feasible = feasible_slots(snapshot, query, now, local_window=(60, 240)).slots
    assert all(i.slot in feasible for i in result.slots)
    assert len({i.slot.starts_at for i in result.slots}) == len(result.slots)


def test_invalid_preferences_and_truncation() -> None:
    snapshot, query = fixture()
    with pytest.raises(ValidationError):
        RecommendationInput(query=query, window_start=700, window_end=600)
    with pytest.raises(ValidationError):
        Weights(gaps=-1)
    query.days = 7
    result = recommend(snapshot, RecommendationInput(query=query), NOW)
    assert result.truncated and result.candidate_count == 500
    assert result.recommended_score <= result.baseline_score


def test_unavailable_solver_keeps_ordinary_availability(monkeypatch: pytest.MonkeyPatch) -> None:
    snapshot, query = fixture()
    monkeypatch.setattr("slotwise.scheduling.optimization.cp_model", None)
    result = recommend(snapshot, RecommendationInput(query=query), NOW)
    assert result.status == "fallback" and result.slots == result.baseline


def test_resource_preferences_and_continuity_only_rank_feasible_assignments() -> None:
    snapshot, query = fixture()
    resource = ResourceInput(
        name="Room",
        resource_type="room",
        location_id=snapshot.location.id,
        availability=snapshot.items[0].data.availability,
    )
    rooms = tuple(CatalogView(id=UUID(int=i), data=resource) for i in (7, 8))
    snapshot.service.requirements = [Requirement(resource_type="room")]
    prior = UUID(int=123)
    snapshot = replace(
        snapshot,
        items=(*snapshot.items, *rooms),
        units=(*snapshot.units, Unit(UUID(int=70), UUID(int=7)), Unit(UUID(int=80), UUID(int=8))),
        occupied=(
            Occupied(
                UUID(int=3),
                datetime(2026, 11, 23, 8, tzinfo=UTC),
                datetime(2026, 11, 23, 9, tzinfo=UTC),
                prior,
            ),
            Occupied(
                UUID(int=80),
                datetime(2026, 11, 23, 8, tzinfo=UTC),
                datetime(2026, 11, 23, 9, tzinfo=UTC),
                prior,
            ),
            Occupied(
                UUID(int=70),
                datetime(2026, 11, 23, 9, tzinfo=UTC),
                datetime(2026, 11, 23, 10, tzinfo=UTC),
                UUID(int=124),
            ),
        ),
    )
    data = RecommendationInput(
        query=query,
        window_start=540,
        window_end=720,
        count=1,
        preferred_resource_ids=[UUID(int=8)],
        weights=Weights(gaps=0, workload=0, switching=10, resources=10, preference=0),
    )
    result = recommend(snapshot, data, NOW)
    best = result.slots[0]
    assert best.slot.resources[0].resource_id == UUID(int=8)
    assert best.components["switching"] == best.components["resources"] == 0
    assert best.slot in feasible_slots(snapshot, query, NOW, local_window=(540, 720)).slots
