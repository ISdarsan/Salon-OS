# Task: finish the remaining local work on SalonOS

You are working in `D:\SalonOS` (Windows, PowerShell) on the local branch `final-build`. SalonOS is a salon management system: FastAPI, SQLAlchemy and Alembic on PostgreSQL with forced row-level security, a React and TypeScript frontend, local AI agents through Ollama, and a LangGraph orchestrator.

## Read first
1. `docs/SALONOS_FINAL_PROMPT.md` (the brief; its safeguards apply to you)
2. `docs/master/PROGRESS.md`
3. `docs/master/RELEASE_CHECKLIST.md` (what is verified, unverified and missing)
4. `docs/master/TEST_GUIDE.md`
5. `docs/master/DECISIONS.md` (look up decisions as needed; never contradict one without asking me)

Phases 0 to 5 of the brief are built and committed. Do not rebuild them. Check the code and git history before starting any item.

## Rules that never relax
- Local only. Do not connect to any hosted database. Do not push, merge into `main` or deploy.
- Never open, print, log or commit `.env` files or any key value. Do not touch `datasets/label_studio/credentials.json`.
- Never commit `assets/`, `import/`, `videos/` or `datasets/`.
- Run `python scripts/check_secrets.py` before every commit.
- Synthetic data only. No paid service, real SMS or WhatsApp provider, or hosted model.
- Never weaken row-level security, permissions, approvals, audit or a test to make something pass. If a test and the code disagree, find out which is wrong from `DECISIONS.md` and explain it.
- Do not invent business, tax or legal values. Leave them configurable and unset, with a plain message on screen.
- Do not delete data or files you did not create. Ask before any destructive command.
- New dependencies must be free, open source and permissively licensed; record the licence and pinned version, and update the hash locks with `backend/scripts/update_locks.sh`.
- Run only one test run at a time.
- Report only results you actually ran. Otherwise write "not run" or "not built".

## Tasks, in order
Finish, test and commit each task before starting the next. Update `PROGRESS.md` and `RELEASE_CHECKLIST.md` after each. If one is blocked, record why and continue. Where a change replaces an earlier decision, add a new entry to `DECISIONS.md`; these requests from me are your approval for that. Reproduce each problem before fixing it, and add a test for each fix. The leads below come from quick searches, so verify them.

### 1. Fix what I found in manual testing
**1.1 Owner (Admin) menu.** The owner does not need personal employee features. For the owner, remove the "My work" items: My day, My leave, My advances, My payslips, My performance and any similar personal page, from the menu, dashboard and shortcuts, and handle their typed addresses cleanly. Keep them for people who are employees (Staff, Manager, HR, Accountant). Keep every management screen the owner has, including approvals of other people's leave, advances and payroll.

**1.2 Add and manage branches.** The owner has no option to add a branch. The backend already has a create-branch endpoint in `backend/app/api/v1/endpoints/organizations.py` (`branch.manage`), plus business hours and closures; a quick frontend search found no create-branch call. Build the owner's screens to add and edit a branch, set hours and closures, and use any other branch action the backend supports. Show what a new branch still needs (Manager, staff, services, settings). List any missing backend action before adding it. Only people with the permission may see or use these screens, and the server must enforce it.

**1.3 HR sign-in (cause found and fixed, check it).** HR landed on `/no-access`, the "not linked to a salon" page that asks for a salon code, because `hr` was missing from `ROLE_KEYS` and `PORTAL_PATHS` in `frontend/src/lib/permissions.ts`. It is added, Accountant is no longer labelled retired, and a unit test was added; the typecheck and 368 unit tests passed. No browser test has run since, and the change may not be committed yet. Check that HR and the Accountant get the right landing page, menu and role label everywhere, including the Users and access screens and any other wording that still calls Accountant retired. HR currently lands on the branches page: propose a better HR home, such as the today view in 1.4. Make the demo walkthrough sign in as every role through `dev-login.html` and check the landing page, not only typed addresses, because it missed this bug.

**1.4 Today view.** The owner (all branches, with a branch filter), the Manager (own branch only) and HR (all branches) need to see today: who is scheduled to work, who is present, who is on approved leave and who is absent, with names and counts. Use the existing attendance, leave and schedule data and statuses, and the branch's own date and timezone. Do not invent a rule for when someone counts as absent: show "not marked yet" separately, and ask me if the code has no definition. Enforce branch limits in the API and the database.

**1.5 Customer portal.** It needs fixing, and I have not listed the faults. Go through every customer screen and the public booking, manage-booking and review pages, on mobile and desktop widths, with a new customer and a returning one. List what is broken or confusing, fix clear defects, and list product choices for me to decide. A customer must only ever see their own data.

**1.6 No front desk staff.** Front desk is not needed. Remove the "Staff + front desk" demo account and stop offering any front desk role or add-on in screens and wording. The Manager handles reception. First list what only front desk access allows today (bookings, walk-ins, billing) and make sure the Manager can do all of it. Do not delete database records or migrations, and do not silently remove access from existing accounts. Update the demo seed, tests, walkthrough and test guide.

My other failures (leave empty if none):

```
```

### 2. Analyse the full features of every role
After task 1, write `docs/master/ROLE_FEATURE_AUDIT.md` for Owner, Manager, HR, Accountant, Staff, Customer and the public visitor. Take it from the real permissions, API routes and screens, and open the screens in the running app; do not copy older documents.
- For each role, a table: feature, screen, API route, permission, branch scope, and status (works, broken, partly built, no screen, not built), with how you checked it ("not checked" is allowed).
- Then, for each role: what a salon would expect that is missing, and what the role has that it does not need. These are suggestions: do not add or remove them without my approval.
- End with a prioritised list and the questions I must answer.

Write it in plain language so I can read it and give it to another assistant for the next round.

### 3. Make the endpoint-to-screen check trustworthy
`scripts/endpoint_coverage.py` (run: `python scripts/endpoint_coverage.py docs/master/stage-13-coverage.md`) matches too loosely. It reported 0 gaps while `POST /appointments/{id}/review-invite` had no screen.
- Match each backend route to a frontend call by HTTP method and full path.
- Also check the reverse: every frontend URL has a real backend route.
- List every real gap. Build the screens a person needs, with loading, empty, error and success states, form validation, confirmation before consequential actions, plain-language messages, a mobile-first and accessible layout, and the backend enforcing permissions.
- For routes that need no screen, give a short written reason for each.

### 4. Clear the type errors
Running `mypy` from `backend` showed 49 errors in older test files at one point; one was then fixed, so expect about 48. Fix them without disabling checks or weakening assertions. CI runs `mypy`, so it must pass.

### 5. Local hardening still open
- Provide the frontend security headers from `docs/engineering/OPERATIONS.md` in the frontend container's web server config, including a content security policy with configurable API and sign-in origins.
- Repeat `pip-audit` on the lock files and `npm audit`.
- Only if Docker is installed: build and smoke-test both images and fix what fails. If it is not installed, do not install it without asking; mark it "not run".
- The CI workflow has never run. Check it by reading it and running its commands locally. Do not push to trigger it.

### 6. One clean full verification, from an empty database
- Backend, from `backend`: `.venv\Scripts\python.exe -m pytest -q` (about 42 minutes). Then `ruff check .` and `ruff format --check .`. Last full run: 2037 passed, 4 failed, 24 skipped; the 4 were fixed, but the full suite has not been run since.
- Frontend, from `frontend`: `npm run lint`, `npx tsc -b`, `npx vitest run`, `npm run build`. Last: 367 unit tests passed.
- Real-stack browser suite: start a fresh `scripts/live_stack.py` (instructions at the top of the file), then run `npx playwright test -c playwright.live.config.ts --project=desktop --project=mobile`. Last full run: 122 passed, 1 failed; that test was fixed and passed alone. No clean single run exists yet. Restart the stack before every full run: the tests change its data. Stop old stack processes first, or the port stays busy.
- Demo walkthrough: `.\scripts\dev.ps1 reset`, wait for `READY`, then `npx playwright test -c playwright.dev.config.ts`. The review-link test expects the invoice `D1-000006` from freshly reset data; make it find the billed visit's invoice without a hard-coded number.

### 7. Hand over
Update `TEST_GUIDE.md`, `RELEASE_CHECKLIST.md`, `COURSE_SUBMISSION.md` and `PROGRESS.md` with measured results only.

## Do not attempt (the owner must do these)
Credential rotation (a hard blocker before real data, push or deployment); the accountant's answers (GST, discount and refund limits, credit notes, statutory payroll deductions, so do not build these yet); owner values (reorder limit, upload quotas, message template wording and approval, drafting model); a real message provider or alert channel; licence confirmation for photos and model weights; better shelf photos (the accuracy target is not met: 73.1% against 90%, and you must not claim otherwise or tune against the validation photos); hosting, deployment and the branch trial.

## Known Windows problems
- Bash heredocs break on apostrophes: write a file instead.
- Run Vitest and Playwright from PowerShell, with the uppercase path `D:\SalonOS\frontend`.
- The backend virtual environment has `httpx2`, which application scripts import under that name.

## Commits and final report
Commit locally after each task with a message that states what was tested and what was not. End with a short plain report: what works, what failed or was not run, test numbers, and what is left for the owner.
