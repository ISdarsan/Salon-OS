# Phase 5 Design — Customer Portal & Self-Service (M02)

Status: **implemented and tested locally** (migration `0004_customer_portal`). Not committed, not pushed, not applied to any hosted database.
Scope: customer sign-up into a salon, safe linking of an account to a customer record, profile, service and stylist browsing, customer-facing availability, booking requests, appointment history and management, consent records, privacy requests (access / deletion), and a mobile-first portal.
Out of scope (later phases): billing, payments, inventory, payroll, complaints, AI agents, external messaging, location-based attendance.

Companions: [CUSTOMER_PORTAL_ARCHITECTURE](CUSTOMER_PORTAL_ARCHITECTURE.md) · [CUSTOMER_PRIVACY_WORKFLOW](../development/CUSTOMER_PRIVACY_WORKFLOW.md) · [PHASE5_TESTING](../development/PHASE5_TESTING.md) · earlier: [PHASE4_DESIGN](PHASE4_DESIGN.md), [SCHEDULING_ARCHITECTURE](SCHEDULING_ARCHITECTURE.md), [BOOKING_WORKFLOWS](../development/BOOKING_WORKFLOWS.md).

## 1. Business decisions: what was resolved, what was not

`OWNER_DECISIONS.md` contains **no answer** to any of these (U-06, U-07, U-08 are "UNRECORDED"; P5-01…P5-06 stay open). Nothing was guessed:

| ID | Question | What the implementation does | What stays blocked |
|---|---|---|---|
| P5-01 | Mobile OTP or e-mail login | Reuses the **existing Supabase e-mail/password sign-in**. No SMS/OTP provider is built or activated. | OTP login (needs a provider, cost and approval) |
| P5-02 | Branding / Naturals marks | Neutral design tokens and the organization's own name from the database. **No logo, trademark or third-party asset is used.** | Any branded identity |
| P5-03 | Consent wording, retention, deletion, minors | The system **stores owner-authored consent texts** and records decisions with version, time, source. It contains **no legal text, no retention period, no deletion rule**, and **never deletes automatically**. Deletion requests are *reviewed*; approving one records a decision only. Minors' data is not handled specially (unresolved). | Wording, retention periods, what a fulfilled deletion actually removes, minors |
| P5-04 | Sensitive notes (skin/hair/allergy/patch test) | **Not collected anywhere.** The customer record has only name, phone, e-mail and (staff-only) notes that customers never see. | Any health-related field |
| P5-05 | Importing existing customers | **Nothing imported.** Existing records (created at the front desk) can be linked to an account through staff review only. | Bulk import |
| P5-06 | Web / app / WhatsApp | **Web only**, responsive. No app, no WhatsApp. | Other channels |

Because P5-03 is unresolved, privacy *workflows* are built (requests, review, audit) but their *policy content* is empty by design. This is the one place a stricter reading of "identify a blocker and stop" could apply; the interpretation taken is that the technical foundation is safe to build and the policy-dependent parts (wording, retention, erasure) are left unfilled and documented.

Additional decision made for safe operation (revisable, recorded as T-41…T-48 in `OWNER_DECISIONS.md`): self-registration is **off until an owner enables it**; time-slot selection is **off until the owner sets a slot length**; stylist skills and designations are **not shown** to customers (no approval exists); member prices are **not shown** (membership rules unresolved, P6-04).

## 2. Authentication and customer identity

- **No second authentication system.** Sign-in is the existing Supabase flow; the API verifies every token as before.
- **Joining:** a signed-in person with no membership enters the salon's **code (its slug)** on the "no access" page → `POST /api/v1/portal/enroll`. Only if an owner switched `self_registration_enabled` on does a database function create **one membership with the `customer` role, organization-wide, nothing else**. Unknown salon and closed salon return the *same* 404 (no tenant probing).
- **Linking to an existing customer record** (a record the front desk created earlier):
  - A match on e-mail is **only a hint**, never proof (the token does not assert e-mail verification, and the record's e-mail was typed by staff).
  - When unlinked records carry the account's e-mail, the portal opens a **link request**. A person with `customer.link` (owner, manager, receptionist) sees the requester and the candidate records and either links one or says "none of these". Only the checked database function `portal_decide_link` can attach a login to a record; **the `user_profile_id` column is no longer updatable by any ordinary write**.
  - While a request is pending the account **cannot create bookings or a profile** (it would otherwise end up with two records). A rejected account is not asked again and gets a fresh record.
  - The customer **never sees** the candidates. Ambiguous matches (several records) require a human choice. A record already linked to another account is never offered. A reviewer cannot decide their own request.
  - If nothing matches, a fresh record is created for the account.
- **Identity separate from staff:** customers hold only the `customer` role; the portal exposes no staff permissions, and a customer API call to any internal endpoint is refused (tested).

## 3. Customer-facing catalogue
`GET /portal/catalogue` returns **active** services and options only, with: name, description, category, audience, duration (null when unknown), options with published **regular** price (null when unpublished, with a "from" flag). It never returns member prices, statuses, import sources, internal ids beyond the ones needed to book, or draft/archived rows. Branch overrides apply (`is_available=false` hides an option at that branch; an override price replaces the price). Unknown price or duration is shown as "confirmed by the salon", **never as 0**. Branches: id, name, city, address, time zone. Stylists: **id and display name only**.

## 4. Customer availability
One engine: the Phase 4 `availability.evaluate` (the receptionist's engine) is reused through `services/portal_availability.py`; there is no second algorithm. Details and privacy design in [CUSTOMER_PORTAL_ARCHITECTURE](CUSTOMER_PORTAL_ARCHITECTURE.md).
- A start time is offered **only** when the branch time zone, the owner's slot length, the combined service duration and at least one stylist's schedule are all known. Otherwise `manual_review_required=true` with reason codes, and the customer asks for a preferred time which the salon confirms.
- Schedules, breaks, overrides, approved leave and existing appointments are respected (time ranges only; no customer data is read).
- At submission the slot is **re-validated**; a taken or off-grid time returns 409 `slot_unavailable`; an unverifiable request is accepted as PENDING for manual review.

## 5. Booking
`POST /portal/bookings` reuses the Phase 4 booking-request logic (the Phase 4 `POST /booking-requests` now shares it): always **PENDING**, never assigned, never auto-confirmed, preferred stylist preserved in `requested_staff_id`, history and audit written, confirmers notified. Fields such as `staff_id`, `status`, `customer_id` are rejected (422). A receptionist or authorized manager confirms in the existing booking-requests screen (unchanged).

## 6. Appointment management
Upcoming/history lists, details, **withdraw** (pending only), **change requests** (reschedule or cancel) via the existing Phase 4 rules: a change request is a history entry plus a notification; nothing changes until staff act. **No cancellation fee, deposit, deadline or no-show penalty exists** (unresolved policies). The portal appointment view omits internal notes, history reasons, other people, and raw ids of staff.

## 7. Profile
Name and phone editable (validated). The sign-in e-mail is shown read-only and managed by the identity provider. Writes go through `portal_update_profile`, which can only touch the caller's own linked record; the audit event records which fields changed, never their values.

## 8. Consent and privacy
Owner-authored `consent_versions` (draft → published → retired; published text immutable; none seeded), append-only `customer_consents` (granted/withdrawn, version, source, time, recorder), `privacy_requests` (access, deletion) with an append-only `privacy_request_events` trail and a transition guard, a customer "my data" JSON download (`GET /portal/my-data`), and a staff review page. See [CUSTOMER_PRIVACY_WORKFLOW](../development/CUSTOMER_PRIVACY_WORKFLOW.md). **No data is sent to any external service or LLM.**

## 9. Database (migration 0004)
7 new tables, 7 new SECURITY DEFINER functions, 2 guard trigger functions, 4 permissions, one widened helper (`can_check_availability` now also accepts `appointment.request`; downgrade restores it) and one **privilege tightening** (`UPDATE (user_profile_id)` on `customers` revoked; downgrade re-grants). Additive otherwise; no existing table altered; migrations 0001–0003 untouched. Tests: upgrade → downgrade → re-upgrade on a scratch database.

| Table | Purpose |
|---|---|
| `organization_portal_settings` | owner switches: self-registration (default off), slot length (default none) |
| `customer_link_requests` / `customer_link_candidates` | reviewable account-link requests; candidates visible to reviewers only; written only by definer functions |
| `consent_versions` | owner-authored texts; status guarded; published text cannot be edited |
| `customer_consents` | append-only decisions |
| `privacy_requests` / `privacy_request_events` | requests with guarded transitions; one open request per kind per customer; append-only events |

## 10. API
`/api/v1/portal/enroll` and, under `/organizations/{id}`: `portal/me`, `portal/profile` (GET/PATCH), `portal/branches`, `portal/branches/{id}/stylists`, `portal/catalogue`, `portal/availability`, `portal/bookings`, `portal/appointments` (+ `/{id}`, `/withdraw`, `/change-requests`), `portal/consents` (GET/POST), `portal/privacy-requests` (GET/POST, `/cancel`), `portal/my-data`; staff: `portal-admin/settings`, `link-requests` (+ decision), `consent-versions` (+ publish, retire), `privacy-requests` (+ decision). Ownership is derived from the signed-in account on the server; ids in URLs or bodies are never trusted (a forged id returns 404).

## 11. Frontend
Customer shell (`CustomerLayout`, not the admin shell): Home, Book Appointment (5-step wizard), My Appointments, History, Profile, plus Services and Privacy & consent. Bottom tab bar on phones, top tabs from tablet width, 48px targets, skip link, translated strings (`cportal.*`), loading/empty/error/success states. Staff: "Customer portal" page (settings, link review, consent texts, privacy requests) shown per permission. The Phase 4 `/book` address redirects to the new flow; the Phase 4 customer page was replaced.

## 12. Known limitations
1. **Browser end-to-end tests do not exist** (no Playwright/Cypress in the project); only component/integration tests with a mocked API were run. Real-browser, real-device and screen-reader behaviour is untested.
2. **Hosted Supabase untouched**: sign-up e-mail confirmation behaviour, redirect URLs and the hosted migration remain unverified.
3. Account e-mail verification is **not asserted** by the token, hence staff review is mandatory for every link.
4. OTP/phone login, social login, MFA for customers, account deletion in the identity provider: not built.
5. Customer-facing availability depends on the owner's slot length, schedules and branch time zone; until configured every request is manual review. Service durations are still unconfirmed (P3-05).
6. Slot display shows start times only; it does not offer multiple stylists' alternatives beyond the preferred-stylist filter; no waiting list.
7. Skills and designations are intentionally not public. Multi-service bookings are supported but all services are sequenced as one block by the staff, not scheduled across different stylists.
8. Privacy request fulfilment (actually erasing or exporting beyond the self-service JSON) is a human, off-system step until P5-03 is decided. Approving a deletion request deletes nothing.
9. Notifications to customers are in-app only and not translated beyond their English `kind` labels.
10. Malayalam strings for Phase 5 are **not translated** (English fallback); no claim of completeness.
11. A customer who belongs to two salons gets one portal per organization context only through the existing organization switcher in the staff shell; the customer shell assumes one organization.
12. *(Resolved in review.)* An intermittent failure in `test_withdraw_and_change_requests_follow_the_phase4_rules` was a **test defect**, not a product problem: it searched the response text for the substring `fee`, and random UUID hex contains it in about 1% of ids (about 3% of runs). It now matches whole words only. A concurrency test (four simultaneous confirmations of one slot: exactly one succeeds) and repeat runs found no isolation or ordering problem.

## 13. Remaining for Phase 6 (billing and payments)
Invoices, payment methods, GST/tax, membership pricing (and whether members see member prices), refunds and discount authority, receipts for completed appointments, and the customer-facing parts of those. Open owner questions: P6-01…P6-09.
