# Phase 11 source review

Reviewed locally on 2026-12-01, from Phase 10 commit `6043639` through the Phase 11
changes. This was a focused manual review by the implementation agent, without an
independent reviewer. The Codex Security managed scan launch returned `isError: true`
with `Python`; no scan ID or managed results were produced. This document must not
be represented as a completed managed scan, penetration test or exhaustive audit.

## Threat model and reviewed boundaries

Assets are account sessions, customer contact/booking data, workspace configuration,
allocation integrity and encrypted email payloads. Actors are anonymous visitors,
verified customers, workspace employees/managers/owners, and trusted deployment
operators. Database, Redis, SMTP configuration and container administration are
trusted operator capabilities, not tenant privileges.

| Surface inspected | Effective controls and evidence |
| --- | --- |
| Authentication | `auth/routes.py` and `auth/dependencies.py`: writes require trusted Origin and CSRF cookie/header equality; authenticated writes also bind the CSRF digest to the session. Production cookies use Secure, HttpOnly where appropriate, SameSite Strict and host-only names. |
| Session/reset lifecycle | `auth/service.py`: user-then-session locking, hashed token lookup, expiry and consumed checks, family revocation on refresh reuse, and all-session revocation on password reset. Concurrent tests exercise these transitions. |
| Tenant configuration | `tenants/service.py:TenantService.access`: live membership and role lookup, suspended-workspace rejection, workspace-scoped reads. Catalog references validate tenant ownership and composite foreign keys enforce it. |
| Customer bookings | `scheduling/portal.py:CustomerBookingService.get` binds the appointment to the authenticated customer; history filters workspace and customer. Published catalogs explicitly redact internal configuration. |
| Booking writes | `scheduling/bookings.py` revalidates inside the workspace lock; per-actor idempotency digests, versions and allocation exclusion constraints prevent duplicate/overlapping writes. |
| Waitlist | `notifications/waitlist.py:owned` scopes entries to workspace/customer; acceptance uses the booking transaction and live capacity revalidation. Offers are not reservations. |
| Calendar stream | `scheduling/realtime.py` checks Origin and live identity/membership on each poll, uses short sessions, limits stream lifetime, and sends revision signals rather than customer records. |
| Analytics/CSV | `scheduling/analytics_routes.py` requires owner/manager access and validates filter ownership; aggregation limits reject oversize scans. `analytics.py:safe_cell` protects formula prefixes; exports omit customer identities. |
| Logs and proxies | `core/logging.py` uses a fixed structured field allowlist and route templates; Nginx access logs are off, CSP/frame restrictions are present. Server exception logs remain restricted operator data. |
| Credentials/configuration | Reviewed local Compose, backend config, demo credentials and examples: these are deliberate loopback development fixtures, not production credentials. Production Compose requires explicit operator settings and publishes only loopback ingress. |

Searches of application source found no `eval`, shell execution, pickle deserialization,
raw HTML injection or arbitrary URL-fetch feature. SQLAlchemy queries bind external
values. This is bounded source evidence, not proof that all dependencies are safe.

## Changes and counterevidence

The public rate limiter previously keyed Redis by raw URL path. Varying an unknown
workspace slug selected a new budget and allocated another Redis key. It now keys
by the matched route template; `test_public_slugs_share_bounded_route_bucket`
verifies two different slugs share a bucket. TTL remains 60 seconds. This closes a
route-cardinality/budget bypass without trusting spoofed forwarding headers.

Customer-object substitution is blocked by ownership checks in the shared service,
not only the UI. Cross-tenant catalog references are checked before persistence and
backed by composite keys. Refresh-token reuse is not silently accepted: it revokes
the session family. CSV quoting alone was not treated as formula protection; the
explicit apostrophe prefix remains covered by tests. Existing customer and identity
integration tests provide regression evidence for these reviewed controls.

## Coverage limits and deployment prerequisites

- No external target was probed, no discovered credential was used, and no real
  customer records were accessed. Testing used local synthetic fixtures.
- Dependency advisories, image supply-chain signatures, provider configuration,
  TLS termination and real SMTP delivery were not audited or certified.
- Rate limits are scoped to the visible proxy address; deployment needs an edge
  abuse policy. No multi-tenant load or deliberate denial-of-service test was run.
- Backups, logs, Redis and mail secrets must remain private to trusted operators.
  Unhandled server exception output needs restricted retention/redaction.
- Account deletion/export and automatic retention are not implemented. Define
  these before collecting real customer data; no GDPR or other compliance claim.
- Report bugs privately to the repository maintainer without including passwords,
  bearer links or customer data. A dedicated disclosure channel is not configured.

No additional concrete cross-tenant authorization defect was confirmed in the
reviewed paths. This statement is limited to the inspected source and tests above.
