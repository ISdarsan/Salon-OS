# Release checklist (state on 2026-11-27, branch `final-build`, local only)

Nothing is pushed, merged or deployed. The hosted database was not touched.

## Done and verified on this computer
| Item | Measured result |
|---|---|
| Backend tests, one full run | 2037 passed, 4 failed, 24 skipped (opt-in live-model and benchmark tests), 42 min. The 4 were fixed (one undocumented setting; three auto-start tests, one real starvation bug in the query) and the affected files re-run: all passed. **The full suite was not run again after the fixes.** |
| Frontend unit tests | 367 of 367 passed; typecheck and build pass; lint has warnings only |
| Real-stack browser suite, empty database | last full run 122 passed, 1 failed (a timing race in the test); that test was fixed and passed alone. **No single full run with 123 of 123.** |
| Demo stack walkthrough | 11 of 11: public page, five scenarios ready, all 6 proposals pending, screens for 8 accounts, other-branch call 403 |
| Review link button (added last) | browser test passed on freshly reset data; unit tests passed after the change |
| `ruff` check and format | pass |
| Secret scan | clean before each commit |
| LangGraph orchestrator (default) | 89 scenario tests passed on each engine; 8 graph tests passed (`orchestrator-graph.md`) |
| Hardening, local parts | `phase4-hardening.md`: dependency audits clean, backup and restore drill 8 of 8, load p95 234 ms (small data, 8 clients) |

## Known gaps
* Customer portal pages and Task 1 browser audit: public and role specs exist, but a new manual defect list has not yet been produced.
* Today view API/UI built and focused-tested; the complete desktop/mobile role walkthrough is not yet clean.
* Role feature audit is written from real permissions/routes/screens; a complete browser verification for every role remains open.
* Endpoint coverage now uses exact method/full-path matching and reverse checking. It reports 70 backend and 18 reverse candidates; dynamic frontend URL templates need parser review before all can be called confirmed product gaps.
* `mypy app tests`: pass, no issues in 378 source files.
* Frontend Nginx security headers and configurable CSP: built in config, not container-built here.
* Dependency audit: pip-audit no known vulnerabilities; npm audit 0 vulnerabilities.
* Docker build/smoke: not run because Docker is not installed.
* `mypy`: 48 errors remain in older test files (present before this run). Application code was not the source of any.
* `scripts/endpoint_coverage.py` reports 0 gaps but matches loosely: it had marked the review-link endpoint as having a screen when none existed (now added). **A person should not rely on its "0 gaps"; screens were not re-audited one by one.**
* The walkthrough checks which screens open and key refusals; it does not click through every action. Follow `TEST_GUIDE.md` for that.

## Built but not verified
* Docker files and CI workflow: never built or run (no Docker, no repository host).
* The live local model through the LangGraph engine was not measured separately for quality or latency.
* HSTS and behaviour behind a real proxy.

## Blocked on the owner
1. **Rotate the exposed credentials (D-017). Hard blocker** before real data, push or deployment.
2. Accountant answers: GST, discount and refund limits, credit notes, statutory payroll deductions.
3. Owner values: reorder limit, upload quotas, message template wording and approval.
4. Real SMS/WhatsApp provider; alert delivery channel; drafting model choice.
5. Licence confirmation for the photo data and model weights; better shelf photos.
6. Hosting choice and the branch trial.

## Not built
Credit notes; statutory deductions; real message provider; frontend security headers (depends on host); alert sending; vision target (73.1% of zones within +/-1, target 90%).

## Go-live steps, in order
1. Rotate credentials; put new values only in the host's secret store.
2. Get the accountant's answers and set owner values.
3. Choose hosting. Build the Docker images and run CI for the first time; fix what fails.
4. Run the full backend and browser suites once more, in one clean pass.
5. Back up the hosted database, migrate it to the current head, run the verification in `docs/engineering/BACKUP_AND_RESTORE.md`.
6. Set `ENVIRONMENT=production`, `RATE_LIMIT_BACKEND=postgres` (if more than one API process), CORS to the real address; confirm no development tool is deployed.
7. Add the frontend security headers (`docs/engineering/OPERATIONS.md`).
8. Run the worker as a service and schedule `python -m app.cli alerts`.
9. Connect and approve the real message provider and templates.
10. Repeat the dependency audit; trial in one branch before the others.
