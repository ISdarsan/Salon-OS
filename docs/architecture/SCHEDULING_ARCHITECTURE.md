# Scheduling Architecture

How availability, overlaps, time zones and unknown values are handled. All of it is deterministic backend logic
(`backend/app/services/availability.py`, `appointment_service.py`); no LLM is involved.

## 1. Principle: report what is unknown, never invent it

| Missing fact | Behaviour |
|---|---|
| Branch time zone | Local working hours cannot be interpreted → availability is `unverified` (`branch_timezone_missing`). Attendance gets the UTC date and is flagged `PENDING_REVIEW`. The UI shows times in the device zone and says so. |
| A person's schedule (none at this branch) | `unverified` (`no_schedule_configured`). **The booking is still allowed.** |
| Service duration | `ends_at` stays NULL, `needs_manual_scheduling = true`. A receptionist may state an end time; none is defaulted. Availability is judged on the **start** only (`duration_unknown` is shown as a note). |
| Opening hours, shifts, grace periods, cancellation windows | Not modelled; there is nothing to enforce. |

A person *with* a schedule but none for that weekday is verifiably off (`not_working_day`) — "no row" and "a schedule exists without that day" are different facts.

## 2. Availability evaluation

Inputs per person per branch (`StaffFacts`): weekly schedule rows (with breaks), date overrides, approved leave dates, and existing appointments (all branches). Output: `available` | `unavailable` | `unverified` plus reason codes.

Order of checks for a proposed `[start, end)`:
1. **Appointment conflict** — any non-cancelled, non-no-show appointment of that person (any branch) that overlaps. Unknown ends count as a single instant (an open-ended booking collides only at its own start).
2. **Approved leave** covering the local date.
3. Time-zone / schedule: no timezone → unverified; no schedule and no override → unverified; override `day_off` → `day_off_override`; override `custom_hours` replaces the weekly window; else the matching weekly row(s) by ISO weekday and effective dates → `not_working_day`, `outside_working_hours` (also when the end passes closing or crosses midnight), `on_break`.

Hard reasons: `appointment_conflict`, `on_approved_leave`, `day_off_override`, `not_working_day`, `outside_working_hours`, `on_break`. Only the last four schedule reasons are **overridable**, and only by someone holding `appointment.assign` (explicit `override_schedule`). Conflicts and approved leave can never be overridden.

## 3. Where the checks run

| Operation | Checks |
|---|---|
| Create / walk-in / confirm / reschedule / assign / edit-with-new-end | stylist assigned to branch (422), advisory lock, availability; 409 `appointment_conflict` or `stylist_unavailable` with `reasons` + `overridable` |
| Customer request | branch/service validity, stylist assigned to branch (as a preference), start in the future; **no** stylist availability check (customers cannot see diaries); staff check at confirmation |
| `GET /branches/{id}/availability` | evaluates every bookable person at the branch for a start (+ optional end or services) and reports per-person status, reasons, `requires_manual_scheduling`, advisory `skill_match` |

## 4. Concurrency
Each stylist-affecting write first takes `pg_advisory_xact_lock(hashtextextended('staff-booking:<id>', 0))`, so two simultaneous bookings for the same person serialize; the second sees the first's row. The lock is released at commit/rollback. Tested sequentially (an in-process concurrency test would need two connections racing; the lock + re-read pattern is the guarantee).

## 5. Time zones
- Stored values are absolute instants (`timestamptz`); schedules are local `time` in the **branch** zone (`branches.timezone`, IANA name, validated against the IANA database on write, `tzdata` is a dependency so Windows/slim images work).
- The API accepts only timezone-aware timestamps (naive values → 422).
- The UI converts at the edges (`frontend/src/lib/datetime.ts`): instants → branch-local text for display; branch-local input → instant on submit. Daylight-saving is handled through the zone database (unit-tested with a DST zone even though no DST zone is assumed).

## 6. Data the helper functions expose
`staff_busy_intervals` (time ranges only) and `approved_leave_spans` (dates only) are SECURITY DEFINER and gated by `can_check_availability` (any of create/update/confirm/assign/schedule.read in the organization). They never return customers, services, notes, leave types or reasons.

## 7. Extending
- **Resources (chairs, basins, rooms):** add `salon_resources` + `appointment_resources` and a second overlap check in `check_stylist`; the facts/evaluate split makes this a new fact source. Not built because the business has not said what exists (P4-04).
- **Per-service duration rules** (variants already override service duration): handled in `_line_duration`.
- **Slot search** ("first free time"): can reuse `evaluate` over a candidate grid once opening hours exist as data.
- **Customer-visible availability:** needs a privacy-reviewed projection (Phase 5), not the staff functions.
