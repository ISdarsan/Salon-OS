# Operations: workers, alerts, health, logs, backups (local parts)

Everything here was built and tested on a local computer. Nothing was run on a hosted service. See `docs/master/RELEASE_CHECKLIST.md` for what remains before go-live.

## The worker (scheduled work)
`python -m app.cli worker --loop --interval 60` runs one cycle every 60 seconds until it is stopped (SIGTERM or Ctrl+C finishes the current cycle first).
One cycle, in order: expire unconfirmed bookings, escalate overdue complaints, refresh churn, queue review links, process shelf photos, purge old photos,
detect business events, open cases, **start open cases as the branch Manager** (D-089), run queued cases, send queued messages.
* One worker at a time: a database advisory lock makes a second worker skip its cycle, so running two by mistake is harmless (test: `test_shared_limits_and_worker.py`).
* Every cycle is recorded in `salonos_private.worker_runs` (start, finish, counts, the names of failed steps; never message text or personal data). A failing step does not stop the others.
* Run it as a service: a Windows scheduled task or service, a systemd unit with `Restart=always`, or a second container from the backend image with the command above.
  The local demo stack (`scripts/dev.ps1 start`) already runs the same cycle every 30 seconds.

## Alerts
`python -m app.cli alerts` checks the worker's own records and exits 0 (all clear), 1 (warning) or 2 (critical), printing one line per finding:
`worker_never_ran`, `worker_stale` (no finished cycle for a while), `worker_step_failed`, `outbox_stuck`, `outbox_failed`, `case_stuck`.
Schedule it every 5 minutes and send a non-zero exit to whatever pages a person (a mail, a chat message). The sending side was not built (it depends on the owner's provider).

## Health
`GET /api/v1/health` is liveness (no database); `GET /api/v1/ready` also checks the database. The Docker image uses `/health` for its `HEALTHCHECK`.

## Logs
Structured (JSON in staging and production) with a request id on every line and in the `X-Request-ID` response header; the access log records the route template, never the raw path or query string, so ids and personal data stay out (`docs/engineering/LOGGING.md`).

## Security headers and limits
* Every API response carries `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, a closed-down `Permissions-Policy`, `Cross-Origin-Resource-Policy`, `Cross-Origin-Opener-Policy`, `Cache-Control: no-store` and a `default-src 'none'` content policy; HSTS in staging and production (`app/core/security_headers.py`, 5 tests).
* Rate limits are shared between API processes through PostgreSQL (`RATE_LIMIT_BACKEND=postgres`, `docs/engineering/RATE_LIMITING.md`). With one process the in-memory default is enough.
* **The frontend is static files.** Whoever hosts them must send the same headers plus a content policy that allows the app's own scripts and the API origin, for example
  `default-src 'self'; connect-src 'self' <api origin> <identity provider origin>; img-src 'self' data:; frame-ancestors 'none'; base-uri 'self'; form-action 'self'`.
  This was not built here (the host is not chosen) and is on the release checklist.

## Backups
`pg_dump` of the `salonos` and `salonos_private` schemas, restored with `pg_restore` into an empty database; `backend/scripts/backup_restore_drill.py` proves the round trip on a throw-away server (`docs/engineering/BACKUP_AND_RESTORE.md`).
Drill at the current migration head: 8 of 8 checks passed (111 tables, equal row counts, RLS forced on every restored table, 271 policies, the append-only trigger and 198 application-role grants intact).
The hosted database's own backups and point-in-time recovery are the owner's to confirm.
