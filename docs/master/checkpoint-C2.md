# Checkpoint C2 report (Stages 2-4)

Date 2026-11-27. Branches `stage-02-branches-menu` -> `stage-03-roles-access` -> `stage-04-public-booking`, local only, nothing pushed. Hosted database untouched (D-017). Credential-rotation reminder: rotation is still postponed and is a hard blocker before real data, any push, deployment, staging or other users (D-017).

## What works (details in stage-02.md, stage-03.md, stage-04.md)
* Stage 2: branch readiness, enforced opening hours and closures, one menu and one price (overrides retired, rows reported).
* Stage 3: Admin/HR/Accountant/Manager/Staff model with single holders and one-branch staff enforced by the database, permission switches, role-mapping dry run (no apply).
* Stage 4: REJECTED/EXPIRED states, overlap trigger (D-037), anonymous booking API with OTP, rate limits, signed manage link, outbox, expiry job, fake provider only.

## Real results
Full backend suite after the Stage 4 fixes: **1821 passed, 8 skipped, 0 failed** (17 min 37 s; the run before the review fixes had 1818 passed). `ruff`, `ruff format --check`, `mypy app`, `scripts/check_secrets.py` clean. Concurrency: 8 threads racing for one stylist/slot book exactly 1; for "any available" with two stylists exactly 2. Anonymous role: no table access, only allow-listed functions (tested against `pg_proc` privileges).

## Review agent (independent, read-only, diff vs master prompt)
No high-severity bugs. Fixed: duplicate phone numbers are now flagged by a database trigger whoever writes them; first booking for a phone takes a per-phone lock and counts archived records; a lapsed PENDING hold stops blocking its slot even before the job runs; public booking now always needs `PUBLIC_LINK_SECRET` except under `ENVIRONMENT=test`. Recorded, not fixed: anyone can spend another person's hourly code budget (inherent to phone OTP, bounded by limits).

## Not verified
No frontend booking page (Stage 13); no real SMS/WhatsApp provider; no scheduler for `expire-pending` / `process-outbox` (Stage 10/12); concurrency tested at service/database level, not through many HTTP clients or Supabase's pooler; migrations 0022-0025 never run on hosted Supabase; role migration never applied to real data.

## How to check
`cd backend; python -m pytest tests/test_booking_integrity.py tests/test_public_booking.py -q`; read `docs/master/stage-0{2,3,4}.md`; `python -m app.cli expire-pending` against a local database.

## Decisions needed
Default country code for phone numbers (D-040); real notification provider and budget (D-038); D-025 (receptionist may override hours; who holds it under the new roles); D-035 (self-approval removal finishes with the Stage 8 expense rework).
