# Stage 0 report: safety and baseline

Date: 2026-11-26. Branch: `stage-00-baseline` (created from the HEAD of `ui/premium-redesign`, `f03b368`, carrying the whole working tree). Nothing was pushed. No application behaviour was changed in this stage.

## 1. What changed
* Created `stage-00-baseline` and committed the whole working tree in 7 logical commits (below).
* Added `docs/master/DECISIONS.md` (11 decisions, D-001 to D-011) and this report.
* No application code, migration, test or dependency was edited in this stage. The files committed are the uncommitted work that already existed (Phase 12 follow-ups, migrations 0019-0021, rate limiting, logging, Docker, CI, locks, workflow tests, docs, the first three audit files and the master prompt).

## 2. Commits (all on `stage-00-baseline`, not pushed)
| Commit | Content |
|---|---|
| e2113de | CI workflow, Dockerfiles and ignore files, hash-pinned locks, helper scripts, `.gitignore` (`/videos/`, `/datasets/`) |
| 9c2e2c6 | Migrations 0019, 0020, 0021; business-hours model and branch service/schema; `verify_rls.sql`; DB schema doc; tests |
| f4e2d5e | Approved-proposal executor, LLM gateway and Gemini provider changes, agent API/schemas/models, authz registries, tests |
| 9031c90 | Rate limiting, structured logging, settings, session, `.env.example`, `conftest.py`, tests |
| d653809 | Workflow tests (visit, payroll, complaints, tenant isolation) and a billing test update |
| a312c15 | README, `docs/engineering`, `docs/product`, `docs/audit` (01-03), `docs/SALONOS_MASTER_PROMPT.md` |
| 45e617b | `frontend/package-lock.json` (patch-level refresh found in the tree; no dependency was changed in this stage) |

`docs/master/` (this report and DECISIONS.md) is committed after this report is written (see section 8).

## 3. Migrations
None added or changed in Stage 0. Head is `0021_app_role_set_option` locally. The hosted project `kszkfcmhjslstkphizia` is at 0020; the hosted database was not touched.

## 4. Safety checks before committing
**What `scripts/check_secrets.py` covers** (read from the code): files that `git ls-files --cached --others --exclude-standard` returns, so untracked files are included and git-ignored `.env` files are skipped. Five patterns: Supabase `sb_secret_` key, JWT-shaped token, private key block, database URL with a password, `SERVICE_ROLE...=` assignment. It skips `backend/tests/`, binary and `.lock` files and `package-lock.json`. It has no pattern for Google/Gemini keys or generic passwords.

**Results (paths and types only, no values):**
* `check_secrets.py` on the working tree: clean (also run before each of the 7 commits and again after).
* Wider scan (my own script, outside the repo) over the 759 files git would commit, adding Google API key, AWS, GitHub, Slack and generic secret-assignment patterns and including `backend/tests/`: 11 hits, all in test or fixture files (`backend/tests/test_access_api.py:966`, `test_config.py:46`, `test_configure_env.py:19,20,71`, `test_logging.py:70,239`, `test_security_jwt.py:125`, `frontend/e2e/support.ts:42`, `frontend/src/test/utils.tsx:72`). I looked at each with the value masked: all are short, obviously fake strings (prefixes such as `Fake@`, `e2e.`, `test-`, `legac...`, a URL with a masked password, `hunter2...`). Judged fixtures, not real credentials.
* Git history (all refs, 16 commits at the time, added lines only): 8 hits, all the same test and fixture files in their first commits. No Gemini key pattern, no Supabase secret key outside a test fixture, no private key.
* **Limit of these scans:** they find credential-shaped text. They cannot detect a real password that has no recognisable shape. I did not open any `.env` file, so I could not search the repository for the actual value of the database password or keys. Rotation (section 7) is the only complete answer.
* Confidential data in new or changed files: searched all docs, README, e2e and scripts for phone numbers, e-mail addresses (excluding `example.*`, `noreply`), the salon business name and rupee prices. Hits exist only in files that are already tracked and unchanged in this stage. `README.md` is changed and contains no hit in the added lines. `docs/audit/` and the other new docs have no phone, e-mail, price or customer data. Not committed and still ignored: `/assets/`, `/import/`, `/videos/`, `/datasets/`, `.env*` (0 tracked files in those folders).

**Proof that tests cannot reach the hosted database (condition C), from the code:**
1. `backend/tests/conftest.py:14` sets `SALONOS_ENV_FILE` to the null device before the app is imported, and `backend/app/core/config.py:20` reads its env file from that variable, so `backend/.env` is never loaded.
2. `conftest.py:15-22` removes `DATABASE_URL` and the Supabase variables from the process environment.
3. Tests use an embedded local PostgreSQL (`conftest.py:83-96`) unless `TEST_DATABASE_URL` is set; it was not set (checked by name), and `_refuse_hosted_database` (`conftest.py:65-72`) exits if a URL contains `supabase.co`, `supabase.com` or `pooler.`.
4. Migration tests pass their own URL (`config.attributes["database_url"]`, `alembic/env.py:29-31`), so Alembic's settings fallback is not used.
5. `test_configure_env.py` works in a temporary repository, not the real `.env`.
6. Live model tests are skipped unless `RUN_LIVE_GEMINI=1` / `RUN_LIVE_LLM=1`; the run script removed those and the Gemini and database variables from the process first.

## 5. Baseline results (real output, run once, no auto-fix, no dependency changes)
| Check | Result |
|---|---|
| `ruff check .` | All checks passed |
| `ruff format --check .` | 316 files already formatted |
| `mypy` | no issues in 314 source files |
| `pytest` (full, local embedded PostgreSQL 16, Windows) | **1756 passed, 8 skipped** in 942 s (15:42) |
| `npm run lint` (oxlint) | exit 0, 7 warnings `react(only-export-components)` |
| `npm run format:check` | clean |
| `npm run typecheck` | exit 0 |
| `npm test` (Vitest, from PowerShell) | 20 files, 335 tests passed |
| `npm run build` | built; warning: one chunk is 1,293 kB (over 500 kB) |
| `npm audit` | 0 vulnerabilities |
| `check_secrets.py` | clean |

The 8 skipped tests are opt-in live-model benchmarks (5 in `test_live_agents.py`, 3 in `test_gemini_benchmark.py`); they were deliberately not run (no paid or hosted call). A `ConnectionAbortedError [WinError 10053]` stack trace appears at the start of the pytest output; the suite continued and finished green, so I treat it as a harmless socket message from the embedded server start-up, but I did not investigate its source.

Failures: none. Nothing was left unfixed.

## 6. Not verified
* The GitHub Actions workflow has never run on GitHub. Docker images have never been built. Trivy has never run.
* The hosted database has not been touched by this stage (and was not tested). Hosted state is only what was recorded earlier (head 0020, SET grant applied by hand).
* No Playwright end-to-end browser tests were run.
* The skipped live-model tests were not run.
* The rest of the project audit (`00`, `04`-`07`) is not written (D-009).
* The 7 oxlint warnings, the large chunk and the unexamined WinError 10053 line are recorded, not fixed.

## 7. Key-rotation checklist (you do this; I never read or print values)
Do these in order. Nothing here is automated.
1. **Old Supabase project:** in the old account's dashboard, delete the project (or at least reset its database password and revoke its API keys). It held the first exposed credentials.
2. **New project (`kszkfcmhjslstkphizia`), database password:** Project Settings, Database, reset the database password. Update `SUPABASE_DB_PASSWORD` in the root `.env`, then update the password inside `DATABASE_URL` in `backend/.env` (re-running `scripts/configure_env.py` regenerates it from the root `.env`; check the output file stays git-ignored).
3. **New project, API keys:** Project Settings, API Keys: create a new secret key, update `SUPABASE_SECRET_KEY` in the root `.env`, then revoke the old secret key. The publishable key is public by design; rotate it only if you want to.
4. **JWT signing:** the project uses asymmetric keys through JWKS; if a legacy `SUPABASE_JWT_SECRET` was ever set anywhere, rotate or remove it.
5. **Gemini key** (pasted into chat earlier): in Google AI Studio delete that key and create a new one. Do not put the new key in any file; the benchmark script takes it from the process environment only.
6. **Where else to look:** any place you pasted a key (chat logs, notes, screenshots, a password manager entry). If the repository is ever made public, rotate first, because history was scanned only for credential-shaped text.
7. **After rotating:** confirm the app still connects locally, run `python scripts/check_secrets.py`, and tell me. I will then re-run the hosted read-only checks only with your explicit approval of that exact command.
8. Do not push the repository before steps 1-5 are done.

## 8. Risks
* `ui/premium-redesign` and `stage-00-baseline` both exist; the stage branch is 7 commits ahead plus the `docs/master` commit.
* CRLF line endings: Git warned that CRLF would become LF in about 25 working-copy files. Content is unchanged; a `.gitattributes` decision is not made here.
* The hosted project lacks migration 0021 in its version table; its effect was applied by hand. Applying 0021 later is a no-op but needs your approval for that exact command.
* The master prompt names `docs/MASTER_PROMPT.md`; the real file is `docs/SALONOS_MASTER_PROMPT.md` (D-001).

## 9. Decisions needed
* Whether to add a `.gitattributes` to settle line endings (not done).
* Confirmation from the course mentor on LangGraph (D-008).
* Approval to start Stage 1 (verify F1-F19, finish the audit, write `docs/master/GAP_REPORT.md`).

## 10. Next stage
Stage 1: verify and plan. No application code changes; temporary verification tests stay outside the repository. Deliverables: complete `docs/audit/` (00, 04-07), verify F1-F19 and every rule in sections 2-3 against the code, list new defects by severity, and write `docs/master/GAP_REPORT.md` with Keep / Change / Build / Remove, a migration plan, order and risks.
