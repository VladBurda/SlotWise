# Phase 11 release evidence

## Scope and reproducibility

Local verification uses Docker on Ubuntu WSL2, PostgreSQL 17, Redis 7, Python 3.13,
React/TypeScript and Chromium desktop/iPhone emulation. Locked dependencies and
the Compose build are the reproducible runtime. Windows cannot load the current
OR-Tools native library; the documented fallback works there, while optimization
is verified in Linux. This is a portfolio release candidate, not a production SLA.

## Demo

```sh
docker compose exec -T backend .venv/bin/python -m slotwise.demo --local-demo --start 2026-11-16
```

Sign in locally as `owner@demo.example.com`, password `Local-demo-only-42!`.
These are deliberately public **local demo credentials only**. The command refuses
non-development environments and an existing demo owner/workspace; it does not
reset or delete any data. Each service write commits normally; an interrupted seed
requires a fresh local database rather than overwriting partially created records.
Do not invoke it concurrently. The public booking page starts unpublished.

The four-week fixture has 2 locations, 8 technicians, 5 bays, 3 diagnostic devices,
12 services, 50 distinct synthetic customer names and 240 appointments. Customers
are internal booking names, not 50 login accounts. Leave, maintenance, buffers,
cancellations and completed/no-show outcomes exercise actual scheduling services.
The CLI simulates an earlier clock only in its own process to construct history;
it never disables eligibility or database constraints. The snapshot is start + 13
days. Choose an explicit Monday to move the fixture. The input sequence and counts
are repeatable; UUIDs, password salts, audit timestamps and equivalent assignment
tie-breaks are intentionally not byte-identical across databases.

For the checked-in walkthrough choose analytics 2026-11-16 through 2026-12-11.
The calendar screenshot uses 2026-12-01. Run browser captures with
`SLOTWISE_FULL_STACK=1 SLOTWISE_DEMO_CAPTURE=1` after seeding. Fixtures are synthetic;
real account tests create separate workspaces and never clear application data.

## Performance

```sh
docker compose exec -T backend .venv/bin/python -m slotwise.benchmark --start 2026-11-16 --end 2026-12-11
```

[Raw analytics samples](benchmarks/analytics.json): 240 appointments, 2 locations,
26 calendar days, ten serial service calls. Median **78.45 ms**, maximum **133.222 ms**,
12 SELECTs per report. Batching location schedules reduced schedule SELECTs from
**6 to 3** for two locations (previously 3 per location, now 3 total). The catalog
limit also bounds the database fetch to 1,001 rows before rejecting oversize reports.
These measurements include local PostgreSQL/service work, not HTTP/TLS/browser
latency, and ran alongside local verification activity. They are not throughput or
production-tail-latency claims. [Optimization benchmarks](OPTIMIZATION.md) separately
measure bounded recommendation quality and calculation time.

## Concurrency and recovery

Real PostgreSQL tests exercise exclusive and pooled capacity claims, identical-key
retries, reschedule rollback, refresh reuse, owner-demotion races, stale configuration
edits, attendance decisions, worker leases and waitlist acceptance. The workspace
lock deliberately serializes scheduling writes within one tenant. Different tenants
do not share that row lock. Database exclusion constraints are the final capacity
backstop. No claim is made about high-volume throughput.

The local backup rehearsal restored 308 appointments, 478 allocations, 145 workspaces,
163 users and 610 booking events into a separate temporary database, matching source
counts and migration `0009`. Those totals include prior synthetic acceptance fixtures.
`pg_restore --exit-on-error` restored constraints successfully. The temporary restore
database was removed; the application database was preserved.

## Accessibility review

Shared skip navigation reaches a focusable main landmark on account, workspace and
portal pages. Desktop browser checks verify Tab/Enter focus transfer. Existing forms
have labels, error/status announcements and keyboard controls; calendar details use
a native modal dialog, with button alternatives to dragging/resizing. Charts have
keyboard-enabled Recharts rendering and full text/table values. Mobile viewport
checks and screenshots cover analytics and the booking lifecycle. Wide capacity
tables scroll within their container. This is a focused review, not a WCAG audit or
screen-reader certification; independent assistive-technology testing remains useful.

## Release boundaries

No public deployment, real SMTP delivery, TLS certificate, penetration test or
dependency-vulnerability scan was performed. The managed security tool could not
start; the manual source review is recorded separately in [security review](SECURITY_REVIEW.md).
Production settings/topology are validated locally; operator secrets, TLS, alerting,
off-host backups and real-data retention decisions remain deployment prerequisites.
No repository tag or external release is published without an explicit request.


## Verification totals

The full backend run passed 148 tests. Subsequent focused checks passed the added
rate-limit regression, four portal checks, and all four final demo/rate/log tests,
including real demo login: 149 backend tests covered across runs. All 60 frontend
unit tests passed. Twelve existing desktop/mobile browser checks passed; the two
new demo checks passed after correcting the synthetic email fixture. Ruff, format,
mypy, TypeScript, ESLint, Prettier, migration consistency, production topology
validation and built-stack smoke checks passed. CI now runs demo walkthroughs,
restore verification and API replacement checks as well as the existing suite.

The final proxy/keyboard/demo browser selection passed all eight checks across the
focused runs. An initial run hit Windows-to-WSL connection refusals during host
startup; with an attached WSL session, the checks passed. Final desktop/mobile
screenshots were inspected. The API replacement probe changed 172.18.0.6 to
172.18.0.9 and passed readiness through unchanged Nginx, confirming dynamic DNS
recovery. This operation creates/removes only an inert temporary address-holder
container and replaces the local API container, preserving database volumes.
