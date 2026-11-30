# Notifications and waitlist operations

Phase 8 uses PostgreSQL as the durable source of delivery work and Redis/Celery as
the dispatcher. `docker compose up --build --wait` starts one `beat` scheduler and
a two-process `worker`. Keep exactly one beat instance; workers may be scaled.
Beat enqueues a bounded dispatch every five seconds. Expired broker jobs are safe
to discard because each new run reads pending work from PostgreSQL.

## Customer behavior

- Customer-owned appointments queue confirmation, reschedule or cancellation email
  in the booking transaction. Internal bookings without a customer account have no
  recipient and do not send email. No historical bookings are backfilled.
- One reminder is scheduled 24 hours before each confirmed appointment version,
  only when that reminder time is still in the future. Bookings made less than
  24 hours ahead receive confirmation only. Rescheduling replaces the effective
  reminder; obsolete versions, cancelled reminders and already-started reminders
  are suppressed when claimed. Timestamps in email include their UTC offset.
- Verified customers can join from the booking page, choosing a service, location,
  duration, optional staff member, 1–7 consecutive dates and one daily local time
  window. The full appointment must fit the window. At most ten active requests
  are allowed per customer/workspace. Preferences are immutable; withdraw and
  rejoin to change them.
- Matching periodically recalculates feasible availability, including capacity
  released by cancellation/rescheduling and capacity already free on joining.
  Scan order is never-checked first, then oldest check, creation time and ID.
  This rotating FIFO policy avoids starving requests behind impossible matches;
  it does not promise exclusive priority or reserve capacity.
- Each entry receives at most one offer. Offers expire after 15 minutes, or at
  appointment start if earlier. Acceptance rechecks all booking constraints under
  the workspace lock, then records the booking and accepted entry atomically.
  Multiple customers can receive the same opening; only available capacity can
  be booked. A conflict leaves the offer available to retry until expiry.
- Expired/withdrawn entries are terminal. Rejoin to request a new offer. Disabled
  booking pages stop matching and acceptance; the owned listing/withdrawal API
  remains available. Suspended workspaces cannot be accessed.

## Delivery guarantees and recovery

Encrypted outbox payloads contain the recipient and plain-text email template.
Unique appointment/version/kind or waitlist-entry keys prevent duplicate enqueue.
Claiming uses `FOR UPDATE SKIP LOCKED`, a random lease token and a 120-second
lease, committed before SMTP. Acknowledgements must match the lease token.
Expired leases can be reclaimed; delivered notices are never claimed again.
Payloads are erased after delivery or suppression.

Delivery is **at least once**, not exactly once: a crash after the SMTP server
accepts mail but before the database acknowledgement can cause a duplicate email.
A stable Message-ID is reused, but recipient servers need not deduplicate it.
Booking creation and offer acceptance remain idempotent independently of email.
Changes after a claim can also race an in-flight email; the portal is authoritative.

Failures retry with `min(3600, 10 * 2**attempts)` seconds of delay, up to eight
claims including recovered attempts. Exhausted rows remain inspectable with only
the error class recorded. Fix SMTP connectivity/credentials first. For a reviewed
failed notice, an operator can reset `attempts`, `lease_token`, `lease_until` and
`due_at` to retry that same notice ID; do not create a duplicate notice or reset
delivered/suppressed rows. An abandoned eighth claim needs the same manual review.
SMTP cannot prove whether an interrupted attempt was accepted.

## Monitoring

Owners/managers see **Appointment communication** under **Booking page**. It
shows their workspace's due, scheduled, failed and delivered counts, active
waitlist requests, and whether a dispatch completed in the last 120 seconds.
This heartbeat proves recent execution, not successful delivery of every email.
Redis unavailability is reported as no recent dispatch. Future retries are in
the scheduled count; failures include only exhausted attempts.

```sh
docker compose logs --tail 100 worker beat
docker compose exec worker .venv/bin/celery -A slotwise.notifications.tasks:app inspect ping
docker compose exec backend .venv/bin/alembic check
```

The worker scans at most 25 requests and claims at most 50 notices per dispatch;
each entry is checked at most once per five seconds in ordinary single-worker
execution. Larger queues take more than one cycle. Use the status counts and
worker logs to investigate delays. Alert routing, automatic failed-mail replay,
retention/archiving and production SMTP deliverability setup are release work.
Authentication emails retain their existing separate outbox/worker.

Use identical database, Redis, mail-secret, public-URL and SMTP configuration for
the API and workers. Compose defaults target local Mailpit with synthetic data.
Production deployments need their own secrets and an authenticated SMTP service.

## Verification

Isolated PostgreSQL tests cover retry/backoff/exhaustion, active and abandoned
leases, stale acknowledgements, duplicate dispatch, obsolete reminders, released
capacity, expired/withdrawn offers, ownership, monitoring isolation and concurrent
offer acceptance. Full-stack browser checks exercise actual email delivery,
joining and accepting offers on desktop/mobile. UI tests verify safe retry after
an uncertain acceptance response and disabled expired offers.
