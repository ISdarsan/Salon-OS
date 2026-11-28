# SalonOS: final fix run (for GitHub Copilot, agent mode)

You are working in `D:\SalonOS` (Windows, PowerShell), local branch `final-build`. SalonOS is a salon management system and the capstone "Project 15: Multi-Agent Salon Operations Command Centre": FastAPI, SQLAlchemy and Alembic on PostgreSQL with forced row-level security, React and TypeScript, local models through Ollama, a LangGraph orchestrator and a torchvision shelf detector.

The owner presents it tomorrow morning. Most of it is built. **Your job is to fix, connect, verify and document it. Do not rebuild it, redesign it or add features that are not listed here.**

This file replaces `docs/COPILOT_PROMPT.md`.

## 0. Working rules

**Run unattended.** Do not stop to ask ordinary questions. Choose the simplest secure option, add it to `docs/master/DECISIONS.md` and continue. The tasks below are my approval to change the behaviour they describe.

**Stop and ask only** if a step would need a hosted database, push, merge, deploy, a secret, a paid service, deleting data or files you did not create, or weakening a safeguard.

**Never:**
- connect to any hosted database; push, merge or deploy;
- open, print, log or commit a `.env` file or any key; open `datasets/label_studio/credentials.json`;
- commit anything from `assets/`, `import/`, `videos/` or `datasets/` (task 1.5 copies specific source files out, which is allowed);
- weaken row-level security, permissions, approvals, audit or a test to make something pass;
- invent tax, legal or business values (GST, statutory deductions, limits, credit notes stay unset; synthetic demo values are allowed in the demo seed only);
- report anything you did not run. Write "not run" or "not built".

**Engineering:**
- Reproduce each bug with a failing test first, then fix it. The findings below come from reading the code, so verify them. If one is wrong, say why and skip it.
- Enforce rules in the API and, where the project already does so for that area, in the database too. Migrations 0001 to 0038 are frozen; put database changes in a new migration.
- Run only the affected test files while fixing. Run only one test run at a time. The full backend suite takes about 42 minutes and runs once, in task 5.
- If an old test expects the old behaviour, correct its setup. Do not delete assertions.
- Run `python scripts/check_secrets.py` before every commit. Commit locally after each numbered task. Say in the message what was tested and what was not.
- After each task, add one line to `docs/master/FINAL_RUN_STATUS.md`: task, done / partly / not done, tests run and result. If I type `continue`, read that file and resume.
- If one problem takes more than 20 minutes, record it as a known limitation, restore a working state and move on.
- Read only the files you need. Do not scan `node_modules`, `.venv`, `datasets/.venv*` or `.devdata`.

**UI is not your job.** Another assistant does the UI afterwards. Change frontend code only where a backend change would otherwise break it. Write every UI need into `docs/master/UI_HANDOFF.md`.

## Time plan

| Task | Target | If short of time |
|---|---|---|
| 0 Stabilise | 10 min | never skip |
| 1 Real vision flow | 35 min | never skip |
| 2 Payroll and self-service integrity | 30 min | never skip |
| 3 Other fixes | 20 min | finish what you can, list the rest |
| 4 Short audit | 15 min | skip first |
| 5 Verification, with 6 written while it runs | 45 min | never skip |
| 6 Submission documents | inside task 5 | never skip |

Note the start time in the status file. After 90 minutes of work on tasks 0 to 4, stop adding fixes and go to task 5.

## Task 0. Stabilise
1. Show `git status` and free space on C: and D:. At the last check C: had about 1.4 GB free. If under 3 GB, tell me which temporary or cache folders are large. Delete nothing. Continue unless a command fails for lack of space.
2. Check for processes left from earlier sessions (`pytest`, `scripts/dev_stack.py`, `scripts/live_stack.py`, `vite preview`). Stop the demo stack with `.\scripts\dev.ps1 stop`. List the others with their process IDs and ask me before ending any you did not start.
3. There are uncommitted changes from an earlier session. Read the diff, run the checks that cover it (`ruff check .`, `ruff format --check .`, `mypy` from `backend`, and the authz tests), and commit it if it passes. Do not discard it.

## Task 1. Real vision flow (highest priority)
The course requires: real input → CV detection → business event → agent tool use → human-approved action → dashboard update. At present this does not happen in the demo:
- `scripts/dev_stack.py` sets `SALONOS_ENV_FILE` to the null device and sets no `VISION_*` values;
- its `worker_loop` calls `run_guarded_cycle` **without a detector**, although `backend/app/cli.py` shows the correct use of `build_detector(settings)`;
- `scripts/dev_seed.py` inserts the S1 shelf observation by hand (31 units, `source='manual'`).

Do this:
1. In `dev_stack.py`, when these local files exist, set absolute paths: `VISION_PYTHON` = `datasets/.venv-cv/Scripts/python.exe`, `VISION_DETECTOR_DIR` = `datasets/phase11`, `VISION_CHECKPOINT` = `datasets/shelf_v1/detector_v1/runs/baseline2/final.pt`, and `VISION_STORAGE_DIR` under `.devdata`. Respect values already set in the environment.
2. Build the detector once, pass it to the worker cycle and close it on stop. Print clearly at start-up `Vision: ON (model version)` or `Vision: OFF (what is missing)`. A detector failure must not stop the rest of the worker.
3. A photo should be processed within about 10 seconds of upload. Shorten the demo worker's wait, or process photos on a short separate interval, without running two cycles at once.
4. Demo data: seed a shelf zone for one product at branch One. When vision is ON, **do not** insert the manual observation, so that S1 can only come from a real photo uploaded through the existing screen. Choose the zone and the synthetic ledger quantity so the example photo produces a real difference. Keep the manual observation only as a clearly labelled fallback when vision is OFF.
5. Make the model reproducible: read the `.py` files in `datasets/phase11`, check them for secrets, personal data and hard-coded private paths, and copy the safe source files into a tracked folder `vision/training/` with a README (how to prepare, train, evaluate and run; licences; known limits). Do not copy photos, labels, logs, caches or Label Studio files. Do not commit the weights (about 173 MB). Record their SHA-256, size and where a person must put them. Keep the demo working from either location.
6. Run the whole flow on the real local stack with the real detector: upload a local validation photo through the API, then count → observation → event → S1 case → agent trace → proposal → approval with a person's verified count → stock adjustment → KPI change. Record each ID, the time for each step and whether the model made a call. Stock must never change without approval.
7. Run `backend/scripts/vision_eval.py` as its docstring shows and record the figures.

**Honesty:** the last measured result was 73.1% of zones within ±1 against a 90% target, on 13 photos using grid cells, with 3 validation frames close to training frames. The model detects generic product units; the zone supplies the product name. Do not tune anything on the validation photos, pick photos to improve the score, or claim the target is met.

The detector and the Ollama model share a 4 GB GPU. If they fail together, make the detector or the model fall back to CPU, or run them one after the other, and record it.

## Task 2. Payroll and self-service integrity
1. **Payroll can leave draft before the month ends.** `payroll_service.submit`, `approve` and `finalize` never check this, and days after the cut-off are paid without being judged. In a calculation-only check, ₹15,000 with absence from the 11th gave ₹15,000 when calculated on 11 November and ₹5,000 after month end. A draft preview may be calculated at any time. Submit, approve and finalize must refuse until the branch's own local date is after the period end, with a plain message. Enforce it in the database too.
2. **Stale figures can be approved.** Only newly resolved days force recalculation. At submit, approve and finalize, recompute from current records without writing, and compare the set of employees, day counts, gross, deduction, advance recovery and net with the stored lines. On any difference refuse with "recalculate" and say who differs. Test changes to attendance, leave, salary, advances and joining date, and check that an unchanged run still passes.
3. **Own approved leave can be cancelled at any time** (`leave_service.cancel_own`), including past dates. A person may cancel their own pending or manager-approved request. They may cancel an approved one only if it starts after today at their branch.
4. **Own attendance and pay days can be edited.** `attendance_service.correct`, `attendance_service.create_manual` and `payroll_service.resolve_day` do not check whether the record is the caller's own. Refuse it. An Admin may override only with a written reason, audited.
5. **Inactive staff with an open salary stay in payroll.** Do not exclude them silently, because a leaver may be owed final pay. Add a blocking exception that asks for a salary end date.

After these, check that the demo data and `TEST_GUIDE.md` can still show a complete payroll: seed a finished previous month with attendance. A salary of 15,000 with a 5,000 advance must still net 10,000.

## Task 3. Other fixes
1. Retail sale stock posting and reversal catch every error and only write an audit entry (`billing_service._stock_after`, `_stock_reverse`). Billing must still succeed, but the invoice response or posting status must show pending or failed postings, and a person must be able to retry safely without a double deduction. Check that the demo seed sets a retail posting rule so a demo sale reduces stock. Do not set a default for real organisations.
2. A rating of 3 or below opens a complaint, but `agents/business/customer_experience.py` has a review lookup limited to `rating <= 2` and `PUBLISHED`. Use the shared low-rating constant. Check `DECISIONS.md` before changing the status filter; new public reviews are `PENDING`.
3. Advances: the summary's pending count leaves out `REVIEWED`; `advance_service.cancel` refuses a `REVIEWED` advance although the database rule allows it. Make both consistent, with permission tests.
4. The absent-stylist detector in `services/scenarios/detectors.py` compares UTC dates with branch-local attendance dates. Use each branch's time zone and test around midnight.
5. `frontend/nginx.conf.template`: `img-src` lacks `blob:`, which `ShelfPhotoPage.tsx` needs. The default origins are the unquoted word `self`, which a content policy reads as a host name. Fix both. Docker is not installed, so mark the image as not built.

## Task 4. Short audit (15 minutes, time-boxed)
These areas have not been reviewed for logic errors: reports, purchasing and goods receipts, stock transfers, complaint handling, customer portal data isolation, and cross-branch access. Check them for: wrong totals, double posting on retry, missing status checks, self-approval, and one branch or customer reading another's data. Fix only confirmed Critical or High problems, each with a test. List the rest in `docs/master/KNOWN_LIMITATIONS.md` with file and line.

## Task 5. Verification
Do not edit application code, tests or seed scripts while a test run is active. Write the task 6 documents during this time.
1. Static: from `backend`, `ruff check .`, `ruff format --check .`, `mypy`. From `frontend`, `npm run lint`, `npx tsc -b`, `npx vitest run`, `npm run build`. Use the upper-case path `D:\SalonOS\frontend`.
2. Full backend suite once: `.venv\Scripts\python.exe -m pytest -q`.
3. Fix real failures, then rerun the affected files. State plainly if the full suite was not repeated.
4. `.\scripts\dev.ps1 reset`, wait for `READY` with `Vision: ON`, then from `frontend`: `npx playwright test -c playwright.dev.config.ts`. It must sign in through `dev-login.html` for every role and check the landing page.
5. Rehearse all five scenarios and record for each: trigger, agents and tools called, whether the model made a call, proposal, who approved, result and time. Check that the orchestrator's routing is visible in each, and show at least one real conflict or escalation. Also check one rejected approval and one run with Ollama unavailable.
6. If time remains, run the real-stack browser suite as `scripts/live_stack.py` describes. Otherwise mark it "not run".

## Task 6. Submission documents
Create `docs/submission/`. Use only measured results and what the code does. Plain English. No real names, phone numbers, salaries or client prices. Put `[OWNER TO FILL]` for anything you cannot know, such as team and college details.
1. `01_PROBLEM_AND_USE_CASE.md`: industry problem, users and roles, five use cases, scope, success measures.
2. `02_ARCHITECTURE.md`: Mermaid diagrams for the system, the agent workflow and the vision-to-action flow; a table of each agent's tools, outputs and what it may never do.
3. `03_FINAL_REPORT.md`: problem, design, data (say what is synthetic), vision method and results, agent design, approvals and safety, testing, latency, business value, limitations, future work.
4. `04_SLIDES.md`: 10 to 12 slides with speaker notes.
5. `05_DEMO_SCRIPT.md`: a timed 5-minute script with exact clicks, accounts, the photo to upload, and a fallback if a model or the GPU fails.
6. `06_QA.md`: likely examiner questions with honest answers, including why accuracy is below target, what the agents add beyond rules, and why a person approves.
7. Update `README.md`: it still describes Phase 5. Lead with the one-command start, requirements, how to place the model weights, tests and limits.

Under business value, do not state time saved, revenue or percentages unless measured. Give a method for measuring them instead.

## Final output
Update `PROGRESS.md`, `TEST_GUIDE.md` and `RELEASE_CHECKLIST.md` (remove contradictions between them). Then write:

`docs/master/UI_HANDOFF.md`, at most two pages: how to start the app; for each role, screens that are broken, missing or confusing, with route, file, API call and what "done" means; new API fields and error codes from this run; demo screens first, polish last.

Reply with a short report:
1. each task: done, partly or not done;
2. bugs confirmed, fixed, and findings that proved wrong;
3. real test numbers, and what was not run;
4. whether the real photo-to-dashboard flow worked, with timings;
5. exact commands and steps for me to test;
6. what I must still do: record the video, fill the placeholders, rotate credentials before any push or real data.

**Sharing warning for the report:** the project folder must not be zipped whole. `assets/` holds a salary sheet and other client material; `.env` files, `.devdata/` and dataset credentials must never be shared.
