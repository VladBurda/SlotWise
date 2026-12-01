# Deployment and recovery

This repository is a portfolio release candidate. Local deployment and backup
restoration have been exercised; no public production service or TLS certificate
has been provisioned. The local Compose file is deliberately development-only.

## Production topology

Use `docker-compose.production.yml` alone. It exposes only Nginx on host loopback
port 8080. Place your TLS reverse proxy in front of it. PostgreSQL, Redis and the
API have no published ports. The application container runs as an unprivileged user.
Run one beat scheduler; workers may be restarted independently. Redis is internal
to the trusted deployment network, not an untrusted shared broker.

Nginx resolves the API service through Docker DNS with a five-second cache, rather
than retaining its startup IP after container replacement. The image uses Nginx
1.28 with the [dynamic upstream resolver](https://nginx.org/en/docs/http/ngx_http_upstream_module.html#resolve).
`bash infra/check_recreate.sh` exercises local API replacement without restarting
the frontend. Brief errors during replacement are possible; this is not a zero-downtime guarantee.

Keep production configuration outside the checkout, readable only by the operator.
Required variables (Compose fails if absent):

| Variable | Meaning |
| --- | --- |
| `POSTGRES_PASSWORD` | Unique database credential |
| `SLOTWISE_DATABASE_URL` | `postgresql+asyncpg://slotwise:<URL-encoded-password>@postgres:5432/slotwise` |
| `SLOTWISE_PUBLIC_URL` | Canonical HTTPS origin, without trailing slash |
| `SLOTWISE_TRUSTED_ORIGINS` | JSON array containing only approved HTTPS origins |
| `SLOTWISE_MAIL_SECRET` | At least 32 cryptographically random characters; retain for queued mail recovery |
| `SLOTWISE_SMTP_HOST`, `SLOTWISE_SMTP_USERNAME`, `SLOTWISE_SMTP_PASSWORD` | Real SMTP provider settings |
| `SLOTWISE_MAIL_FROM` | Provider-approved sender |
| `SLOTWISE_SMTP_PORT` | Optional, defaults to 587 with STARTTLS |

Never reuse the local database/demo credentials. Changing POSTGRES_PASSWORD does
not rotate an already initialized database user; perform database credential rotation
explicitly and update all consumers together. Do not lose or abruptly replace the
mail encryption key while encrypted outbox rows remain.

From a Linux host with Docker Compose:

```sh
docker compose --env-file /etc/slotwise/production.env -f docker-compose.production.yml config --quiet
docker compose --env-file /etc/slotwise/production.env -f docker-compose.production.yml up -d --build --wait
docker compose --env-file /etc/slotwise/production.env -f docker-compose.production.yml exec -T backend .venv/bin/alembic check
```

The TLS proxy should forward the original Host, support SSE without buffering,
redirect HTTP to HTTPS, and set HSTS once HTTPS is verified. Set a 1 MiB request-body
limit and upstream timeouts longer than the 50-second SSE lifetime. The application
does not trust caller-supplied forwarding headers for authentication rate limits.
Requests through one proxy share its budget; configure additional edge abuse controls
and tune the application rate deliberately for your traffic. Keep access logs disabled
or redact query strings, cookies, authorization and customer data at every proxy.

## Release and rollback

1. Review the intended commit and run the test/build gates in the README.
2. Record the deployed Git revision and image digests. Preserve previous images.
3. Stop incoming writes and background workers during schema upgrades; take and
   verify a backup first. Do not run automatic downgrade on a populated database.
4. Start migration, API, worker, beat and frontend; verify readiness, login, booking,
   email delivery, calendar reconnect and analytics on a dedicated test workspace.
5. Verify HTTPS cookies (`Secure`, `HttpOnly`, `SameSite=Strict`, `__Host-` names),
   disabled `/api/docs` and `/api/openapi.json`, and private database/Redis ports.

Prefer a forward fix. Application rollback is safe only when the previous image
supports the current schema. Migration 0009 cannot downgrade while attendance
outcomes exist. Restoring a pre-upgrade backup loses subsequent writes, so requires
a deliberate operator decision and an agreed recovery window. No release tag,
GitHub release, or production deployment is created automatically by this phase.

## Backup and restore

Use PostgreSQL custom-format dumps, an encrypted off-host copy, restricted access,
and a tested retention policy. The database is the durable source of booking and
notification work; Redis alone is not a backup. Back up the mail encryption key
separately. Never commit dumps or real credentials.

For the local default stack, `bash infra/restore_check.sh` creates a dump, restores
into a uniquely named temporary database, checks five table counts and Alembic head,
then drops only that temporary database and removes its temporary dump. It does not
replace the source database. Pause test/demo writers during the count comparison.
The script assumes the local default database/user names and is not a production
restore command. Production restores should target a new database first, verify
constraints, counts, migration revision and application reads, then switch the URL.

## Monitoring and data handling

`/api/v1/health/live` checks the process; `/health/ready` checks PostgreSQL and Redis.
Readiness does not prove SMTP, Celery or backup health. Use the owner/manager
notification status endpoint for recent dispatch and failed/due counts. Alert on
5xx rates, latency, disk space, connection pressure, stale worker heartbeat, mail
failure and backup age; external alert routing is operator configuration.

Application HTTP logs are JSON with generated request ID, method, route template,
status, elapsed milliseconds and exception class. They omit raw paths, query
strings, request bodies, cookies and exception messages. SSE duration includes the
stream lifetime. Unhandled errors still reach the server error logger: keep those
logs private and configure retention/redaction before accepting customer traffic.

There is no automated account deletion/export or retention job. Define legal/business
retention, authorized deletion procedures and audit retention before collecting real
customer data. This application makes no compliance certification claim. SMTP is
at-least-once and can duplicate messages after a send-before-acknowledgement failure;
see [notification recovery](NOTIFICATIONS.md).
