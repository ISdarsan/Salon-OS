# Customer Portal Architecture

## 1. Layers

```
Browser (customer shell, publishable key only)
   │  Bearer token (Supabase)               ── same sign-in as staff
FastAPI  /portal/*                          ── ownership derived from the token, never from request ids
   │  SET LOCAL ROLE salonos_app + transaction-local identity
PostgreSQL  RLS + narrow SECURITY DEFINER functions
```
Three independent checks again: UI (convenience), API (permission + ownership), database (RLS, privileges, triggers).

## 2. Who is "me"?
- `customers.user_profile_id` is the only link between a login and a customer record. It is written **only** by `portal_decide_link` (a reviewed request) or when a brand-new record is created for the account. The column's `UPDATE` privilege is revoked for the application role.
- Every portal call resolves the caller's record from the token (`find_for_profile`). A request body or URL id that names someone else's appointment/request resolves to **404**, indistinguishable from a missing row.
- The state machine the UI shows (`GET /portal/me`): `linked` · `link_pending` · `unlinked`. `/portal/me` is the only call that opens a link request (it returns normally so the request is persisted); other calls that need a record answer 409 `link_pending` while a request is open.

## 3. Account linking sequence
1. Sign up/sign in (existing flow) → no membership → "no access" page with a salon-code form.
2. `POST /portal/enroll {organization_slug}` → `portal_enroll`: org exists, active, `self_registration_enabled` → membership(customer, org-wide). Otherwise 404 (same body for unknown and closed).
3. First portal page loads `GET /portal/me`:
   - a linked record exists → `linked`;
   - else `portal_open_link_request` looks for **unlinked, active** customer records whose e-mail equals the account's e-mail (case/space-insensitive). None → `unlinked` (a fresh record is created on first use). Some → a pending request with a candidate list **only reviewers can read** → `link_pending`.
4. A reviewer (`customer.link`) opens *Customer portal → Account links*, compares the person with the candidate(s) and links one (`portal_decide_link`) or answers "none of these". Both are audited; the customer is notified in-app.
5. Duplicate/ambiguous: several candidates → the reviewer picks; a candidate already linked elsewhere cannot be linked again; a reviewer cannot decide their own request; the same account cannot have two pending requests (partial unique index).

## 4. Customer-facing availability — design and privacy
**Engine:** `services/availability.evaluate` (pure) — identical rules to the receptionist's availability. `portal_availability.candidate_slots` only supplies facts and iterates start times.

**Verified-only rule.** `candidate_slots` returns slots only when all of these are known; otherwise it returns reason codes and no slots:
| Reason code | Meaning |
|---|---|
| `branch_timezone_missing` | local working hours cannot be interpreted |
| `duration_unknown` | the combined service duration (variant → service, plus buffers) is not fully known |
| `slot_length_not_set` | the owner has not set `organization_portal_settings.slot_minutes` |
| `no_schedules` | no eligible stylist has a schedule or override at this branch |

Candidate starts are every `slot_minutes` across the branch-local day; each is kept only if `evaluate` says `available` for ≥1 stylist (preferred stylist when chosen). Past times are dropped.

**What the server reads for a customer** (SECURITY DEFINER, all gated by `can_check_availability`, which now includes `appointment.request`): `portal_schedule_rows/breaks/overrides` (working-pattern rows), `approved_leave_spans` (dates only), `staff_busy_intervals` (start/end only). **The response contains start times and stylist ids** — never names of other customers, appointment details, notes, leave types or reasons. A customer calling those SQL functions directly would see time ranges and pattern rows only; that residual exposure is documented in the security notes.

**Re-validation:** `appointment_service.create_booking_request` calls `verify_requested_slot` just before inserting (inside the transaction, after the stylist-lock-free read): `True` → create; `None` (unverifiable) → create for manual review; `False` → 409 `slot_unavailable`. A pending request does **not** hold the slot (only confirmed work with an assigned stylist blocks), so two customers can ask for the same time; the salon decides at confirmation, where Phase 4's per-stylist lock and conflict check apply.

## 5. Data minimisation in responses
| Endpoint | Returns | Deliberately omitted |
|---|---|---|
| catalogue | active services/options, regular price or null, duration or null | member price, status, source, internal ids, drafts |
| branches | id, name, city, address, time zone | coordinates, codes, status |
| stylists | id, display name | designation, skills, phone, e-mail, schedule |
| appointments | own bookings: time, branch name, service names, stylist names, status flags | internal notes, history reasons, staff ids, other customers |
| profile | name, phone, contact e-mail, account e-mail | internal customer notes |
| consents / requests | published texts, own decisions, own requests | other customers' anything |

## 6. Frontend structure
`pages/portal/*` (shell, home, services, 5-step booking wizard, appointments/history, profile, privacy, admin page), `services/portalService.ts`, `types/portal.ts`, i18n namespace `cportal` + `portalAdmin`. The customer role renders outside the staff `AppShell`. The booking wizard keeps all choices in component state, sends **preferences only**, and treats `slot_unavailable` by returning to the time step.

## 7. Extension points (not built)
OTP login (provider interface + SMS cost decision); customer-visible waiting list; per-service stylist eligibility from skills once public display is approved; payment at booking (Phase 6); consent purposes referenced by features (e.g. marketing) once wording exists; bulk import of existing customers (P5-05) feeding the same link-review path.
