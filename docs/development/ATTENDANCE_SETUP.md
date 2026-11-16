# Attendance Setup

## 1. What exists today
Staff punch in and out; managers see records and correct them with a reason. **Presence is not verified.** A punch proves only that someone with that login pressed the button; every API response and screen says `presence_verified = false` / "location is not checked".

## 2. One-time configuration (per organization)
1. **Branch time zone** — Staff schedules → *Branch time zone* (owner only), an IANA name such as `Region/City`. Without it, punches are flagged `PENDING_REVIEW` (the local date would be a guess) and times show in the viewer's device zone.
2. **Staff record linked to a login** — `staff_members.user_profile_id` must point at the person's profile (Team → staff record). Without it the person gets "No staff record is linked to your account".
3. **Branch assignment** — the person must be actively assigned to the branch they punch at (a database trigger enforces it).
4. **Role** — the `staff` role carries `attendance.punch`; managers/owners carry `attendance.read` and `attendance.correct`.

## 3. Rules
- One open session per person: a second punch-in returns `already_punched_in` (409); a punch-out with nothing open returns `not_punched_in` (409). The database also forbids two open sessions.
- Punch-out must be later than punch-in; it must be at the same branch.
- Self-service records are `PRESENT` (or `PENDING_REVIEW` without a branch zone). `LATE` and `HALF_DAY` exist as statuses but are **never set automatically**: the business has not defined thresholds, so only a manager sets them, with a reason.
- Records for days with no punch (`ABSENT`, `ON_LEAVE`, `PENDING_REVIEW`) are created by a manager with a reason.
- A person cannot change their own record other than adding the punch-out (database trigger); every other change is a **correction**: `PATCH /attendance/{id}` with a `reason` (≥3 characters), producing an `attendance_corrections` row (`before_state`/`after_state`) and an audit event. The record's `source` becomes `manual`.
- Approved leave is not copied into attendance automatically.

## 4. Future location-based punching (NOT implemented)
Prepared, deliberately inert:
- `branches.latitude`, `longitude`, `geofence_radius_m` (nullable, range-checked, never read by code).
- `attendance_records.location_status` (`not_collected`, `unverified`, `verified`, `outside_geofence`, `exception`), `location_latitude`, `location_longitude`, `location_accuracy_m`. RLS requires `location_status='not_collected'` and NULL coordinates for self punches, so a client **cannot** submit a location and have it treated as proof.
- The punch request model forbids extra fields (a submitted `latitude` is rejected with 422), and the web app never calls the browser geolocation API.

To add it later (separate approved enhancement), in order: (1) owner decides radius, accuracy limit, selfie/biometric policy, exception handling (P4-07); (2) set branch coordinates through an owner-only endpoint; (3) add a verification step between "validate" and "insert" in `attendance_service.punch_in/out` that computes distance server-side and writes `location_status` itself (clients never choose it); (4) widen the RLS check so only the server-computed statuses are accepted — e.g. by routing the write through a definer function; (5) alerts for `outside_geofence`/`exception` into `notifications`; (6) UI permission prompt with an explicit explanation and manual-exception path.

## 5. Known limitations
- No shift matching, lateness calculation, overtime or payroll feed (Phase 8).
- A forgotten punch-out stays open until a manager corrects it (`clear_punch_out` / manual times).
- Device time is not trusted: timestamps are taken from the server clock.
