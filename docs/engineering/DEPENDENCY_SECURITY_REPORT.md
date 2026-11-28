# Dependency security report

Date of scan: **2026-11-26**. Scope: the repository as it is on the developer machine (uncommitted working tree).
This is a point-in-time scan against public advisory databases; it says nothing about vulnerabilities not yet published.

## Tools
| Ecosystem | Tool and version | Source of advisories | How it was run |
|---|---|---|---|
| Python | `pip-audit` 2.10.1 | PyPI JSON advisory service (PyPA / OSV data) | Installed into a **throwaway virtual environment outside the repository** (scratchpad), not globally and not into the project environment. Run with `--path` against the backend environment's `site-packages`. |
| npm | `npm audit`, npm 11.6.1 (Node v22.14.0) | npm registry advisory database (GitHub Advisories) | Built in; no install. Run in `frontend/`. |
| Containers | **not run** | n/a | No Docker, Trivy or Grype on this machine, and the Dockerfiles have never been built (see `DOCKER_GUIDE.md`). Container image and base-image findings are therefore **unknown**. |

Both scans needed network access to the advisory services (the dependency names and versions were sent to them; no source code and no secrets).

## Files scanned
* Python: the installed environment of `backend/.venv` (60 distributions resolved, including transitive and the `dev`/`localdb` extras). The project's own package `salonos-backend` is not on PyPI and was skipped (expected).
  Declared ranges are in `backend/pyproject.toml`; at the time of the scan there was no lockfile. **Update:** `backend/requirements/*.lock` now exist (hash-pinned, same versions as were scanned; see `DEPENDENCY_MANAGEMENT.md`) and `pip-audit` on `all.lock` also reports no known vulnerabilities.
* npm: `frontend/package.json` + `frontend/package-lock.json` (451 packages: 277 production, 117 dev, 88 optional, 17 peer).

## Findings
### Python: none
`pip-audit`: *No known vulnerabilities found* (60 packages audited).

### npm: 4 moderate, all one chain, now fixed
Before remediation `npm audit` reported 4 **moderate** (0 critical, 0 high, 0 low):

| Package | Kind | Advisory | Path |
|---|---|---|---|
| `minimatch` 10.2.6 | transitive | GHSA-g3hv-75wg-m249: potential denial of service via glob-parts amplification (affected 7.0.0 – 11.0.0 range reported) | `shadcn` → `ts-morph` → `@ts-morph/common` → `minimatch` |
| `@ts-morph/common` 0.27.0 | transitive | via minimatch | same |
| `ts-morph` 26.0.0 | transitive | via @ts-morph/common | same |
| `shadcn` 4.23.0 | **direct** | via ts-morph | `frontend/package.json` `dependencies` |

**Exploitability here: very low.** `shadcn` is the component-scaffolding CLI. The application imports only a stylesheet from it
(`@import "shadcn/tailwind.css"`), and `ts-morph`/`minimatch` run only when a developer runs the CLI on local files. They are not
part of the shipped bundle and process no user input. The advisory is a denial of service of the tool, not of the product.

## Remediation (one change)
`npm update shadcn` → `shadcn` 4.23.0 → **4.23.1**, which depends on `ts-morph` 28 / `@ts-morph/common` 0.29.1 / `minimatch` 11.0.9.
`package.json` is unchanged (the existing `^4.23.0` range already allows it); only `package-lock.json` changed
(105 insertions, 110 deletions). npm also moved a few transitive packages by patch or minor version while resolving the tree:
`@babel/*` 7.29.14→7.29.15 (and `plugin-transform-typescript` 7.29.9→7.29.15), `brace-expansion` 5.0.13→5.1.0,
`browserslist`, `caniuse-lite`, `baseline-browser-mapping`, `electron-to-chromium`, `node-releases`, `update-browserslist-db`
1.3.4→1.4.0, `socks` 2.8.10→2.8.11, `systeminformation` 5.33.23→5.33.26, `@shadcn/registry` 0.2.1→0.2.2, plus new `cn`/`@isaacs/nonrecursive-glob-match` entries.
No major-version upgrade and no "upgrade everything".

Compatibility check after the change: `npm audit` **0 vulnerabilities** (also with `--omit=dev`); `tsc -b` clean; `vitest` **20 files, 335 tests passed**;
`vite build` succeeds. (The baseline lockfile was verified to fail the same vitest runs under Git Bash and pass under PowerShell, so a first
"20 failed" result seen in Git Bash was a shell/path quirk of the runner and not caused by the upgrade.)

## Accepted risks, false positives, gaps
* **Containers: not scanned locally** (tooling absent). CI now builds and Trivy-scans both images (`CI_GUIDE.md`), but that job has never run; until it does, container findings are unknown. Base images `python:3.x-slim` and `node`/`nginx` carry OS packages that this scan does not cover.
* **Python pinning: resolved locally.** The hash-pinned locks (`DEPENDENCY_MANAGEMENT.md`) make installs reproducible; CI audits them (`dependency-scan` job). Not yet verified in GitHub Actions.
* **Advisory databases lag:** a clean result is "no *known* advisories on this date".
* `pip-audit` audits installed versions only; it does not reason about reachability. Reachability was assessed manually for the npm items only.
* The pasted-in-chat Gemini key and the earlier Supabase credential exposure are **secret-handling issues, not dependency findings**; they remain open and need rotation by the owner (see `PRODUCTION_READINESS.md`).

## Reproduce
```bash
cd frontend && npm audit
python -m venv <scratch>/auditenv && <scratch>/auditenv/Scripts/pip install pip-audit
<scratch>/auditenv/Scripts/pip-audit --path backend/.venv/Lib/site-packages
```
