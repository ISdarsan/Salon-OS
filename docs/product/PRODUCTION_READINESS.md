# Production readiness (status as of 2026-11-26)

**Verdict: not ready for production.** The core is well tested locally, but identity operations, deployment, monitoring,
monitoring and alerting and several owner decisions are missing, and nothing has been exercised on a hosted environment.
Only verified status is recorded. "Verified" means a test or command was actually run; see `TEST_RESULTS_2026-11-26.md`.

## Implemented and tested (local, synthetic data)
* Multi-tenant isolation: forced RLS, server-side authorization context, 317 classified routes with a role-access golden file.
* Billing core (GST-inclusive math, idempotent issue, split payments, refunds with limits, PDF), inventory ledger, purchasing,
  payroll and expenses, complaints and reviews, reports, customer portal, scheduling.
* Agent runtime (read-only tools, proposals, separation of duties, kill switch) and, new, the approved-proposal executor
  limited to one action that creates a draft purchase order.
* Branch business hours (recorded configuration) and the Gemini adapter's streaming/plain fallback (mock-tested).

## Implemented but unverified
* Sign-in against a real identity provider; hosted database behaviour; Playwright suites (not run in this audit).
* Docker images (written, never built: no Docker on the authoring machine).
* Backup and restore procedure (see `BACKUP_AND_RESTORE.md` validation record).
* Agent quality with a hosted model: the Gemini benchmark produced no data (provider returned 429/503).

## Partially implemented
* Billing corrections: refunds and cancellation exist, credit notes do not (`CREDIT_NOTE_DESIGN.md`).
* Memberships: fee and member prices work, benefits and scope rules are undecided.
* Business hours: stored, not yet used by booking or availability.
* Workflow chains: A, E, I (execution), J added; C, G, H still per-module.

## Blocked by an owner decision
GST rates and registration (blocks invoicing per branch), membership scope and fee tax, discount and refund limits,
cancellation and no-show policy, payroll and commission policy beyond monthly fixed salary, retention and deletion rules,
churn definition, notification channel, hosting plan. Details: `OPEN_BUSINESS_DECISIONS.md`.

## Blocked by an external dependency
Identity-provider admin access (invitations, password reset, session revocation), payment gateway, SMS/email/WhatsApp provider,
hosted Gemini capacity, credential rotation (the exposed Supabase password and secret key must be rotated first).

## Research prototype only
Shelf vision (not connected to inventory; keep it that way until validated and a camera plan exists).

## Security review summary (from this audit, not a penetration test)
Good: server-side authz, RLS everywhere, append-only audit/agent trails, secrets out of code, hosted LLM off by default and
customer data never sent to it, executor bound to approval, permissions, expiry and single execution.
Added locally since the last revision (none verified on a hosted environment): rate limiting (`RATE_LIMITING.md`, in memory, per process), structured
redacted logging (`LOGGING.md`), and a Python and npm dependency scan (`DEPENDENCY_SECURITY_REPORT.md`: Python clean, npm 4 moderate findings fixed).
Open: rate-limit counters are per process (a shared store is needed for several instances); no metrics, log shipping or alerting;
container images never built or scanned locally; the CI workflow (container build, Trivy scan, pip-audit, npm audit, lock freshness) is written but has **never run on GitHub**; Python dependencies are now hash-pinned (`DEPENDENCY_MANAGEMENT.md`) and the locked install is now exercised on Windows and on Linux (WSL, Python 3.13: full suite 1750 passed, 8 skipped) but not inside the image or in GitHub Actions; CORS and production configuration validation not reviewed against a real
deployment; no webhook handling (nothing to sign yet).

## Gate before any production use
1. Rotate exposed credentials. 2. Owner answers the blocking decisions above. 3. Hosted staging with a real identity provider,
   migrations run there, smoke tests and the Playwright suites run. 4. Verified backup and a restore drill. 5. First green GitHub Actions run (including the container scan), a shared rate-limit store if more than one instance runs, log shipping and an uptime/5xx alert. 6. Owner sign-off on this document.
