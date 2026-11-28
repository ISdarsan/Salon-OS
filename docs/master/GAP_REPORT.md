# Gap report (Stage 1)

Date: 2026-11-26. Compares `docs/SALONOS_MASTER_PROMPT.md` with the code on branch `stage-01-verify-plan` (HEAD = Stage 0 work). Evidence: `docs/audit/01`-`07`. No application code was changed in Stage 1.
Labels: **Keep** (works, leave it), **Change** (exists, behaviour must change), **Build** (missing), **Remove** (retire). Evidence labels as in the audit: VERIFIED / INFERRED.

## 1. Verification of findings F1-F19
| # | Result | Evidence | Action | Stage |
|---|---|---|---|---|
| F1 | **Resolved** in Stage 0 | work committed on `stage-00-baseline` (8 commits), tree clean; **not pushed** | none | 0 |
| F2 | **Open, postponed by owner** | DECISIONS D-017; scans clean | rotation is a hard blocker before real data, push, deploy, other users | owner |
| F3 | **Confirmed** | `catalogue_service.py:308` writes overrides; `billing_service.py:562-575` and `portal_service.py:186` read them | Change: stop reading/writing, report rows | 2 |
| F4 | **Confirmed** | hours referenced only by `branch_service.py` and `endpoints/organizations.py`; availability treats missing zone as `unverified` | Change | 2 |
| F5 | **Confirmed** | `core/permissions.py:133-147` (13 role keys incl. add-ons); HR only `addon_hr` | Change | 3 |
| F6 | **Confirmed** | unique only on (staff, branch) `models/staff.py:72`; multi-assign in `staff_service.py:232-250` | Change | 3 |
| F7 | **Confirmed** | `portal_service.py:333`; only `/health`, `/ready` are public | Build | 4 |
| F8 | **Confirmed, three parts**: end unknown compares an instant (`availability.py:43-53`); `confirm` skips check without stylist (`appointment_service.py:745-746`); no DB overlap constraint (migration 0003 line 18, a documented choice) | also: PENDING holds no slot | Change | 4 |
| F9 | **Confirmed** | `inventory.consume` only on owner and branch_manager | Change | 5 |
| F10 | **Confirmed** | `payroll_calc.py:119` | Change | 7 |
| F11 | **Confirmed** (approve/finalize/pay owner-only). "Adjustments only after finalization" not re-read: INFERRED | `payroll.py:158-187` | Change | 7 |
| F12 | **Confirmed** (per request; UTC date) | `advance_service.py:89,117-128` | Change | 7 |
| F13 | **Confirmed** | no `expense.verify`; accountant has no approve/pay | Change | 8 |
| F14 | **Confirmed** | `review_service.py:56,237,538` | Change | 8 |
| F15 | **Confirmed** (stored, counted, no escalation) | `complaint_service.py:496-568` | Build | 8 |
| F16 | **Confirmed** | `notification_service.py` in-app only; no churn | Build | 9 |
| F17 | **Confirmed, narrower than stated**: one stale docstring (`registry.py:15-16`); the executor exists for one action | Change | 10 |
| F18 | **Confirmed**; location corrected: prototype is `datasets/phase11/` and `datasets/shelf_v1/` (git-ignored), not in `backend`. Recorded accuracy: 6/13 images within +/-10% | Build | 11 |
| F19 | **Confirmed**: in-memory limiter `ratelimit.py:97-109`; CI never run; Docker never built | Change/Build | 12 |

## 2. Rule-by-rule comparison (sections 2-3)
| Rule | State today | Verdict |
|---|---|---|
| 2 Roles and scope | owner / branch_manager / receptionist / accountant / staff / customer + add-ons; permission switches per role not present | **Change** (map roles, uniqueness, switches), **Remove** receptionist/front_desk/booking+billing add-ons and `customer` after migration |
| 2.1 Default permission table | partially matches (owner, manager); HR/Accountant differ (F11, F13) | **Change** |
| 2.1 Separation of duties | partial: advances (self-decision blocked), expenses (`allow_self_approval`), agent proposals (blocked for consequential) | **Change** (remove the setting, add payroll preparer != finalizer) |
| 3.1 Branch readiness, hours, time zone, one menu | hours stored, zone optional, overrides live | **Change** |
| 3.2 Public booking, OTP, phone identity, expiry, signed link | none; customer accounts; no REJECTED/EXPIRED; pending holds no slot | **Build** (+ Change states, constraint) |
| 3.2 Overlap guard | advisory lock + check at confirm | **Change** (DB-level) |
| 3.3 Usage, ledger, reversal, negative stock flagged, retail once | implemented (preview/confirm/reverse/pending, append-only ledger, per-line posting record) | **Keep**; **Change** permissions, default tolerance, review queue, retail default |
| 3.3 Purchasing, receiving, batches, expiry, transfers | present (routes, pages) | **Keep** (approval limits to verify) |
| 3.4 Billing, GST math, immutability, idempotency, split payments | implemented; DB guards on totals and refunds (migration 0005) | **Keep**; **Verify** concurrency in Stage 6 |
| 3.4 Cash closing | permission + audit event exist; fields not read | **Verify**/Change |
| 3.4 Credit notes | design only | **Do not build** (D-007) |
| 3.5 Schedules, leave, attendance | schedules, punch, correct exist; leave is single-step | **Change** leave; **Keep** attendance; geo not built (as planned) |
| 3.6 Payroll and advances | proration, recovery, carry-forward correct in Decimal | **Keep** math; **Change** unresolved days, workflow roles, advance limit/date |
| 3.7 Expenses | create/submit/approve/pay with limits | **Change** (VERIFIED step, accountant) |
| 3.8 Reviews and complaints | review flag; manual complaint | **Change** (auto complaint, signed link); **Build** escalation |
| 3.9 Outbox, churn | none | **Build** |
| 3.10 Reports | builders exist | **Keep**; **Verify** reconciliation tests in Stage 12 |
| 5 Agents | 5 agents, runtime, approvals, one executor | **Keep** runtime; **Build** events, scenarios S1-S5, more executors |
| 6 Vision | external prototype | **Build** |
| 8 Engineering standard | RLS, append-only audit, Decimal, UTC | **Keep** |

## 3. Migration plan (new append-only migrations; 0001-0021 frozen; numbers are proposals)
| Proposed | Stage | Purpose | Data impact |
|---|---|---|---|
| 0022 | 2 | holiday/closure tables; branch readiness fields; default time zone on new branches; stop-use of override tables (kept, not dropped) | additive; report of override rows |
| 0023 | 3 | one active HR / Accountant per organization and one active Manager per branch (partial unique indexes); one active branch per staff (partial unique); permission-switch tables; role-mapping dry-run output table | **no change to real accounts without Admin confirmation** |
| 0024 | 4 | appointment states `REJECTED`, `EXPIRED`; expiry fields; E.164 phone on customers; OTP table (hashed); manage-link tokens; outbox table; overlap guard (exclusion constraint with `btree_gist`, or locking trigger: decision to record); narrow public database role / security-definer functions | additive |
| 0025 | 5 | default tolerance, review queue, usage permissions seed | additive |
| 0026 | 6 | billing items found in the stage audit (cash closing fields if missing) | additive |
| 0027 | 7 | unresolved attendance resolution; payroll states/roles; advance limit basis | additive |
| 0028 | 8 | expense `VERIFIED`; review tokens; complaint escalation | additive |
| 0029 | 9 | consent, template, churn result with reason | additive |
| 0030+ | 10-11 | event outbox for agents, shelf zones, images, detections, model versions | additive |
Each must upgrade from the current head with data and have a downgrade or a documented reason (rule 6). Test from empty and from the previous head.

## 4. Order and dependencies
Stage 2 -> 3 -> 4 (public booking needs hours and overlap guard from 2 and the outbox foundation) -> 5 -> 6 -> 7 -> 8 -> 9 -> 10 -> 11 -> 12 -> 13. Checkpoints: C2 = stages 2-4, C3 = 5-9, C4 = 10-11, C5 = 12, C6 = 13. Capstone mode (7.1) is not active.

## 5. Risks
1. **Role migration on real data** (Stage 3): must be a dry run; applying it is a stop condition.
2. **Overlap guard** (Stage 4): `btree_gist` on Supabase is an extension decision; a trigger is the fallback. Either needs concurrency tests.
3. **OTP/SMS** (Stage 4, 9): a real provider needs the owner's choice, budget and (India) sender/template registration. A fake provider covers development.
4. **Business values** that block work until set: GST status per branch, discount and refund limits, statutory payroll deductions (not calculated), membership rules. Keep configurable.
5. **Vision** (Stage 11): needs more data on other days/branches and a licence decision; the 90% target may be missed and must be reported honestly.
6. **Hosted database off limits** until credential rotation; staging and restore drills (Stage 12) cannot run before then.
7. **Test duration**: full backend suite takes about 16 minutes on Windows (942 s). Use focused tests first.
8. **LangGraph**: not added (D-008); revisit if the mentor requires it.

## 6. Decisions the owner may want to make early
Whether `btree_gist` may be enabled on the production Supabase project; which SMS/WhatsApp provider and budget; whether to remove `allow_self_approval` outright (recommended); who the single HR and Accountant users will be.
