# Phase 4 Design — Scheduling & Workforce Operations

Status: **implemented and tested locally** (migration `0003_scheduling_workforce`). Not pushed, not applied to any hosted database.
Scope: appointments, calendar, staff schedules, availability, walk-ins, attendance, leave and in-app notifications.
Out of scope (later phases): billing/POS/GST/payments, payroll, inventory consumption, retail CV, AI agents, churn, GPS/geofence enforcement, production deployment.

Companion documents: [SCHEDULING_ARCHITECTURE](SCHEDULING_ARCHITECTURE.md) · [BOOKING_WORKFLOWS](../development/BOOKING_WORKFLOWS.md) · [ATTENDANCE_SETUP](../development/ATTENDANCE_SETUP.md) · [PHASE4_TESTING](../development/PHASE4_TESTING.md).

## 1. Confirmed requirements and how they are honoured

| Requirement (from the owner, via the Phase 4 approval) | Where it lives |
|---|---|
| A **receptionist or authorized manager confirms** bookings | Permission `appointment.confirm`; a customer request is created `PENDING` and cannot be confirmed by its author (`BOOKING_WORKFLOWS`) |
| **Customers can choose their preferred stylist** | `appointments.requested_staff_id`; the preference is kept even if staff confirm with someone else |
| **Staff working schedules are configurable** | `staff_schedules`, `staff_schedule_breaks`, `staff_schedule_overrides`; nothing seeded |
| **Service durations are unconfirmed** | `services.duration_minutes` stays NULL; a booking with an unknown duration gets **no end time** and is flagged `needs_manual_scheduling` |
| **Location-based attendance is a future enhancement** | Columns and statuses exist; **no location is requested, accepted or stored**; every record says `presence_verified = false` |
| **Leave needs an approval workflow** | `leave_requests` with PENDING → APPROVED / REJECTED / CANCELLED; self-approval impossible in the database |

Never invented (all remain NULL / unset / configurable): service durations, shift times, opening hours, cancellation deadlines, late-arrival grace periods, overtime rules, leave entitlements, attendance thresholds, reminder lead time.

## 2. Database (migration 0003)

Additive only: 13 new tables, 12 new SECURITY DEFINER helper functions, 4 trigger functions (5 triggers), 18 new permissions, one new role (`receptionist`, data not code), and 4 nullable columns on `branches` (`timezone`, `latitude`, `longitude`, `geofence_radius_m`). Phases 2–3 objects are untouched. `downgrade()` removes exactly what `upgrade()` added (tested, including re-upgrade).

| Table | Purpose | Notes |
|---|---|---|
| `customers` | A person who books or walks in | Needs **no login**; `user_profile_id` set only for portal accounts. Minimal fields (name, phone, email, notes). Organization-level (see open question P4-12) |
| `appointments` | A booking | `branch_id`, `customer_id`, `staff_id` (assigned), `requested_staff_id` (preferred), `source` (`internal`/`customer`/`walk_in`), `status`, `starts_at`, `ends_at` (nullable), `needs_manual_scheduling`, walk-in `arrival_at`, `started_at`, `completed_at`, `confirmed_by/at`, `cancelled_reason`, `customer_note` |
| `appointment_services` | Services on a booking | Duration/buffer **snapshot** at booking time (NULL when unconfirmed); `is_active=false` instead of deletion |
| `appointment_status_history` | Append-only trail | created, confirmed, rejected, status_changed, rescheduled, edited, assigned, change_requested |
| `appointment_internal_notes` | Staff-only notes | **Separate table** so a customer-facing read can never include them; append-only |
| `staff_schedules` | Weekly pattern per person per branch | ISO weekday 1–7, local `time` in the branch zone, `effective_from/to`, status |
| `staff_schedule_breaks` | Break intervals inside a schedule row | |
| `staff_schedule_overrides` | One-off day off / different hours | One active override per person, branch, date |
| `attendance_records` | One punch session | Location columns present but always `not_collected` / NULL for now |
| `attendance_corrections` | Append-only correction log | reason (≥3 chars), `before_state`, `after_state` (JSONB) |
| `leave_types` | Owner-defined types | **Nothing seeded**, no entitlement columns |
| `leave_requests` | Requests and decisions | `attachment_reference` is text only (no storage built) |
| `notifications` | In-app messages | `channel` is constrained to `in_app` |

**`salon_resources` was deliberately not created.** The owner has not said which chairs, basins or rooms exist (P4-04), and inventing them is forbidden. Overlap prevention is per stylist. A later `appointment_resources` table can be added additively without touching these tables.

**No exclusion constraint** (it needs the `btree_gist` extension, which we avoid creating on a hosted project). Double-booking is prevented in the service under a per-stylist `pg_advisory_xact_lock`, and covered by tests; see the limitation in §7.

### Guarantees enforced by the database itself (hold even for the owner connection)
- `COMPLETED`, `CANCELLED`, `NO_SHOW` are final; no status can return to `PENDING` (trigger).
- A person can only be placed on an appointment, schedule, override or attendance record at a branch they are **actively assigned to** (trigger).
- At most **one open punch-in** per person (partial unique index); punch-out must be after punch-in; `PRESENT/LATE/HALF_DAY` need a punch-in (CHECK).
- A person punching their own attendance may **only add the punch-out time** (trigger); everything else is a correction.
- Leave: `decided_by <> requested_by` (CHECK) and the update policy refuses a decision by the requester; `REJECTED`/`CANCELLED` are final (trigger).
- Composite tenant foreign keys: no row can point at another organization's branch, customer, staff member or leave type.
- `ends_at > starts_at`; start/end of schedules ordered; weekday 1–7; location status vocabulary.
- No `DELETE`/`TRUNCATE` privilege on any table; history, notes and corrections have no `UPDATE` privilege either.

## 3. Permissions (adapted to the existing `<area>.<action>` convention)

| Permission | Owner | Branch manager | Receptionist | Staff | Customer | Accountant |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| `appointment.read` (all of a branch, incl. internal notes) | ✔ | ✔ | ✔ | | | |
| `appointment.create` | ✔ | ✔ | ✔ | | | |
| `appointment.update` (edit, reschedule, no-show) | ✔ | ✔ | ✔ | | | |
| `appointment.confirm` | ✔ | ✔ | ✔ | | | |
| `appointment.cancel` | ✔ | ✔ | ✔ | | | |
| `appointment.assign` (also: book outside schedule) | ✔ | ✔ | ✔ | | | |
| `appointment.progress` (start/complete; staff: **own only**) | ✔ | ✔ | ✔ | ✔ | | |
| `appointment.request` (new, **own** bookings) | | | | | ✔ | |
| `schedule.read` / `schedule.manage` | ✔ / ✔ | ✔ / ✔ | ✔ / – | own only (no permission needed) | | |
| `attendance.read` / `attendance.correct` | ✔ / ✔ | ✔ / ✔ | – | | | |
| `attendance.punch` | | | | ✔ | | |
| `leave.read` / `leave.approve` | ✔ / ✔ | ✔ / ✔ | | | | |
| `leave.request` | | | | ✔ | | |
| `leave.manage` (leave types) | ✔ | | | | | |
| `notification.read` | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |

Notes: scoping is by membership — a branch-scoped manager/receptionist only acts in their branch(es). Bundles are rows in `role_permissions`, so an owner can change them without code. The receptionist role grants `organization.read`, `branch.read`, `catalogue.read`, `staff.read` so the shell and pickers work. "Own" access (a staff member's own schedule/attendance/leave/appointments, a customer's own bookings) is expressed through ownership helpers, not through a broad permission.

## 4. API (all under `/api/v1/organizations/{organization_id}`)

Appointments: `GET/POST /appointments`, `GET/PATCH /appointments/{id}`, `POST …/confirm|reject|cancel|status|reschedule|assign|change-request`, `GET/POST …/notes`, `GET …/history`, `POST /walk-ins`, `POST /booking-requests`, `GET /branches/{id}/availability`, `GET /branches/{id}/stylists`, `GET/POST/PATCH /customers`.
Schedules: `GET /branches/{id}/schedules`, `PUT /staff/{id}/schedule`, `POST /staff/{id}/schedule-overrides`, `POST /schedule-overrides/{id}/cancel`, `PATCH /branches/{id}/settings` (timezone).
Attendance: `POST /attendance/punch-in|punch-out`, `GET /attendance`, `GET /attendance/open`, `POST /attendance`, `PATCH /attendance/{id}`, `GET /attendance/{id}/corrections`, `GET /me/staff`.
Leave: `GET/POST/PATCH /leave-types`, `GET/POST /leave-requests`, `POST …/decision`, `POST …/cancel`.
Notifications: `GET /notifications`, `POST /notifications/{id}/read`.

Every endpoint checks authorization in the API **and** relies on RLS. Business rules live in `app/services/*`; `availability.py` is pure and deterministic (no LLM). New error codes: `appointment_conflict`, `stylist_unavailable` (both 409, with `reasons` and `overridable`), `invalid_transition`, `already_punched_in`, `not_punched_in`, `leave_overlap`.

## 5. Frontend

| Area | Pages |
|---|---|
| Receptionist / manager | Calendar (day/week/month, stylist/status/search filters, details panel, create, reschedule, confirm, reject, cancel, no-show, assign, notes, history) · Booking requests · Walk-ins · Staff schedules (weekly pattern, breaks, overrides, branch time zone) · Attendance (corrections with reasons, record absence/leave) · Leave requests (approve/decline, leave types) |
| Staff (mobile-first) | My day (appointments + weekly schedule) · Punch in/out + history · My leave |
| Customer | Book an appointment (request stays pending; stylist preference; withdraw; ask for a change) |
| Everyone | Notifications (top-bar bell with unread count + page) |

All data comes from the backend; there are no demo appointments or statistics. Times are shown in the **branch time zone**; if a branch has none the screen uses the device zone and says so.

## 6. Security notes
- Customers can read only their own bookings (RLS `is_own_customer`), never internal notes or history (separate tables with `appointment.read` policies), never other customers.
- Staff see only appointments assigned to them; they cannot see colleagues' attendance, leave or schedules.
- Two narrow SECURITY DEFINER functions let booking staff check availability without broad read rights: `staff_busy_intervals` (time ranges only) and `approved_leave_spans` (dates only, no type or reason). They return nothing to customers, plain staff, or other tenants (tested).
- `bookable_staff` / `staff_public_names` expose only id + display name (+ designation) to organization members so customers can choose a stylist. No contact details.
- Audit events are written for every state change (creation, confirm/reject/cancel/status, reschedule, assign, edits, notes, schedule/override changes, punches, corrections, leave requests and decisions, customer creation, branch timezone).

## 7. Known limitations
1. **Hosted Supabase not touched.** Migration 0003 was verified on local PostgreSQL 16 and on the Supabase-shaped database (additive, Supabase schemas unchanged, downgrade clean). First hosted run waits for credential rotation.
2. Double-booking protection relies on the application advisory lock; a writer that bypasses the service (direct SQL) could still insert an overlap. A DB exclusion constraint is the alternative if `btree_gist` is acceptable.
3. `appointment.progress` for staff is "own appointments only" in the **service** and in RLS row selection, but PostgreSQL column grants are per table, so RLS alone cannot stop a staff login with direct database access from editing other columns of their own appointment. The API never exposes that.
4. Customers (and customer-facing availability) cannot see stylist availability; a request is checked only when staff confirm it.
5. Notifications are in-app only. "Upcoming appointment" reminders need a scheduler: `python -m app.cli notify-upcoming --org … --within-hours N` is provided and must be run by cron or a job runner (no lead time is assumed).
6. Leave attachments are references only; file storage is not built. Approved leave does not rewrite attendance records.
7. Customers are organization-level records. Whether a customer should be visible across branches is open (P4-12).
8. No browser end-to-end tests yet (unit/component tests only).
9. Malayalam strings for Phase 4 are not translated (English fallback).
10. Receptionist branch-scoped staff must have the stylist's skills recorded for `skill_match` to be informative; it is advisory, not enforced.

## 8. What remains for Phase 5 (customer portal)
Self-registration and login for customers (linking `customers.user_profile_id`), customer-facing availability (needs a deliberate, privacy-reviewed public availability design), consent capture, booking history and receipts' placeholders, richer rescheduling self-service, and any external reminders once a provider is chosen and approved.
