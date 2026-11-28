# SalonOS morning report

## Ready

**Partly ready.** The app starts locally with `.\scripts\dev.ps1 reset`, and the real vision, payroll, browser scenario and core evidence checks are present. The full backend suite and the full browser suite are not yet complete.

## Start in 20 minutes

1. From `D:\SalonOS`, run `.\scripts\dev.ps1 reset`.
2. Wait for `READY`, `Ollama: running` and `Vision: ON`.
3. Open `http://127.0.0.1:5199/dev-login.html`.
4. Sign in as Admin, then open Cases and Approvals.
5. Upload a real shelf photo through the Shelf Photos page or API.
6. Confirm a proposal, enter the person's verified count, and execute it.
7. Open Inventory overview and confirm the adjustment movement.
8. Stop with `.\scripts\dev.ps1 stop`.

## Verified

- Real photo upload/count: photo `e4588a91-cfe5-41ff-a872-b7db1a32716b`, observation `9d5122e5-967a-4fe1-bde9-cbd177aa7b85`, 4 units; ledger 40.
- S1 proposal `470bbe5f-5b9d-4fbd-8e8d-6c9da69893e4` approved and executed as stock movement `2d92f18d`; stock did not change before approval.
- Vision evaluation: 13 images, 504 ground-truth boxes, 73.08% of grid zones within +/-1, target 90% not met.
- Playwright: real scenario test passed S1-S5 in 2.1 minutes; proposals remained pending.
- Payroll and leave focused tests passed; 24 payroll/workforce tests also passed in an earlier targeted run.
- Known bugs fixed: PENDING low-rating lookup, REVIEWED advance cancel/count, branch-local S2 detection, nginx blob CSP.
- Static checks: frontend lint 0 errors, tsc passed, 367 Vitest passed initially and the 25 access tests passed after updating the removed Legacy menu assertion, production build passed, backend Ruff and mypy passed.

## Not complete

- Full backend suite, full browser suite and D4 premium polish.
- Fixed-January payroll tests need elapsed-period setup after the month-end cutoff was enforced.
- Demo previous-month salary/5000 advance/10000 net seed is not verified.
- Retail posting, S2-S5 approval/execution rehearse, and live Ollama-unavailable fallback need final runs.
- Model/data licences need owner confirmation.

## Demo fallback

- If Ollama is unavailable, use the code-calculated case facts and proposals; do not claim a model draft was produced.
- If the vision process is unavailable, report `Vision: OFF` clearly and use the honest not-processed state; do not manually invent S1 evidence.

## Owner-only items

Rotate credentials before hosted use or sharing. No hosted database, push, deploy or real messages were used. GST, statutory deductions, credit notes and real business values remain unset.

