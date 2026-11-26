# 07 - Issues register

Labels: **VERIFIED** (read in code at the cited file:line, and the behaviour traced) or **INFERRED**. Severity: Critical / High / Medium / Low. "Master" = `docs/SALONOS_MASTER_PROMPT.md` finding number (F1-F19) or rule. Paths under `backend/app/` unless stated.
Severity reflects the product described in the master prompt (a real salon; real money and staff pay), not a prototype.

## Summary
| Severity | Count |
|---|---|
| Critical | 1 (go-live blocker, not a code defect) |
| High | 9 |
| Medium | 17 |
| Low | 10 |

## Critical
| ID | Master | Where | What happens | Triggering example | Suggested fix | Label |
|---|---|---|---|---|---|---|
| SEC-01 | F2 | root `.env`, chat history, old Supabase project (outside repo) | A database password, a secret key and a Gemini key were exposed in conversations. The owner postponed rotation (DECISIONS D-017). | Anyone holding the old database password can read and change every table of the project it belongs to; the exposed secret key bypasses RLS. | Rotate per `docs/master/stage-00.md` section 7 **before** real data, any push, any deployment or other users. Production uses a new separate project. | VERIFIED (owner statements, scans clean) |

## High
| ID | Master | Where | What happens | Triggering example | Suggested fix | Label |
|---|---|---|---|---|---|---|
| PAY-01 | F10 | `services/payroll_calc.py:119` | A scheduled day with no attendance and no leave is classified `absence` and deducted. | An employee works but nobody records attendance for 3 days: pay is cut by 3 daily rates automatically. | Classify as `unresolved`; block leaving draft until HR resolves each (rule 3.6). | VERIFIED |
| PAY-02 | F11 | `api/v1/endpoints/payroll.py:158-187`, role bundles | `payroll.approve`, `finalize`, `pay` exist only on `owner`; HR cannot prepare-then-submit with Accountant check/finalize/pay. | Accountant cannot finalize or pay a run; only the owner can. | Re-map permissions to HR prepare / Accountant approve-finalize-pay with preparer != finalizer (Stage 3 and 7). | VERIFIED |
| ADV-01 | F12 | `services/advance_service.py:117-128`, `:89` | The advance limit is applied to each request alone, not to outstanding + pending; "today" is the UTC date. | Limit 50%: staff request 40% three times; each passes. At 00:30 IST the date used is the previous day. | Limit on total outstanding + pending; branch-local date. | VERIFIED |
| BKG-01 | F7, rule 3.2 | `services/portal_service.py:333`, `appointment_service.py:634-660` | Booking needs a signed-in customer; there is no public booking and no phone OTP. | A walk-in caller cannot book online without creating an account. | Public booking flow with OTP (Stage 4). | VERIFIED |
| BKG-02 | F8 | `services/appointment_service.py:745-746` | `confirm` runs the conflict check only if a stylist is known (`body.staff_id`, else the stored `staff_id`, else `requested_staff_id`, line 743); when all three are empty the booking is confirmed with no check. | Manager confirms a request with no stylist: status `CONFIRMED`, no stylist, no conflict check. | Require stylist, start and end before CONFIRMED (rule 3.2). | VERIFIED |
| BKG-03 | F8 | `services/availability.py:43-53` | An unknown end compares only start instants; a service without duration can overlap anything. | A 10:00 booking with unknown end and a 10:30 booking of an hour for the same stylist do not collide. | Reject booking services without a duration; treat unknown end as blocking until set. | VERIFIED |
| BKG-04 | F8 | `alembic/versions/..0003..py:18` | No database-level overlap guard; only an advisory lock around the check. A code path that skips the lock or the check (BKG-02) can double-book. | Two confirmations through any path other than `check_stylist` for one stylist both succeed. | Exclusion constraint (needs `btree_gist`) or a tested locking trigger; record the decision (rule 3.2). | VERIFIED |
| REV-01 | F14 | `services/review_service.py:56,237,538` | A rating <= 3 is flagged and notified but never opens a complaint; a person must click. | A 1-star review sits with no complaint and no due date. | Open one complaint automatically, idempotent, notify the manager (rule 3.8). | VERIFIED |
| SEP-01 | rule 2.1 | `services/expense_service.py:181`; role bundles; migration 0010 line 244 | The organization setting `allow_self_approval` (default `false`, editable) lets one person approve their own expense; a `branch_manager` holds `expense.create`, `expense.approve` and `expense.pay`. With the default the creator cannot approve their own expense (`:181`), but a setting change removes that guard and no second person is ever required to pay. | Owner switches `allow_self_approval` on: a manager enters, approves and pays an expense alone. | Remove the setting (separation of duties is a fixed rule); split enter / verify / pay across roles (rule 3.7, Stage 8). | VERIFIED |

## Medium
| ID | Master | Where | What happens | Triggering example | Suggested fix | Label |
|---|---|---|---|---|---|---|
| HRS-01 | F4 | `services/branch_service.py`, `models/business_hours.py` vs `availability.py`, `portal_availability.py` | Business hours are stored but not enforced; branch time zone is optional (availability becomes `unverified`). | Booking at 03:00 is accepted if the stylist schedule allows it. | Enforce hours, holidays and closures; require a time zone (rule 3.1). | VERIFIED |
| PRC-01 | F3 | `services/catalogue_service.py:308`, `billing_service.py:562-575`, `portal_service.py:186` | Branch price and availability overrides are read and written. | A branch sets its own price; invoices bill it. | Stop reading/writing; report existing rows (rule 3.1). | VERIFIED |
| ROL-01 | F5 | `core/permissions.py:133-147` | 13 role keys (8 business or legacy plus 5 add-ons); no "exactly one HR / Accountant / Manager per branch" rule. | Two active accountants possible. | Section 2 role model with database uniqueness (Stage 3). | VERIFIED |
| STF-01 | F6 | `services/staff_service.py:232-250`; `models/staff.py:72` | Only (staff, branch) is unique; several active branch assignments are allowed. | A stylist assigned to three branches. | One active branch; only Admin transfers (Stage 3). | VERIFIED |
| USG-01 | F9 | role bundles (`inventory.consume`) | Only `owner` and `branch_manager` may enter usage; Staff and Accountant cannot. | A stylist cannot confirm the product they used. | Staff (own appointments) and Accountant (switchable) permission (Stage 5). | VERIFIED |
| USG-02 | rule 3.3 | `services/consumption_service.py:507-523` | Default tolerance is 0% so any excess is flagged; no 20% default; no manager review queue. | Using 1 ml over standard flags. | Default 20%, review queue (Stage 5). | VERIFIED |
| RET-01 | R5 | `services/consumption_service.py:862-872` | Retail sales deduct stock only if the owner sets a rule or posts manually; default off. | Sell a shampoo: stock unchanged. | Deduct exactly once by default, idempotent (rule 3.3). | VERIFIED |
| LEV-01 | rule 3.5 | `services/leave_service.py:169-171` | One decision step; no manager-then-HR; no scheduling alert for clashing bookings. | Leave approved on a day with bookings; nobody is warned. | Two-level approval and alert (Stage 7). | VERIFIED |
| EXP-01 | F13 | bundles; `services/expense_service.py` | Accountant cannot verify or pay; no `VERIFIED` step. | Accountant sees expenses but cannot act. | `DRAFT->SUBMITTED->VERIFIED->PAID` (Stage 8). | VERIFIED |
| CMP-01 | F15 | `services/complaint_service.py:496-568` | `due_at` stored; overdue counted; no escalation to Admin. | A complaint stays overdue silently. | Escalation job with a controlled clock (Stage 8). | VERIFIED |
| REV-02 | F14, rule 3.8 | `services/review_service.py` | Reviews need a customer account; links are not single-use or expiring. | A customer with no account cannot review. | Signed single-use expiring link (Stage 8). | VERIFIED |
| NOT-01 | F16 | `services/notification_service.py:3,44` | Only in-app rows; no outbox, provider, consent, retries. | An OTP or reminder cannot be sent by SMS. | Outbox + worker + fake provider (Stage 4/9). | VERIFIED |
| CHN-01 | F16 | absence of any at-risk logic (grep `churn` in `services/` finds only the note at `services/reporting/customers.py:332`) | No churn detection. | A customer last seen 90 days ago is never flagged. | Deterministic rule 3.9 (Stage 9). | VERIFIED |
| AGT-01 | F17 | `services/agents/registry.py:15-16` | Docstring says "Nothing executes an approved proposal in Phase 12" but the draft-PO executor exists (`executor.py:119`). | A reader assumes agents cannot act. | Correct the docstring (Stage 10). | VERIFIED |
| AGT-02 | section 5 | `services/agents/executor.py:119` | Only one executor; no event triggers; scenarios S1-S6 not built. | Approving a reassignment does nothing. | Stage 10. | VERIFIED |
| VIS-01 | F18 | `datasets/phase11/*` (git-ignored) | Vision prototype is not integrated; accuracy low (6/13 images within +/-10%). | No shelf photo can reach the product. | Stage 11. | VERIFIED |
| OPS-01 | F19 | `core/ratelimit.py:97-109` | In-memory per-process counters; N instances allow N times the limit. | Two API instances double the login attempts allowed. | Shared limiter (Stage 12). | VERIFIED |

## Low
| ID | Where | What happens | Fix | Label |
|---|---|---|---|---|
| OPS-02 | `.github/workflows/ci.yml`, Dockerfiles | CI has never run on GitHub; Docker images never built. | Run after rotation and push approval (Stage 12). | VERIFIED |
| SEC-03 | `core/security.py:107` | Issuer is verified only when configured. | Require it in production (`ENVIRONMENT=production` check). | VERIFIED |
| SEC-02 | `tests/conftest.py` | Test DB user is a superuser, which hid the migration-0021 defect. | Keep the non-superuser fixture; add to CI. | VERIFIED |
| FE-01 | `frontend` build | One 1,293 kB chunk; 7 oxlint warnings (`only-export-components`). | Code-split; move constants (Stage 13). | VERIFIED |
| LEG-01 | `services/legacy_access_service.py`, `manager_report_rollout.py`, `LEGACY_PORTAL_REDIRECTS` | Legacy role handling and redirects stay for retired roles (dead after Stage 3). | Remove after the role migration. | INFERRED |
| DOC-01 | `docs/development/INTEGRATION_ACCEPTANCE.md` | Written for an earlier head. | Update in Stage 12. | INFERRED |
| DOC-02 | repo | CRLF/LF warnings on ~25 files. | Decide `.gitattributes`. | VERIFIED |
| REQ-01 | `frontend/package.json` | Vite/React, not Next.js. | Keep (master section 1 rule 2); record. | VERIFIED |
| REQ-02 | `services/portal_service.py` | Customer accounts exist, contradicting "no client accounts"; retire after public booking works. | Stage 4 then 3. | VERIFIED |
| SEC-04 | `backend/app/core/config.py` | `CORS_ORIGINS` default is localhost; must be set per environment. | Fail closed in production. | INFERRED |

## Verification of the master prompt findings F1-F19
See `docs/master/GAP_REPORT.md` section 1 (each finding: Confirmed / Corrected / Resolved, with evidence).

## What was not checked
Line-level rules of stock-take, transfers, expense receipts, leave balance, import services and PDF output; the exact prompts sent to models; live hosted behaviour of the API against the hosted database (not connected, DECISIONS D-017); browser end-to-end tests.
