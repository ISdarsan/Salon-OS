# Stage 4: Public booking

Branch `stage-04-public-booking` (from `stage-03-roles-access`). Local only, not pushed. Hosted database untouched (D-017). Synthetic data only (D-022). No real SMS, WhatsApp or e-mail provider (D-020, D-038).

## What was built (master prompt 3.2)
* **Overlap guard in the database (D-037).** Migration 0024: `REJECTED` and `EXPIRED` states (final), `appointments.expires_at`, a trigger that refuses two active bookings for one stylist at overlapping times, sharing the service's per-stylist advisory lock. `btree_gist` is not available in the local test database, so this is the tested locking trigger the owner allowed (D-019). Existing overlaps are left alone and counted in a migration notice.
* **Anonymous path with no table access (D-039).** Migration 0025: role `salonos_public` (no table privileges, no USAGE on `salonos`), 17 allow-listed definer functions, tables `otp_challenges`, `public_rate_events`, `notification_outbox` (forced RLS, deny-all), `customers.phone_e164` / `identity_conflict`, and `expire_pending_bookings(now)` for the job.
* **API** (`/api/v1/public/{slug}/...` and `/api/v1/booking-links/{token}`; off unless `PUBLIC_BOOKING_ENABLED`): branches ready for booking, bookable services (duration known), stylists (id and display name), free slots for one day, code request, code check, booking request, and the signed manage link (view, cancel, ask to reschedule).
* **Rules (D-040 to D-046).** E.164 phone only; 6-digit code hashed with HMAC, 5 minutes, 5 attempts, resend cooldown, per-phone and per-address limits in the database; answers identical for known and unknown numbers; slots every 15 minutes, 1 hour notice, 30 days ahead; a request holds its slot for 12 hours or until 1 hour before the start; the customer is the phone number across branches, duplicates flagged not merged.
* **Confirming (D-043).** Needs a stylist, a start and an end; an expired request cannot be confirmed; rejecting now ends in `REJECTED`.
* **Outbox and fake provider.** Messages are queued, never sent by the database. `python -m app.cli process-outbox` hands them to the fake provider (memory only). `python -m app.cli expire-pending` expires lapsed requests, frees slots and queues messages. Startup refuses public booking in production with the fake provider.

## Tests changed because they encoded an old rule
| Test(s) | Old rule | New rule |
|---|---|---|
| `test_appointments_api` (`only_authorized_people_confirm_and_reject`) | rejecting a request makes it CANCELLED | it becomes REJECTED, reason kept |
| `test_appointments_api` (3 call sites), `test_portal_api` (3) | a request could be confirmed with no stylist | the confirm call names a stylist |
| `test_billing_api` (`_appointment` helper) | a booking with an unknown duration could be confirmed without an end | the confirm call gives the end time |
| `test_reports_appointments`, `agent_business_helpers.appointment_at` | fixtures put overlapping bookings on one stylist | the same data is arranged with the new `legacy_overlaps` helper (guard off for the arranging statements only), because reports and the scheduling agent must still cope with older data |
| `test_rls_isolation`, `sql/verify_rls.sql` | 97 tables | 100 (three new deny-all tables) |
| `test_authz_registry` | | 10 public routes classified by hand and listed as the only new exceptions; matrix regenerated, diff is exactly those 10 lines |
| `test_schema_constraints` | | models added for the new tables and customer columns so migration and models agree |

## New tests
* `tests/test_booking_integrity.py` (8): overlap refused, edges and other stylists allowed, inactive and unknown-end rows hold no range, moving into another booking refused, old overlaps stay editable, **8 threads racing for one stylist and slot give exactly one booking**, parallel stylists all succeed, new final states, migration 0024 round trip and its refusal to downgrade over REJECTED rows.
* `tests/test_public_booking.py` (26): off by default; catalogue shows only ids and names; slot rules (15 min, notice, 30 days); full flow (code, booking holds the slot, salon notified, outbox, manage link view/change/cancel, slot released); one customer per phone across bookings; existing duplicates flagged not merged; unverified, unknown, other-phone and reused verifications refused; 5 wrong codes lock; expiry and resend; codes hashed and never stored, returned or logged; known and unknown numbers answer alike; cooldown, per-phone and per-address limits; forged, expired and malformed links answer alike; **8 racing people for one stylist book exactly 1, and for "any available" with two stylists exactly 2**; the anonymous role cannot read or write any table, can execute only `public_*` functions, role flags pinned; public functions leak no staff contact data; expiry formula; expiry job frees the slot, notifies, and the old link shows EXPIRED; lapsed request cannot be confirmed; confirm needs a stylist; invalid transitions fail; production guard; fake provider logs nothing; migration 0025 round trip.

## Results
Full backend suite: **1821 passed, 8 skipped, 0 failed** (1057 s). `ruff check`, `ruff format --check`, `mypy app`, `scripts/check_secrets.py` clean. Independent review: no high-severity findings; medium and low findings fixed (see checkpoint-C2.md).

## Not verified / not built
* **No booking page in the frontend.** Stage 4 here is the API and database. A customer-facing screen is part of Stage 13.
* **No real provider.** Codes and messages never leave the system; delivery quality, cost and sender rules of SMS or WhatsApp are untested.
* **No scheduler.** `expire-pending` and `process-outbox` are commands; something has to run them every few minutes at deployment (Stage 10). Until then a lapsed request stays PENDING in the database, although it cannot be confirmed and its link and slot logic already treat it as expired only after the job runs: the slot is released by the job, not by the clock.
* **Concurrency was tested at the service and database layer with threads** (real connections, real triggers), not through HTTP with many clients, and not against Supabase's pooler.
* **`btree_gist` constraint** not tried (see D-037).
* **Migrations 0024 and 0025 were not run on the hosted project** (it stays at 0021, D-017). Supabase-specific points to check when that happens: `GRANT salonos_public TO <connecting role> WITH SET TRUE` (the migration does it) and `NOLOGIN` role creation permission.
* Signed-in portal requests still carry no stylist, so they hold no slot until confirmed (unchanged).
* The manage link travels in the URL path and may appear in access logs.

## Decisions needed from the owner
* Default country code for phone numbers (D-040): today a number must start with `+`.
* Which real notification provider and sender (paid service) before public booking can ever be enabled in production (D-038).
* Cooldown and limits (30 s, 5 per phone per hour, 20 per address per hour) are conservative defaults; adjust if needed.
