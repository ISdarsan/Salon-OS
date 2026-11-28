# 00 - Audit summary (one page)

Date 2026-11-26, branch `stage-01-verify-plan`. Evidence in `01`-`07`; plan in `docs/master/GAP_REPORT.md`. Labels VERIFIED / INFERRED as in the other files. Nothing here claims production readiness.

## Completion per module
| Module | Status | Note |
|---|---|---|
| Multi-tenant database, RLS, audit | Done | 95 tables, all forced RLS, 243 policies, append-only trails; hosted project checked read-only on 2026-11-26 during the earlier hosted-setup task (Stage 1 itself did not connect to any database) |
| Auth and permissions | Done (model differs from target) | Supabase JWT, per-request role drop; 6 roles + 7 add-on bundles instead of Admin/Manager/HR/Accountant/Staff |
| Scheduling and booking | Partial | pending requests, confirm, advisory lock; no public booking/OTP, no DB overlap guard, hours not enforced |
| Inventory and usage | Done / Partial | ledger, units, usage confirm and reversal exist; permissions, tolerance default, review queue differ |
| Retail sales | Partial | deducts stock only if the owner sets a rule |
| Billing | Done | GST-inclusive math, idempotency, DB guards; credit notes not built (by decision) |
| Expenses | Partial | no verify step; `allow_self_approval` setting |
| Payroll and advances | Partial | math correct; unresolved days deducted; owner-only approve/pay; advance limit per request |
| Leave and attendance | Partial | single-step leave; punch/correct exist; geo not built (planned later) |
| Reviews and complaints | Partial | no auto complaint; no escalation; reviews need an account |
| Reports and performance | Done | builders and pages exist; reconciliation tests not verified |
| Notifications / churn | Missing / UI only | in-app only; no churn |
| Agents | Done as framework | 5 agents, real model call, approvals; one executor (draft PO); no event triggers |
| Computer vision | Missing in product | external research prototype, 6/13 images within +/-10% |
| Frontend | Done for existing modules | 76 page rows (68 routed pages plus 8 customer-portal routes), no mock data; React/Vite, not Next.js |
| CI / Docker | Not proven | never run |

## Top 10 problems
1. **SEC-01** exposed credentials not rotated (owner postponed; blocker before real data, push, deploy).
2. **PAY-01** a scheduled day with no record is deducted as absence.
3. **BKG-01** no public booking or phone verification; customers need accounts (conflicts with "no client accounts").
4. **BKG-02/03/04** confirm can skip the conflict check; unknown end times; no database overlap guard.
5. **PAY-02** only the owner can approve, finalize or pay payroll.
6. **ADV-01** advance limit ignores outstanding and pending advances; UTC date.
7. **REV-01** a rating of 3 or below does not open a complaint.
8. **SEP-01** expense approval can be switched to self-approval; manager can enter, approve and pay.
9. **HRS-01 / PRC-01** business hours not enforced; branch price overrides contradict "one menu, one price".
10. **VIS-01 / CHN-01 / NOT-01** shelf vision, churn and real notifications do not exist in the product.

## Could not be checked
Hosted API behaviour (hosted database off limits, D-017); GitHub Actions and Docker (never run); Playwright browser tests; line-level rules of stock-take, transfers, expense receipts, leave balance, imports; the exact model prompts; cash-closing fields; vision accuracy (recorded numbers only, not re-run).

## Questions for the owner
1. When will you rotate the credentials (needed before Stage 12 and any push)?
2. May production use `btree_gist` (database overlap guard), or do you prefer a locking trigger?
3. Which SMS/WhatsApp provider and budget for OTP and reminders?
4. Remove the `allow_self_approval` setting entirely (recommended)?
5. Who are the single HR and single Accountant users, and which branches have a Manager?
6. Does your mentor require LangGraph (D-008)?
7. Branch GST status and discount/refund limits, and the accountant's answers for credit notes and statutory payroll deductions.
