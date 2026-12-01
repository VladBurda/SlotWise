# API design

## Implemented in Phase 1

| Method and path | Result |
| --- | --- |
| `GET /api/v1/health/live` | 200 `{ "status": "ok", "version": "0.1.0" }`; process responsive |
| `GET /api/v1/health/ready` | 200 `{ "status": "ready", "database": true, "redis": true }`; both checks passed |
| `GET /api/v1/health/ready` | 503 `{ "status": "unavailable", "database": false, "redis": true }`; booleans identify failing dependencies |
| `GET /api/docs` | Interactive OpenAPI documentation in development/test |
| `GET /api/openapi.json` | Machine-readable schema in development/test |

Health checks are unauthenticated and intentionally expose no hostnames or exceptions.
Readiness probes are bounded by `SLOTWISE_DEPENDENCY_TIMEOUT_SECONDS` per dependency
(default two seconds), run concurrently, and do not mutate data.

## Implemented in Phase 2

All following paths are under `/api/v1`. Mutations require an exact trusted Origin
and X-CSRF-Token matching the CSRF cookie; call GET `/auth/csrf` to initialize it.
Authenticated mutations also verify the session-bound CSRF digest. Cookies are
HttpOnly for access/refresh and Secure with a `__Host-` prefix in production.

| Method / path | Behavior |
| --- | --- |
| GET `/auth/csrf` | Initialize/read CSRF cookie and return csrf_token |
| POST `/auth/register` | name/email/password, 202 generic response, queue verification |
| POST `/auth/login` | email/password, user profile and session cookies |
| GET `/auth/me` | Current user id/name/email/verified; 401 if expired/revoked |
| POST `/auth/refresh` | Rotate cookies; consumed-token reuse revokes session family |
| POST `/auth/logout` | Revoke current session and clear cookies |
| POST `/auth/request-verification` | email, generic 202 response |
| POST `/auth/verify-email` | token; consume a one-hour link |
| POST `/auth/request-password-reset` | email, generic 202 response |
| POST `/auth/reset-password` | token/password; consume link, revoke all sessions |
| GET/POST `/workspaces` | List memberships/create owner workspace |
| GET `/workspaces/{id}` | Current-member workspace profile and role |
| GET `/workspaces/{id}/members` | Owner/manager team view |
| PATCH/DELETE `/workspaces/{id}/members/{user_id}` | Owner-only role change/removal; last owner protected |
| GET/POST `/workspaces/{id}/invitations` | Owner-only list/issue seven-day invite |
| DELETE `/workspaces/{id}/invitations/{invitation_id}` | Owner-only revoke, scoped lookup |
| POST `/invitations/accept` | Verified invited account + token; one-time membership creation |

Phase 2 lists use bounded `offset` (>=0) and `limit` (1–100, default100) and return
arrays. The UI pages member/invitation lists and loads workspace pages. Keyset list
envelopes are a future contract for growing scheduling datasets, not currently exposed.
Workspace creation accepts name, unique lowercase/hyphen slug and IANA timezone.
Passwords are 12–128 characters for creation/reset; email identities are normalized
to lowercase. All tenant routes require verified email and current membership.

Errors currently use `{error:{code,message}}`; 422 includes safe field/message details
without submitted values. 401 authentication, 403 role/CSRF/verification, 404 missing
or out-of-scope tenant record, 409 duplicate/last-owner, 429 limiter with Retry-After,
503 auth limiter unavailable. Request IDs and domain-specific appointment errors are
future work. API responses are no-store. Raw tokens are never returned in JSON or logs.

## Implemented Phase 3 contracts

All paths below are relative to `/api/v1/workspaces/{workspace_id}`. Reads require
owner/manager membership; writes require owner membership, verified email and the
existing session-bound CSRF/Origin checks. Out-of-scope IDs return 404.

| Method / path | Behavior |
| --- | --- |
| GET `/settings` | Business name, default zone, contact profile, policies and version; defaults/version 0 before first save |
| PATCH `/settings` | Replace validated profile/policies using the current version; returns incremented version |
| GET `/locations` | Complete location configurations; offset >=0, limit 1–100, default20 |
| POST `/locations` | Create location with version0, independent zone, active flag and rules; returns 201 |
| PATCH `/locations/{location_id}` | Atomically replace configuration with current version; deactivate through active=false |
| GET `/locations/{location_id}/preview?start=YYYY-MM-DD&days=7` | Saved operating hours only; 1–31 days, local dates with UTC interval endpoints and explicit issues |

Profile policies: minimum_notice_minutes (0–525600), booking_horizon_days (1–365),
cancellation_allowed, cancellation_notice_minutes (0–525600), default_duration_minutes
(5–1440), buffer_before_minutes/buffer_after_minutes (0–1440), slot_interval_minutes
(1–120). Minimum notice must be strictly shorter than the horizon in elapsed 24-hour
days. Cancellation cutoff is stored even when cancellation is disabled. Booking
enforcement belongs to Phase 5; these endpoints persist actual configuration now.

Location payload: name, address, timezone, active, version, weekly and exceptions.
Weekly rows are `{weekday:0..6,start:0..1439,end:1..1440}`; Monday is 0. Intervals are
half-open, non-overlapping and start < end; split overnight rules at midnight.
Exceptions are `{day,kind:"holiday"|"special",label,intervals:[{start,end}]}`. Holidays
have no intervals; special dates require intervals and replace recurrence. One
exception per date, at most366 dates and84 weekly rows per location. Exception windows
are limited to12 per date. Dates are bounded to years1900–2100. IANA zones are validated
server-side. Unknown input fields are rejected.

Preview returns an array of `{day,source,label,intervals:[{start,end}],issue}`.
Sources: weekly, holiday, special or inactive. Gaps in local time fail closed with an
issue; repeated times expand continuously across both folds. An inactive location has
no open intervals. This is not appointment availability. Dated nonexistent boundaries
return422 on save. Stale settings return409 `stale_settings`, preserving the stored
configuration. Successful writes emit sanitized audit events.

## Planned versioned contracts

Scheduling routes below are not implemented yet; Phase 2 routes above supersede
the earlier conceptual auth names. Use UUID identifiers, RFC3339 timestamps with
explicit offsets, IANA time zones for civil rules, and money as integer minor units
with currency. Date ranges are half-open and bounded. List responses use
`{items, next_cursor}` with default 50 and maximum 100; calendar date spans have a cap.

| Phase | Routes |
| --- | --- |
| 2 | `/auth/register`, `/auth/login`, `/auth/refresh`, `/auth/logout`, `/auth/verify-email`, `/auth/password-reset`; `/workspaces`, `/workspaces/{id}/memberships`, `/invitations` |
| 4 | Tenant-scoped `/employees`, `/skills`, `/resources`, `/services`; location settings use the Phase 3 contracts above |
| 5 | `GET /availability`; `GET/POST /appointments`; `GET/PATCH /appointments/{id}`; `POST /appointments/{id}/cancel`, `/reschedule` |
| 6 | Authenticated `/ws` workspace invalidations; calendar lists use bounded from/until filters |
| 7 | `/public/businesses/{slug}/services`, `/availability`, `/bookings`; signed expiring guest management flow |
| 8–10 | `/waitlist`, `/waitlist/offers/{id}/accept`, `/recommendations`, `/analytics` |

Workspace context is selected explicitly, then authorized against current membership
before any tenant lookup. Services receive that verified context. Customer and employee
permissions include ownership/assignment checks. Public serializers never expose
internal resource IDs, private staff contact data, or tenant configuration secrets.

Create booking requires `Idempotency-Key`; the digest binds principal, workspace and
validated payload. Updates require a version (`If-Match` or request version, finalized
in Phase 5). Availability is informational; booking success follows commit only.

Planned errors: `{error: {code, message, request_id, details}}`, with safe field-level
validation details. 401 unauthenticated, 403 forbidden, 404 missing or out-of-scope
object, 409 slot/idempotency conflict, 412 stale version, 422 invalid input, 429 rate
limited, 503 dependency/lock unavailable. No SQL errors, stack traces or PII in clients.
The foundation health contract is independent of this future domain error envelope.

## Phase 4 implemented catalog API

All paths below have prefix `/api/v1/workspaces/{workspace_id}/catalog` and require
a verified owner or manager. Other members receive 403; non-members receive 404.
Cookie mutations use the existing Origin/CSRF protection.

| Method | Path | Behavior |
| --- | --- | --- |
| GET | `/{kind}?offset=0&limit=20` | Name/ID ordered page, limit 1–100; includes inactive items |
| POST | `/{kind}` | Create at version 0, return 201 with ID and version 1 |
| PATCH | `/{kind}/{id}` | Replace complete configuration using current version; stale saves return 409 |
| GET | `/{kind}/{id}/preview?start=2026-11-23&days=7` | Staff/resource effective UTC intervals after business hours and exclusions, max 31 days |
| GET | `/services/{id}/matches?location_id=...&on_date=2026-11-23` | Qualified staff and candidates for each resource requirement; no booking guarantee |

Kinds are `staff`, `skills`, `resources`, `pools`, `services`. Bodies contain the same
`kind` discriminator as the path, plus name, active and version. Responses wrap them
as `{ "id": "uuid", "data": { ...typed configuration... } }`; the returned `data`
can be edited and sent as the next PATCH body. OpenAPI publishes each concrete schema.

Staff has location_id, title, capacity, qualifications (skill_id/valid_until), availability.
Resources have location_id, resource_type, capacity, attributes and availability.
Pools have location_id, resource_type and resource_ids; every member must match both.
Services have location_ids, required skill_ids, optional employee_ids and optional
compatible_resource_ids. Empty employee/resource selections mean all otherwise eligible
candidates. All selected skills are required, including active state and date validity.

Service requirements select exactly one resource_id, pool_id or resource_type, with
quantity (distinct assets) and units_per_resource. Specific assets/pools must be at
every selected service location; use type requirements for multi-location services.
Capacity reductions that contradict a specific service requirement return 409.
Location/type changes of referenced items also return 409. Cross-tenant references,
invalid rules, impossible specific capacity and mismatched pool members return 422.

Duration ranges include both endpoints and advance by duration_step_minutes. Price is
integer minor units (JPY has no decimal minor subdivision); supported currencies are
EUR, USD, GBP, CAD, AUD, CHF, JPY and UAH. Minimum notice may inherit the business policy
(null) or override it. Policy enforcement, allocation and payment are not performed here.

## Phase 5 availability milestone

`GET /api/v1/workspaces/{workspace_id}/availability` requires a verified owner/manager.
Query parameters: `service_id`, `location_id`, `start` (local date, years 1901–2099),
`days` (1–7, default 1), optional `duration_minutes` and `employee_id`, and `limit`
(1–500, default 100). Service duration defaults to its minimum. Unknown tenant-scoped
IDs return 404; disallowed roles 403; invalid duration/location or search budget
exhaustion 422 (`invalid_availability` or `search_too_complex`).

The result contains `computed_at`, location `timezone`, UTC `slots`, `truncated`,
`warnings`, `reservation_aware: true`, and a notice that results do not reserve slots. Each slot has
`starts_at`, `ends_at`, `occupied_from`, `occupied_until`, `employee_id`,
`employee_unit_id` and resource assignments (`resource_id`, `unit_ids`). One feasible
assignment is returned per start. Narrow the date range when truncated; there is no
cursor or promise of every alternative allocation. Internal unit IDs are not exposed
to public/customer roles. Responses remain private and uncached.

This endpoint checks simultaneous configuration feasibility and persisted allocations.
The result is a snapshot, not a hold; booking revalidates inside the transaction.

## Phase 5 booking API

Verified owners/managers can use `/api/v1/workspaces/{workspace_id}/bookings`:

- `GET`: list snapshots with `offset` and `limit` (default 50, maximum 100), sorted by
  appointment start and UUID, including cancelled bookings.
- `POST`: create using `service_id`, `location_id`, timezone-aware `starts_at`,
  `duration_minutes`, optional `employee_id`, and `customer_name` (1–100 characters).
- `POST /{id}/reschedule`: same body plus current `version`; replaces allocations
  atomically. The old slot remains intact if any validation or persistence step fails.
- `POST /{id}/cancel`: body `{ "version": 1 }`; releases all active allocations.

All writes require CSRF and a UUID `Idempotency-Key` header. Keys are scoped to actor
and workspace across all booking actions. Matching retries return the original receipt
(create returns 201); different commands using the same key return 409. Receipts contain
booking ID/version/status, service/location/customer name, service name/price/currency,
and the allocated slot. Replayed receipts represent the original operation, not current
status; use the listing to refresh current state.

Unavailable slots, stale versions, cancellation-window violations and idempotency
conflicts return 409. Malformed dates/durations return 422; nonexistent or off-grid
requested instants have no feasible slot (409). Missing tenant-scoped IDs return 404.
Lock waits are bounded to five seconds; lock/deadlock/serialization errors roll back
and return 503 `booking_busy`. Retry with the same key. No automatic retry is performed.
Cancellation policy and cutoff also apply to rescheduling and to managers/owners.
The API does not send notifications or expose public/customer booking operations yet.

Availability accepts optional `exclude_booking_id` for rescheduling previews. The ID
must reference a confirmed appointment in the current workspace or returns 404. Its
allocations are excluded only from this preview; reservations are never released by
a read. Booking writes ignore preview output and independently revalidate the move.
The management UI retains a command/key while retrying uncertain responses in the open
editor. It clears stale slot selection on definitive rejection and refreshes availability.

## Phase 6 calendar queries

`GET .../bookings` also accepts optional `after` and `before` timezone-aware instants.
Both must be supplied together, ordered, with a span no greater than 93 days; invalid
ranges return 422. Overlap is `appointment.end > after AND appointment.start < before`,
so appointments crossing a boundary are included and exact end adjacency is excluded.
These are service times, not buffer occupancy. Existing offset/limit pagination applies.

Optional `location_id`, `employee_id`, `resource_id` and `status` (confirmed/cancelled)
filters combine with the workspace restriction. Omitted status includes both states.
Employee/resource matching uses persisted booking snapshots, including cancelled
history. Unknown/nonmatching filter IDs return an empty list, without looking up or
disclosing entities from other workspaces. Owner/manager access remains required.

## Phase 6 calendar synchronization

`GET /workspaces/{workspace_id}/calendar/revision` returns `{"revision":"0"}`
(a decimal string to preserve bigint precision). It requires the same verified
owner/manager access as booking lists. Use the ordinary authenticated API path before
opening a stream so expired cookies can be refreshed.

`GET /workspaces/{workspace_id}/calendar/events` is a cookie-authenticated SSE stream.
Untrusted Origin/cross-site fetches are rejected. Initial authentication/access errors
return ordinary HTTP errors. Events are `ready` and `changed` with a revision string,
`heartbeat` with `{}`, `expired` for session expiry/revocation, `access-lost` for lost
workspace access, and `reconnect` for planned connection rotation. There are no customer
details in event payloads. The stream checks authorization and revision every two seconds
and rotates after 25 checks; it releases database connections between checks.

Clients refetch the full active calendar on every `ready` and `changed`, including after
an offline period. Last-Event-ID is not a replay contract. Updates collapse to the latest
revision and the current listing is authoritative. Refresh failures must not be mistaken
for fresh data. Browser clients close streams when hidden/offline and reconnect on return;
heartbeats detect silently stalled transports. SSE buffering is disabled in the response.

## Phase 7 public and customer booking

Workspace owners opt in with `PATCH /workspaces/{id}/booking-page` using
`{enabled, version}`; owner/manager `GET` returns those settings. Updates are locked,
versioned and audited. New pages default to unpublished. The share URL is `/book/{slug}`.

Public endpoints under `/public/{slug}` are rate limited:

- `GET` returns active locations, service descriptions/durations/prices, staff display
  names and cancellation notice. It omits resources, skills, leave and internal schedules.
- `GET /availability` accepts the existing service/location/date/duration/staff search
  parameters, but returns only start/end times, timezone and truncation status. Anonymous
  callers cannot exclude another appointment from capacity checks.
- Authenticated verified customers use `GET /my-bookings?offset=0&limit=50` for their
  own history and `GET /my-availability` for an ownership-checked rescheduling preview.
- `POST /bookings`, `/bookings/{id}/reschedule` and `/bookings/{id}/cancel` use existing
  booking input/version/idempotency rules. Customer receipts omit staff/unit allocations.

Customer ownership is an explicit user foreign key, never inferred from a name or email
submitted in a booking payload. Customers do not gain workspace membership. Internal
booking/calendar/catalog endpoints retain owner/manager authorization. Unpublishing
blocks new bookings but preserves owned history and permitted cancellation; suspension
blocks all portal access. The UI offers rescheduling while the public catalog is enabled.

`POST /auth/booking-access` accepts `{name,email,slug}` and returns a generic 202.
It queues a 15-minute, one-use email sign-in link in a URL fragment. New visitors get a
customer identity with an undisclosed random password; existing users retain their name
and password. `POST /auth/booking-login` consumes `{token}`, verifies email ownership,
invalidates outstanding booking links for that identity and issues the standard HttpOnly
session/refresh cookies. Both endpoints require Origin/CSRF and auth rate limiting.
Email access authenticates the same SlotWise identity as password sign-in; any existing
workspace permissions remain attached to that identity. No token goes in a URL query.
Confirmation requires an explicit button click, so fetching an email link does not consume
it. The frontend removes the fragment and supports same-page fragment navigation.

Booking confirmation is shown in the portal with a persistent reference. Booking emails,
reminders and waitlist delivery remain Phase 8 work; verification email delivery uses the
existing encrypted authentication outbox. Uncertain writes reuse their original command
and key while the editor remains open.

## Phase 8 additions

Verified customer endpoints under `/api/v1/public/{slug}`:

| Method/path | Behavior |
| --- | --- |
| `POST /waitlist` | Join with service/location, duration, customer name, start date, 1–7 days, local minute window and optional employee; UUID Idempotency-Key required |
| `GET /waitlist` | Up to 100 owned requests, active first then newest history, preferences and redacted offers |
| `POST /waitlist/{id}/withdraw` | Idempotently withdraw a waiting/offered request |
| `POST /waitlist/{id}/accept` | UUID Idempotency-Key; atomically revalidate, book and accept; returns customer booking receipt |

Mutations require the existing session, Origin and CSRF protections. Ownership is
checked on the server. Expired/unavailable offers and claimed capacity return 409;
other customers' entry IDs return 404. Acceptance keys include the offer identity
in their request digest. Repeated acceptance of an accepted entry returns its
owned booking without creating another appointment.

`GET /api/v1/workspaces/{id}/notifications/status` is owner/manager-only and returns
`due`, `scheduled`, `failed`, `delivered`, `active_waitlist`, `worker_recent`. It
exposes no recipients or encrypted payloads. See [operations](NOTIFICATIONS.md)
for timing, delivery guarantees and retry limits.
## Phase 9 recommendations

`POST /api/v1/workspaces/{id}/recommendations` accepts a bounded availability query,
hard daily time window, optional preferred time/staff/resources, weights and result
count. Owner/manager-only, session/CSRF protected. Returns ranked feasible alternatives,
an earliest-available baseline, costs, timing, solver status and truncation/warnings.
The endpoint does not mutate appointments. Normal booking revalidates any selection.
See [the exact contract and scoring definitions](OPTIMIZATION.md).

## Phase 10 analytics and outcomes

Owner/manager endpoints under `/api/v1/workspaces/{id}`:
`GET /analytics`, `GET /analytics/export.csv`, and
`POST /bookings/{appointment_id}/outcome`. Reports accept required inclusive
`start`/`end` dates and optional location/employee/service/resource UUID filters.
Outcome writes require version, completed/no_show status and UUID Idempotency-Key.
See [formulas, authorization, limits and retry behavior](ANALYTICS.md).

## Phase 11 operational behavior

HTTP responses handled by the application carry a generated X-Request-ID, correlated
with structured route-template/status/timing logs. Unhandled server errors may be
produced outside this middleware. Raw request values are not application log fields.
Public/auth rate-limit buckets use matched route templates, so changing a workspace
slug does not obtain a new budget. Production disables interactive API documentation.
See DEPLOYMENT.md for proxy scope and release prerequisites.
