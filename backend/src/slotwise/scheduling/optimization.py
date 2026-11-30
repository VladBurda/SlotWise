"""Bounded single-appointment alternatives; never a joint booking plan."""

from datetime import datetime, timedelta
from time import perf_counter
from types import ModuleType
from typing import Literal, Self
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import Field, model_validator

from slotwise.business.schemas import Input
from slotwise.scheduling.engine import Snapshot, feasible_slots
from slotwise.scheduling.schemas import AvailabilityQuery, Slot

cp_model: ModuleType | None
try:
    from ortools.sat.python import cp_model as _cp_model
except (ImportError, OSError):
    cp_model = None
else:
    cp_model = _cp_model


class Weights(Input):
    gaps: int = Field(default=3, ge=0, le=10)
    workload: int = Field(default=2, ge=0, le=10)
    switching: int = Field(default=1, ge=0, le=10)
    resources: int = Field(default=1, ge=0, le=10)
    preference: int = Field(default=3, ge=0, le=10)


class RecommendationInput(Input):
    query: AvailabilityQuery
    weights: Weights = Field(default_factory=Weights)
    window_start: int = Field(default=0, ge=0, le=1439)
    window_end: int = Field(default=1440, ge=1, le=1440)
    preferred_minute: int | None = Field(default=None, ge=0, le=1439)
    preferred_employee_id: UUID | None = None
    preferred_resource_ids: list[UUID] = Field(default_factory=list, max_length=20)
    count: int = Field(default=5, ge=1, le=10)

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.window_end <= self.window_start:
            raise ValueError("The daily time window must be ordered")
        return self


class RankedSlot(Input):
    slot: Slot
    score: int
    components: dict[str, int]


class Recommendations(Input):
    slots: list[RankedSlot]
    baseline: list[RankedSlot]
    baseline_score: int
    recommended_score: int
    status: Literal["optimal", "feasible", "fallback", "empty"]
    candidate_count: int
    truncated: bool
    warnings: tuple[str, ...]
    timezone: str
    computed_at: datetime
    elapsed_ms: float
    solver_ms: float
    notice: str = (
        "Alternatives for one appointment, not reservations. "
        "Lower scores are better within this search."
    )


def components(snapshot: Snapshot, slot: Slot, data: RecommendationInput) -> dict[str, int]:
    zone = ZoneInfo(snapshot.location.timezone)
    local = slot.starts_at.astimezone(zone)
    day_start = datetime.combine(local.date(), datetime.min.time(), zone)
    day_end = day_start + timedelta(days=1)
    units = {u.id: u.item_id for u in snapshot.units}
    staff_units = {u.id for u in snapshot.units if u.item_id == slot.employee_id}
    # Reserved unit-minutes per active staff capacity unit on the candidate local date.
    load = sum(
        max(0, int((min(b.end, day_end) - max(b.start, day_start)).total_seconds() // 60))
        for b in snapshot.occupied
        if b.unit_id in staff_units
    ) // max(1, len(staff_units))
    blocks = [
        b
        for b in snapshot.occupied
        if b.unit_id == slot.employee_unit_id and b.end > day_start and b.start < day_end
    ]
    before = [b for b in blocks if b.end <= slot.occupied_from]
    after = [b for b in blocks if b.start >= slot.occupied_until]
    previous = max(before, key=lambda b: b.end) if before else None
    following = min(after, key=lambda b: b.start) if after else None
    gaps = [int((slot.occupied_from - previous.end).total_seconds() // 60)] if previous else []
    if following:
        gaps.append(int((following.start - slot.occupied_until).total_seconds() // 60))
    selected_resources = {r.resource_id for r in slot.resources}
    resource_items = {i.id for i in snapshot.items if i.data.kind == "resources"}
    prior_resources = {
        units.get(b.unit_id)
        for b in snapshot.occupied
        if previous
        and previous.appointment_id is not None
        and b.appointment_id == previous.appointment_id
        and units.get(b.unit_id) in resource_items
    }
    switches = (
        len(selected_resources.symmetric_difference(prior_resources))
        if previous and previous.appointment_id
        else 0
    )
    preference = (
        abs(local.hour * 60 + local.minute - data.preferred_minute)
        if data.preferred_minute is not None
        else 0
    )
    if data.preferred_employee_id and data.preferred_employee_id != slot.employee_id:
        preference += 60
    return {
        "gaps": min(min(gaps, default=480), 480),
        "workload": load,
        "switching": switches * 60,
        "resources": len(set(data.preferred_resource_ids) - selected_resources) * 60,
        "preference": preference,
    }


def recommend(
    snapshot: Snapshot, data: RecommendationInput, now: datetime, *, solver_seconds: float = 0.25
) -> Recommendations:
    started = perf_counter()
    result = feasible_slots(
        snapshot,
        data.query.model_copy(update={"limit": 500}),
        now,
        local_window=(data.window_start, data.window_end),
        all_staff=True,
    )
    weights = data.weights.model_dump()
    ranked = []
    for slot in result.slots:
        costs = components(snapshot, slot, data)
        ranked.append(
            RankedSlot(
                slot=slot,
                components=costs,
                score=sum(weights[key] * value for key, value in costs.items()),
            )
        )
    # Baseline preserves ordinary availability: earliest time, stable first eligible employee.
    baseline = []
    seen = set()
    for item in ranked:
        if item.slot.starts_at not in seen:
            baseline.append(item)
            seen.add(item.slot.starts_at)
        if len(baseline) == data.count:
            break
    count = len(baseline)
    selected = baseline
    state: Literal["optimal", "feasible", "fallback", "empty"] = (
        "empty" if not ranked else "fallback"
    )
    solver_ms = 0.0
    if ranked and cp_model is not None:
        model = cp_model.CpModel()
        choices = [model.new_bool_var(f"slot_{i}") for i in range(len(ranked))]
        model.add(sum(choices) == count)
        # Distinct start times keep recommendations useful; each is an independent alternative.
        for start in seen | {item.slot.starts_at for item in ranked}:
            model.add(
                sum(choices[i] for i, item in enumerate(ranked) if item.slot.starts_at == start)
                <= 1
            )
        model.minimize(
            sum(
                choices[i] * (item.score * (len(ranked) * count + 1) + i)
                for i, item in enumerate(ranked)
            )
        )
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = solver_seconds
        solver.parameters.num_search_workers = 1
        solver.parameters.random_seed = 0
        tick = perf_counter()
        status = solver.solve(model)
        solver_ms = (perf_counter() - tick) * 1000
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            proposed = [item for i, item in enumerate(ranked) if solver.boolean_value(choices[i])]
            if sum(i.score for i in proposed) <= sum(i.score for i in baseline):
                selected = sorted(
                    proposed, key=lambda i: (i.score, i.slot.starts_at, i.slot.employee_id)
                )
                state = "optimal" if status == cp_model.OPTIMAL else "feasible"
    return Recommendations(
        slots=selected,
        baseline=baseline,
        baseline_score=sum(i.score for i in baseline),
        recommended_score=sum(i.score for i in selected),
        status=state,
        candidate_count=len(ranked),
        truncated=result.truncated,
        warnings=result.warnings,
        timezone=snapshot.location.timezone,
        computed_at=now,
        elapsed_ms=round((perf_counter() - started) * 1000, 3),
        solver_ms=round(solver_ms, 3),
    )
