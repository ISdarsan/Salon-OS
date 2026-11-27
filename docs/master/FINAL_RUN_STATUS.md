# Final run status

Start time: 2026-11-27 23:50:55

| Task | Status | Tests / evidence |
|---|---|---|
| 0 Stabilise | done | C: 1.4 GB free; D: 122 GB free; demo stack stop requested; Ruff/format/mypy pass; authz 11 passed |
| 0 Stabilise (rerun) | done | C: 13.9 GB free; D: 122.6 GB free; no pytest/dev/live/vite preview processes found; stopped demo stack; Ruff passed; format passed; mypy passed; authz suite 36 passed |
| 2 Payroll and self-service integrity | partly | Targeted Ruff passed; payroll_rules/workforce tests 24 passed plus 2 focused passed, 1 earlier run failure fixed; full suite not run; demo previous-month/5000-advance seed not yet added |
| 1 Real vision flow | done | Real reset: Vision ON. Uploaded photo IMG...; count 4, ledger 40, S1 case 315a8bd3, proposal 470bbe5f, approved, executed stock movement 2d92f18d from 40 to 4; no stock change before approval; eval 13 images 73.08% within +/-1, median warm 6.09 s |
| 3 Known bugs | partly | Fixed low-rating PENDING lookup, REVIEWED advance cancel/pending count, branch-local S2 detector, and nginx blob CSP. Advance/scenario targeted run: 3 passes, 1 old fixed-January payroll test failed at the new month-end cutoff; test setup not yet shifted to a future/elapsed period |
| Demo walkthrough | done | Real Playwright scenario test passed all S1-S5 in 2.1 min after uploading a real shelf photo; 10 proposals remained pending |
| UI and documents | done | Removed Legacy/Add-on access menu entries and stale test assertion; updated README, test guide, UI handoff and submission documents; frontend lint/tsc/build and access Vitest passed; backend Ruff/mypy passed |
