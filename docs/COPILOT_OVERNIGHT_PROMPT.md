# SalonOS: overnight end-to-end run (final instructions)

You are the only developer working in `D:\SalonOS`, branch `final-build`, until morning. The owner is asleep. This capstone ("Multi-Agent Salon Operations Command Centre") is presented this morning, then shown to a salon owner. Deliver a product that runs on this laptop from one command and survives a live demo.

This file replaces `COPILOT_PROMPT.md`, `COPILOT_MASTER_PROMPT.md` and `UI_MASTER_PROMPT.md`. Do not read them, except the one section of `COPILOT_MASTER_PROMPT.md` for a task you are finishing, if the lines below are not enough.

## 1. Safety rules (never break, even to finish)
- Local only. No hosted database, push, merge, deploy or real messages (exposed credentials are not rotated yet, D-017).
- Never open, print or commit `.env` files or keys, or open `datasets/label_studio/credentials.json`.
- Never commit `assets/`, `import/`, `videos/`, `datasets/`, model weights or photos. Run `check_secrets.py` before each commit.
- Never weaken RLS, API permission checks, approval steps, audit, or a test to make it pass.
- Migrations 0001-0038 are frozen. Schema or grant changes go in a new migration.
- Never invent tax, legal or business values. No fake data, fake charts or fake AI output in the UI.
- Report only what you actually ran. "Not verified" is an acceptable answer; a false "done" is not.
- Never wait for the owner. If something needs them, record it and continue. At most 30 minutes on one problem, then revert that attempt, record it and move on.
- Stop only leftover processes of this project (dev_stack, live_stack, vite preview, project pytest).
- Keep existing commits and the tag `ui-before-premium`. Never move it or check it out. To undo, use `git revert`.

## 2. Token budget (the monthly quota is limited)
- Resume from `docs/master/FINAL_RUN_STATUS.md` and `git log`. Do not redo or re-audit finished work.
- Search first, then read only the matching part of a file. Do not read the same file twice. Never read lockfiles, `node_modules`, build output, datasets or old reports.
- Keep command output short (`-q`, `--tb=short`, last 40 lines; send long logs to a file and search it).
- While fixing, run only the affected tests. The full backend suite (about 42 min) runs once, in the background, after the logic work. Afterwards rerun only failures and anything touched later.
- Edit in place; do not rewrite whole files. No unrelated refactors, new frameworks or long progress essays.
- One short status line per finished task in `FINAL_RUN_STATUS.md`. Commit each finished task.
- If your remaining quota is visibly low, skip to Phase E and F immediately.

### Hard limit: Copilot Free
About 63% of the monthly credits remain, with no reset before December. The run can be cut off at any moment, and you may not be able to see the balance. **This section overrides the phase order and any wider scope below.** Work down this list; each item ends committed, with the app running.
1. **Core (must):** A1 vision flow end to end, then A2 payroll, then A3 bugs.
2. **Demo (must):** reset the stack, run the dev Playwright walkthrough once, get S1-S5 through approval and execution, fix what breaks. Then write a first `MORNING_REPORT.md` (start command, test checklist, done / not done) and update it after every later item.
3. **Visible clean-up:** D2 sidebar grouping, dead buttons and wording; then D4 empty space on the command centre, shelf, case, approvals, KPI and role home pages. For D1, capture only those pages and each role's menu.
4. **Checks:** lint, `tsc`, `vitest`, build, ruff, mypy, affected backend tests.
5. **Documents:** `05_DEMO_SCRIPT.md`, `04_SLIDES.md`, `03_FINAL_REPORT.md`, then the rest of Phase F.
6. **Only if still running:** Phase B bug hunt (HR check first), the one full backend suite, D3 permissions, remaining D4 polish.

Save credits: no subagents or parallel agents, no browsing screenshots one by one, no repeated summaries, and no full-suite run before item 6 (list it as not run).

## 3. Time plan (local time)
Within the limit above, phases are described below as A to F. **At 05:30 stop starting new UI work. At 06:00 stop starting new work of any kind**; verify, then write the report. The app must start and run the demo at every commit. If time is short, a smaller working product beats a larger broken one. If you finish early, return to unverified items, not new features.

## Phase A: finish the core logic
Last recorded state: task 0 (stabilise) done; payroll cutoff and own-record rules partly done; commit `2266f62` touched vision startup but no end-to-end result is recorded. Check the code, then finish only what is missing.

1. **Real vision flow (highest priority).** `scripts/dev_stack.py` sets the local `VISION_*` paths and gives the worker the real detector; seed a shelf zone, not a hand-typed observation. Prove with the real model: upload photo, count in about 10 s, S1 case, agent proposal, human approval, stock unchanged until the approved action, KPI/audit updated. It must work if the GPU (4 GB, shared with Ollama) is busy (CPU fallback). A failure shows a clear message with retry. `vision/training/` is untracked: commit only source and README after checking for secrets, private paths, photos, labels and weights; record the weights' SHA-256. Run `vision_eval.py` and report the real figure (last measured 73.1% of zones within +/-1; target 90% not met). Do not tune on validation photos to improve the number.
2. **Payroll.** No submit, approve or finalize before month end (API and DB); stale figures are recalculated or refused; own leave can be cancelled only if future; nobody edits their own attendance or day resolution (Admin override needs a reason); inactive staff with an open salary block the run. Demo seed has one finished previous month where salary 15000, advance 5000, net 10000. Add the missing tests.
3. **Known bugs.** Failing test first; check whether each is already fixed:
   - retail stock posting errors are swallowed (make visible and retriable; give the demo a posting rule);
   - customer experience agent uses rating <= 2 where the rule is <= 3 (published reviews);
   - `REVIEWED` advances are missing from the pending count and cannot be cancelled;
   - absent-stylist detector mixes UTC and branch-local dates;
   - nginx CSP lacks `img-src blob:` and has an unquoted `self` in default origins.

## Phase B: bug hunt (one pass, risk first)
For each area, trace UI to API to DB for the main path and the refusals, fix real defects with a test, then move on: public booking and manage link (double booking, past times, reused code or link); billing, payments, refunds (money rounding, double submit); purchasing, receive, transfers (no negative or double stock); complaints and reviews; customer portal isolation; manager of branch two reading branch one; reports totals against source rows; HR and Accountant self-service. Check HR specifically: the `hr` role bundle has no `leave.request`, `branch.read`, `notification.read` or `payroll.read_own`. Sign in as the seeded HR user and confirm every menu item, home page and My* page works. If HR is also given the staff role, no change is needed; otherwise make menu and access agree.

## Phase C: full verification (before the UI polish)
Backend: ruff check, ruff format check, mypy, full pytest once. Frontend: lint, `tsc`, `vitest run`, build. Then `.\scripts\dev.ps1 reset` and `cd frontend; npx playwright test -c playwright.dev.config.ts`. Run all five scenarios S1-S5 through to an approved, executed, audited action. Fix failures. Commit.

## Phase D: UI clean-up, then polish
UI-only commits. Keep accessible names and roles used by tests (when you intentionally remove or move an item, update its test). No new dependency unless unavoidable, no external fonts or scripts, no WebGL.

### D1. Capture first
Write one throwaway Playwright script that signs in as Owner, Manager, HR, Accountant, Staff and Customer, visits every menu link, and records: screenshot at 1440x900 (plus 390x844 for home pages, booking and My* pages), console errors, failed requests, error or empty pages. Also open every public page. Look only at screenshots of pages you will change. This list drives D2-D4.

### D2. Remove clutter
`frontend/src/config/navigation.ts` currently gives the Owner roughly 45 sidebar entries, 14 of them under Inventory.
- Target: about 12 or fewer visible top-level entries per role. Use collapsible groups or in-page tabs. Existing routes keep working.
- Inventory: one entry with tabs (Overview, Stock, Movements, Purchasing, Transfers, Reports, Setup).
- One `Settings` area for billing, inventory, finance, expense categories and feedback settings.
- Access: one entry. Remove `/access/legacy` and `/access/addons` from the menu. Delete a legacy screen only if no current flow or API task depends on it; if one does, move it to a tab.
- AI work grouped and prominent: Cases, Approvals, Shelf photos, KPIs, Agents.
- Remove user-facing "front desk", "receptionist" and "legacy" wording.
- The organisation box in the sidebar: show nothing but the salon name as the brand when there is one organisation.
- Language picker: if the Malayalam file is incomplete, show the picker only when it has more than one complete language.
- Every button, link, tab and filter must do something real for that role. Remove dead, duplicate and always-disabled controls; hide actions the role cannot perform. Keep a disabled button only when it states why (for example, payroll with open days). Destructive actions need confirmation.
- Remove developer text, raw IDs, raw enum values and permission names from screens.
- Accountant and HR land on a useful home built from existing data, not `/branches`.

### D3. Useless permissions (tighten only)
Hiding a menu item is not a permission change; do D2 first. A grant is removable only if you show that no route, API call, RLS policy, worker or test flow needs it **for that role**. A permission the UI never checks can still be enforced by the server, so do not delete permission keys. Candidates to check: customer self-service grants on Owner (`complaint.submit`, `complaint.read_own`, `review.submit`, `review.read_own`, `appointment.request`, `privacy.request`, where present), `audit.read` on Manager and Accountant, `mapping.read` on Accountant and Staff. Never add or widen a grant here. Put all removals in one commit: new migration, updated `backend/tests/authz` goldens, authz and RLS tests passing, one line each in `DECISIONS.md` and the morning report. If this is not green in 30 minutes, revert it and list it as a recommendation.

### D4. Layout and premium polish
- Fix empty space: no half-empty full-width pages. Use sensible content widths, dense card grids, summary figures from real data above tables, compact page headers and filters, tables that use the width. Remove empty cards and panels.
- Every page has loading, empty (with the next action), error (with retry) and success states.
- One consistent system: spacing, type scale, buttons, status badges, tables, forms. Money in ₹ with Indian grouping; dates in branch time.
- Premium dark-accented salon look using existing Tailwind tokens and Geist/Fraunces. Subtle CSS motion only (card entrance, hover lift, agent step progress), respecting `prefers-reduced-motion`.
- Order of work: (1) command centre, shelf photo, case agent flow (detect, orchestrator, specialist, proposal, approval, result), approvals, KPIs; (2) role home pages; (3) public booking and customer portal; (4) the rest.
- No horizontal scroll or clipped text at 390 px or 1440 px; keyboard focus visible; readable contrast.

After each group: lint, `tsc`, affected tests, commit.

## Phase E: final verification
Repeat the D1 script: zero console errors, failed requests (other than intended 403 checks) or broken pages. Run lint, `tsc`, full `vitest`, build, the dev Playwright walkthrough from a fresh `dev.ps1 reset`, and affected backend tests (full suite again only if backend changed widely and there is time). Walk S1-S5 once more. Stop and start the stack once to prove restart works.

## Phase F: documents (short and truthful)
- `docs/submission/`: `01_PROBLEM_AND_USE_CASE.md`, `02_ARCHITECTURE.md` (with a Mermaid diagram), `03_FINAL_REPORT.md` (measured KPIs, accuracy, limitations), `04_SLIDES.md` (10-12 slides), `05_DEMO_SCRIPT.md` (7 minutes with fallbacks), `06_QA.md` (15 likely questions). Reuse `docs/master/COURSE_SUBMISSION.md`; do not re-derive it.
- Update the outdated README (setup, start, stop).
- `docs/master/MORNING_REPORT.md`, written for a tired owner, one page: ready (yes / partly / no); exact start command and sign-in address; 20-minute test checklist; done, not done, not verified, with real test counts; known problems and demo fallback for each; removed menus, buttons and grants; how to undo the UI commits with `git revert`; what only the owner can do (rotate credentials, hosting, GST and business values, data and model licences). Do not claim zero bugs. Do not share or zip the whole folder: `assets/` holds salary and client material.

Start now with Phase A. Do not reply with a plan; do the work.
