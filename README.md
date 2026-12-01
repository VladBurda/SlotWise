# SlotWise

Appointment scheduling that accounts for staff, working hours, equipment and shared
capacity. A Python/TypeScript portfolio application with transactional bookings,
customer self-service, waitlists, scheduling recommendations and business analytics.

![Auto Service Center analytics](docs/screenshots/demo-analytics-desktop.png)

[Mobile analytics](docs/screenshots/demo-analytics-mobile.png) ·
[Calendar](docs/screenshots/demo-calendar-desktop.png) ·
[Release evidence](docs/RELEASE.md) · [Progress](PROGRESS.md)

## What it does

- Separate workspaces with verified accounts, invitations and role-based permissions.
- Locations, holidays, split hours, staff leave, qualifications, equipment maintenance,
  capacity units, resource pools and service requirements.
- Deterministic availability and atomic booking, cancellation and rescheduling with
  version checks, idempotent retries and PostgreSQL exclusion constraints.
- Day/week/month/agenda calendars, staff/resource timelines, reviewed drag/resize
  changes and authenticated live invalidation with reconnect recovery.
- Published customer booking pages, one-use email access, owned booking history,
  reminders and expiring cancellation-waitlist offers.
- Optional OR-Tools recommendations with explicit preferences, baseline comparisons
  and a safe earliest-available fallback.
- Recorded attendance, eligible-time utilization, estimated revenue, Recharts and
  filtered CSV exports with formula-prefix protection.

## Run locally

Requires Docker Engine with Compose. The frontend development toolchain uses Node
22.12+ and pnpm 10.11.0; the backend uses uv and Python 3.13.

```sh
docker compose up --build --wait
```

Open [SlotWise](http://localhost:5173), [Mailpit](http://localhost:8025) and
[API documentation](http://localhost:5173/api/docs). Register, verify through Mailpit,
then create a workspace. All local email stays in Mailpit. The stack binds published
ports to loopback. `docker compose down` stops it while retaining database volumes.

For the populated local demonstration:

```sh
docker compose exec -T backend .venv/bin/python -m slotwise.demo --local-demo --start 2026-11-16
```

Sign in as **owner@demo.example.com** with **Local-demo-only-42!**. These credentials
are public and for the local demo only. The seed refuses production and repeat runs.
It creates 240 appointments, 50 synthetic customer names, 2 locations, 8 staff,
5 repair bays, 3 diagnostic devices and 12 services. Use analytics dates
2026-11-16–2026-12-11. [Demo lifecycle and boundaries](docs/RELEASE.md#demo).

On the development Windows machine, Docker runs inside Ubuntu WSL2. Run Docker
commands from that shell, or use:

```powershell
wsl -d Ubuntu -u root -- bash -lc 'cd /mnt/c/Vlad/python/SceduleManagementApp && docker compose up --build'
```

Keep an attached Compose/log terminal open if the host shuts down idle WSL sessions.
Database integration tests run reliably inside Docker on this host.

For hot reload, start only `postgres redis mailpit` in Compose. In `backend/`, copy
`.env.example` to `.env`, run `uv sync --frozen`, `uv run alembic upgrade head`, then
`uv run uvicorn slotwise.main:app --reload --no-access-log`. In `frontend/`, run
`pnpm install --frozen-lockfile` and `pnpm dev`. Vite proxies `/api` to port 8000.
Keep environment files untracked; development credentials are not deployment secrets.

## Architecture

```mermaid
flowchart LR
  UI[React / TypeScript] --> Proxy[Nginx / TLS ingress]
  Proxy --> API[FastAPI]
  API --> PG[(PostgreSQL)]
  API --> Redis[(Redis rate limits)]
  API --> Engine[Deterministic feasibility]
  Engine --> Solver[Optional CP-SAT ranking]
  PG --> Worker[Celery outbox / waitlist worker]
  Redis --> Worker
  Worker --> SMTP[SMTP / local Mailpit]
  API -- authenticated SSE invalidation --> UI
```

PostgreSQL owns durable state. Availability is advisory: each booking rechecks the
live schedule inside a workspace-locked transaction, allocates specific capacity
units, and commits its audit event and idempotency receipt together. A GiST exclusion
constraint rejects overlapping time ranges for the same unit even if application
validation misses a conflict. The lock favors correctness over within-tenant write
throughput. Retries reuse their original command and key. This is the short
[interview explanation](docs/SCHEDULING_ENGINE.md) of the concurrency strategy.

| Area | Documentation |
| --- | --- |
| Components and trust boundaries | [Architecture](docs/ARCHITECTURE.md) |
| Tables, constraints and ER diagram | [Database design](docs/DATABASE_DESIGN.md) |
| Endpoints and authorization | [API design](docs/API_DESIGN.md) |
| Feasibility and concurrency | [Scheduling engine](docs/SCHEDULING_ENGINE.md) |
| Optimization and measurements | [Recommendations](docs/OPTIMIZATION.md) |
| Email, retries and waitlists | [Notifications](docs/NOTIFICATIONS.md) |
| Metric formulas and attendance | [Analytics](docs/ANALYTICS.md) |
| Deployment, logs and recovery | [Deployment](docs/DEPLOYMENT.md) |
| Review coverage and limitations | [Security review](docs/SECURITY_REVIEW.md) |

## Verification

```sh
# backend/
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pytest

# frontend/
pnpm lint
pnpm format:check
pnpm build
pnpm test
pnpm exec playwright install chromium

# repository root, Docker environment
docker compose run --build --rm test
docker compose exec -T backend .venv/bin/alembic check
python3 infra/check_stack.py
python3 infra/check_release_config.py
bash infra/restore_check.sh
```

Run full browser tests from `frontend/` with `SLOTWISE_FULL_STACK=1`; add
`SLOTWISE_DEMO_CAPTURE=1` after seeding to include the demo and update its screenshots.
In PowerShell: `$env:SLOTWISE_FULL_STACK='1'; pnpm test:e2e`.
Without the full-stack flag, only shell checks run. Ordinary host pytest skips
PostgreSQL integration tests. Integration fixtures create/drop only their own random
schemas, never the application schema. CI builds the stack and runs real lifecycle
and concurrency checks. [Exact evidence and benchmark samples](docs/RELEASE.md).

## Deployment and limitations

Use the separate [production Compose configuration](docker-compose.production.yml)
with real secrets, SMTP and a TLS reverse proxy. It has no published API, database or
Redis ports and no Mailpit. [Deployment instructions](docs/DEPLOYMENT.md) cover
migrations, recovery, observability and release checks. No production service has
been deployed as part of this portfolio phase.

Availability is bounded; recommendations optimize one proposed appointment, not
whole-business rescheduling. Historical utilization uses current configuration.
Revenue is booked value, not payments. Attendance outcomes are final in this version.
SMTP can duplicate mail after a crash. There are no payments, automatic personal-data
retention/deletion, production alert routing or high-volume throughput guarantees.
The focused accessibility/source reviews are not certification or a penetration test.

## Next improvements

Measure workload before changing lock granularity; add operator-approved retention
and attendance corrections; validate production SMTP/TLS and disaster recovery;
expand assistive-technology testing and automate dependency advisory review.
See the [implementation roadmap](docs/IMPLEMENTATION_PLAN.md) for phase boundaries.
