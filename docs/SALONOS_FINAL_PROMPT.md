# SalonOS: final build prompt

## 0. Goal
Finish the remaining local build today, so the owner can test every role and run the final test tonight. Target: a production-ready product, not a demo.

## 1. Authority
* First read `docs/SALONOS_MASTER_PROMPT.md`, `docs/master/PROGRESS.md`, `docs/master/DECISIONS.md` and the latest stage and fix reports.
* All working rules, role permissions and business rules in the master prompt stay in force. For the remaining work, this file replaces its stage order and stop points.
* Part of this work may already be done by an earlier run. Check the code and git history first, and do not redo finished work. If something is half done, finish it.
* The owner approves: LangGraph (Phase 2, supersedes D-008; the mentor left the choice to the owner), new free open-source dependencies with permissive licences (record each with its licence and pinned version), new local branches, and local commits.
* Work unattended. Do not stop between phases.

## 2. Safeguards (never relax)
* No hosted database connection. No push, merge into the main branch, or deploy.
* Never open, print, log or commit `.env` files or key values. Run the secret scan before every commit.
* Synthetic data only. Never commit `assets/`, `import/`, `videos/` or `datasets/`.
* No paid service, real SMS or WhatsApp provider, or hosted model.
* Do not delete data or files you did not create.
* Do not invent business, tax or legal values. Leave them configurable and unset, with a plain message on screen.
* Never weaken RLS, permissions, approvals, audit or a test to make something pass.
* Never claim a result that was not run. Write "not run" or "not built".
* If one item is blocked, record why and continue with the others.

## 3. Order of work
Finish, test and commit each phase before the next, so the build is usable even if time runs out. Update `PROGRESS.md` after each phase.

### Phase 0: backup and status
1. If no verified backup of the current head exists, create a git bundle of all local branches in `D:\SalonOS-backups` and verify it.
2. Create the working branch. Write a short list of what remains, taken from the code, not only from old reports.

### Phase 1: every screen, and a local setup for testing (highest priority)
1. List every backend endpoint and workflow against a screen. Build until none that a person needs is missing.
2. Roles: Admin, Manager, HR, Accountant, Staff. Public pages: booking with OTP, manage booking, review.
3. Each role sees and can do only what its permissions allow. The backend enforces it, not only the menu.
4. Mobile first and accessible, with loading, empty, error and success states, form validation, confirmation before consequential actions, and plain-language messages.
5. One command starts the whole local stack (database, backend, frontend, workers, Ollama check), and one resets it. The start script refuses any database host that is not local.
6. Synthetic seed data: 2 branches, Admin, HR, Accountant, a Manager and at least 3 Staff per branch, services, rates, products, stock, bookings, attendance, leave, bills, expenses, feedback, and enough history for all five agent scenarios and the reports.
7. Local test accounts for every role, written to a git-ignored file. Do not print passwords. Any development-only sign-in or OTP viewer must refuse to run outside development, with a test proving it.
8. End-to-end browser tests per role against the real local stack, including attempts to reach another role's or another branch's data.

### Phase 2: LangGraph orchestrator
1. Use LangGraph for the Orchestrator only: a state graph with routing, specialist agent nodes, conflict check, escalation and trace, covering all five scenarios.
2. Keep the existing agents, LLM gateway (Ollama), permissions, proposals, approvals and deterministic executor. Code still decides facts. The graph ends when a proposal is waiting for approval. Approval and execution stay in the existing database flow.
3. Do not use a LangGraph checkpointer that creates its own tables, and do not use interrupts for approvals. Persistent state stays in the existing case, run and proposal tables.
4. LangSmith tracing off. Force the tracing settings off in code and test that no outside connection is made.
5. Keep the current orchestrator selectable by configuration. Run the same scenario tests on both engines. Make LangGraph the default only if all pass with the same safeguards; otherwise keep the current one and report why.
6. Add an architecture diagram of the graph to the docs.

### Phase 3: agent quality
1. Find why live runs produced zero drafts (prompt, output schema, token limit, timeout, validation). Compare `gemma3:4b` and `llama3.1:8b` on the same synthetic cases: draft rate, rejected text and reason, latency. Fix code problems and report model limits.
2. Add cross-agent conflict cases (reassignment against leave or a clashing booking, reorder against the limit) and prove them in tests and live runs.
3. Events must open and run cases automatically through the worker, with approvals still manual.
4. Give the Manager a branch margin view with revenue and material cost, and no payroll data. Keep the upload quota defaults. Leave the reorder limit unset.

### Phase 4: production hardening (local parts)
Report reconciliation against source rows; security review with fixes (authorization, branch isolation, input and upload checks, rate limiting shared across processes, security headers, dependency audit); performance (indexes, pagination, slow queries, measured load); structured logs, health checks and alerts; scheduled workers; backup and restore drill; Docker; CI configuration.

### Phase 5: verify and hand over
1. Start from an empty database: migrate, seed, run all backend, frontend and browser tests, static checks and secret scan.
2. Walk through every role and all five scenarios in a real browser against the local stack. Fix what fails and rerun.
3. Write:
   * `docs/master/TEST_GUIDE.md`: start commands, where the test accounts are, and numbered test steps with expected results for each role, public pages, the five scenarios, and denied actions.
   * `docs/master/RELEASE_CHECKLIST.md`: done and verified, built but unverified, blocked on the owner, not built, and exact go-live steps.
   * Setup, architecture, KPI and accuracy documents for the course submission, using measured results only.

## 4. Left for the owner (do not attempt)
Credential rotation, accountant answers, owner values and message approval, real providers, licence confirmation, better shelf photos, hosting, deployment and the branch trial.

## 5. Final reply
Short and plain: what works, what failed or was not run, test numbers, the LangGraph result, the command to start testing, and where the test guide is.

If the owner types `continue`, read `PROGRESS.md` and this file and resume.
