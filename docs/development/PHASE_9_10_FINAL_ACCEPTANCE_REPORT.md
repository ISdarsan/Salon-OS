# Phases 9 and 10 — combined final acceptance report

Date: 2026-11-21 · Branch `main` · Phase 8 `d58f4bb`, **Phase 9 `9af66e7` (committed locally)**, **Phase 10 uncommitted** (awaiting the owner's
manual acceptance and a separate approval). Nothing was pushed, deployed or run against a hosted system; no secret or `.env` file was read;
credential rotation remains postponed by the owner.

This document ties the two phases together. The detailed reports are `PHASE_9_FINAL_ACCEPTANCE_REPORT.md` and
`PHASE_10_FINAL_ACCEPTANCE_REPORT.md`; study material for the coordinator is `PHASE_10_COORDINATOR_BRIEFING.md`.

## 1. What the two phases deliver

| | Phase 9 — complaints and customer reviews | Phase 10 — reports, BI, staff performance, insights |
|---|---|---|
| Status | **Committed** locally (`9af66e7`), accepted by the owner | **Implemented, automated acceptance passed, uncommitted** |
| Migration | `0012_complaints_reviews` (9 tables, 16 permissions) | `0013_reports` (1 table, 6 permissions, 1 narrow `SECURITY DEFINER` function) |
| Tables after the phase | 87 | 88 |
| API routes added | 31 | 29 |
| Screens | portal feedback page; complaints, reviews, feedback settings | 9 report screens (overview, six families, my performance, insights) with accessible SVG charts |
| Key rules | private complaints with a database-enforced state machine; reviews with moderation, edit-once, withdraw; one public review link for everybody (T-10) | accuracy-first money model (billed, collected, refunded, outstanding); branch-local dates; own-data staff page; deterministic insights; CSV/PDF exports that equal the screen |

## 2. How Phase 10 uses Phase 9 data

* Customer experience reports aggregate `reviews` and `complaints`: **counts, ratings, resolution times and reopen rates only — never review or complaint
  text and never a customer name**.
* Review populations are labelled: management analytics use all non-withdrawn, non-rejected reviews; a staff member's own page uses only their own published
  reviews (Phase 9's staff visibility rule is kept). Staff rating averages need at least five reviews.
* Complaints involving a staff member are visible to management only (Phase 9's staff rule, D7, is unchanged; Phase 10 adds a count for management).
* The Phase 9 permissions (`review.read`, `complaint.read`) are reused as the gate of the experience reports; no Phase 9 permission was changed.

## 3. Verification progression (exact numbers, real runs)

| Suite | Before Phase 9 | After Phase 9 (accepted) | After Phase 10 |
|---|---|---|---|
| Backend pytest | 1,081 | 1,130 | **1,275** (+145) |
| Frontend Vitest | 234 | 255 | **283** (+28) |
| Mocked browser tests | 10 | 10 | 10 |
| Live browser suite (real stack) | 88 | 94 | **104** |
| Lint / format / types / build / secret scan | clean | clean | clean (exit 0, "All checks passed.") |

(`scripts\check-all.ps1`, unmodified, `REQUIRE_DB_TESTS=1`; the live suite is run separately against the real local stack. Details and the one
environment note — the pre-existing local-date versus UTC inconsistency that shows at night in India — are in section G of the Phase 10 report.)

## 4. Combined security statement

* Every table added in both phases has **forced row-level security**; the application role has no DELETE or TRUNCATE on the append-only records and no
  service-role access exists anywhere in request handling.
* Branch isolation is enforced twice: the service resolves the branches where the caller holds **every** permission the operation needs (a requested branch can
  only narrow it), and the database filters rows independently. Verified by API tests, restricted-role SQL tests and the live browser suite.
* Privacy: complaint internal notes never reach customers; reports never contain customer names, phones, review or complaint text, salary or payroll lines;
  staff see only their own counts, attendance, leave and published reviews, never their attributed revenue.
* The only `SECURITY DEFINER` additions of Phase 10 is `own_service_counts` (no staff-id parameter, own row only, four non-sensitive columns, fixed `search_path`);
  Phase 9's definer helpers return names only for records the caller is entitled to see.
* Audit: complaint and review actions (Phase 9); financial and staff report views, every export, and insight-threshold changes (Phase 10); metadata never
  holds free text, amounts or names.
* One security fix to existing code was made with the owner's approval: spreadsheet formula injection in the expense CSV export.

## 5. Decisions

**Closed:** Phase 9 D1–D12 (`OWNER_DECISIONS.md` T-75..T-86); Phase 10 D1–D27 and Q1–Q7 (T-87..T-92).

**Still unresolved (documented, none implemented by assumption):**

| Item | Where it matters | Current behaviour |
|---|---|---|
| P9-01 complaint SLA, escalation, compensation limits | complaints | `due_at` stored; no timers, escalation or breach alerts |
| P9-02 written complaint / refund / redo policy | complaints | no policy text in the system |
| P9-03 where public reviews go; when to ask customers | reviews | the review-link settings exist and are empty |
| P9-06 review moderation policy | reviews | mechanism only; reasons are mandatory |
| P9-04 customer-facing status wording; P9-05 evidence with consent | complaints | English labels; no uploads |
| P10-01 KPI targets | reports | the catalogue has no targets; none is shown |
| Stock cost reading (per entered unit?) | stock value, margin | read as the price per entered unit; stock without a costed receipt is uncosted and listed |
| P7 expiry-alert window, reorder quantities | inventory reports | not shown (no invented thresholds) |
| ~~Date basis in mapping effective dates~~ | inventory consumption | **fixed** in the finalization (branch-local date); see Phase 10 report K1 |
| P10-02 stock cost unit (per entered unit, per base unit or line total) | stock value, margin | read as per entered unit; pinned by tests; needs the owner's answer |

## 6. Known limitations (combined)

* No SLA timers, no evidence uploads, no compensation/refund/redo inside complaints (Phase 9); the operating margin is a **management estimate**, refund GST
  is an estimate, cancelled invoices disappear from historical periods, branches without a time zone are excluded, attendance rate needs a schedule, recent
  retention is incomplete (Phase 10).
* **Performance:** report cost is dominated by the per-row row-level-security policy. Measured on 30,000 invoices: most reports 0.4–4.5 s for a year as an
  Owner, receivables ≈ 5 s; a plain UTC range before the policy made one aggregation 20× faster. Rewriting the existing policies would be faster still but
  needs the owner's approval.
* Nothing has run on a hosted database; migrations 0012 and 0013 are untested there.

## 7. Git and release state

* `main` is two commits ahead of `origin/main`: Phase 8 `d58f4bb` and Phase 9 `9af66e7`; **no push has been made**.
* Phase 10 exists only as uncommitted working-tree changes. **No commit, amend, rebase, push, deployment or hosted migration was made.** The owner decides after
  manual testing; one dedicated commit per accepted phase remains the plan.
* Before any push: verify the repository is private (previously verified via an unauthenticated API 404), and rotate the exposed Supabase credentials first
  (deferred by the owner).
