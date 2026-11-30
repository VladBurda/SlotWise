# Scheduling recommendations (Phase 9)

Owners and managers can search availability in the appointment editor, then use
**Find a better fit** to compare alternatives. Choose a required daily time window,
optional preferred time/employee/resource, and weights from 0–10. Preferences apply
to that search; they are not saved as workspace-wide defaults. Select one result
and use the normal review/confirmation flow. Rescheduling supports the same flow.

## Hard rules and candidate boundary

The existing deterministic engine generates feasible candidates before ranking.
Hours, qualifications, resources, capacity, location, buffers, notice, horizon,
duration and the requested local time window remain hard constraints. A required
employee in the availability query is also hard; preferred employee is soft.
The whole service interval must fit the time window. Buffers still fit operating
hours/capacity. DST folds retain distinct UTC instants; nonexistent times are absent.

Recommendation generation enumerates eligible employees per start time. It retains
the deterministic resource assignment and first free staff capacity unit for each
candidate; it does not exhaustively enumerate interchangeable resource/unit sets.
Resource preferences can favor times where a preferred resource is the feasible
canonical assignment. They cannot force a resource into an incompatible service.

Searches cover at most seven local dates and 500 time/employee candidates in
chronological/employee-ID order. The API ignores the availability query's display
limit and applies this fixed cap. `truncated` means later times or employees were
not evaluated. There is no global optimality claim outside the candidate set.
Incomplete configuration warnings from availability are retained.

## Objective

Each candidate has an integer cost: sum of `weight * component`.

| Component | Exact definition | Default weight |
| --- | --- | --- |
| gaps | Minutes from buffered interval to closest previous/following reservation on the same staff capacity unit and local date, capped at 480; 480 if none | 3 |
| workload | Already reserved staff unit-minutes overlapping the local date, divided by active capacity-unit count, rounded down | 2 |
| switching | Resource IDs added/removed versus the immediately preceding booking on that staff unit/date, multiplied by 60; zero without a predecessor | 1 |
| resources | Number of requested resource IDs absent from assignment, multiplied by 60 | 1 |
| preference | Absolute local start-minute distance from preferred time, plus 60 for an unmet employee preference | 3 |

These are transparent local proxies, not measured utilization percentages or a
whole-business workload objective. Workload includes buffered reservations, not
working-hour denominators; staff with different shift lengths are not normalized
by shift length. Gap scoring favors adjacency rather than calculating a global
idle-time reduction. Switching compares resource identities, not equipment units.

OR-Tools CP-SAT selects up to ten alternatives with distinct start instants. One
Boolean variable represents each feasible candidate. The model fixes the requested
count (bounded by distinct available starts), allows at most one candidate per
start, and minimizes combined cost. Candidate index is a lower-priority tie-break.
Results are displayed by cost, time and employee ID. Alternatives may overlap each
other: this is a recommendation list for **one** appointment, not a joint schedule.

The baseline selects the earliest distinct starts and first eligible employee at
each start from the same candidate set/window. Both lists have the same count and
use the same cost function. A feasible solver result is used only when its combined
cost is no worse than the baseline. Scores are comparable within that search only.
Zero weights disable a preference, never a hard constraint.

## Runtime and failure behavior

One solver thread, fixed random seed, and a 250 ms solver limit bound CP-SAT work.
Generation retains the scheduling engine's search budget and 500-candidate cap.
`elapsed_ms` measures candidate generation, scoring, model construction and solving;
`solver_ms` measures solving only. Neither includes database access, thread-pool
queueing, import/startup cost or HTTP overhead. The solver limit is not a total
request deadline.

Statuses distinguish `optimal` within the candidate/model boundary, `feasible`
within the limit, `fallback` (earliest baseline) and `empty`. Missing/unloadable
native libraries or no acceptable solver solution use fallback. The Windows host
could not load the OR-Tools native library during verification; Docker/Linux is
the verified optimizer runtime. Ordinary booking remains available on either path.
Search-budget/invalid-input errors are explicit 422 responses, not empty results.

The API snapshots configuration and occupancy under the workspace guard, releases
the database transaction, then ranks in a worker thread. It never writes bookings.
Confirmation revalidates live availability through the unchanged booking service,
idempotency handling and database exclusion constraints. Recommendations are not
holds and may become stale. A failed booking refreshes recommendation queries.

## API

`POST /api/v1/workspaces/{workspace_id}/recommendations` requires verified
owner/manager access and the usual session, Origin and CSRF protections.

Body: `query` (AvailabilityQuery), `weights`, `window_start`/`window_end` (local
minutes 0–1440), optional `preferred_minute`, `preferred_employee_id`, up to 20
`preferred_resource_ids`, and `count` (1–10, default 5). IDs and excluded bookings
are checked within the workspace. Customer/public endpoints do not expose internal
ranking details. No new database migration is needed.

Response: ranked `slots` with cost/components; `baseline`; combined baseline and
recommended costs; status; candidate count; truncation/warnings; timezone,
computed timestamp, elapsed/solver milliseconds and an advisory notice.

## Reproducible measurements

Run from the repository root with the Docker test image built:

```sh
docker compose run --rm --no-deps -v ./backend/benchmarks:/app/benchmarks:ro test .venv/bin/python benchmarks/optimization.py
```

The script uses synthetic ten-employee schedules, one warm-up and ten measured
runs per case. It asserts recommended cost never exceeds the earliest baseline.
Raw environment/results: [optimization.json](benchmarks/optimization.json).
The nearest-rank p95 of ten runs is the largest sample; these are local smoke
benchmarks, not production latency guarantees or business impact estimates.

| Scenario | Candidates | Median ms | p95 ms | Baseline cost | Recommended cost |
| --- | --- | --- | --- | --- | --- |
| Preferred customer time | 310 | 16.51 | 23.01 | 13500 | 900 |
| Staff workload | 150 | 9.85 | 10.59 | 6000 | 0 |
| Bounded week | 500, truncated | 37.81 | 43.19 | 7200 | 1590 |

Tests independently cover preference/gap/resource/workload behavior, hard staff
selection, DST, truncation, validation, timeout/native-library fallback, ownership,
no-write recommendations, and booking conflicts after recommendation. Browser tests
select recommendations and complete booking on desktop/mobile.

References: [CP-SAT status and integer models](https://developers.google.com/optimization/cp/cp_solver),
[solver time limits](https://developers.google.com/optimization/cp/cp_tasks).
