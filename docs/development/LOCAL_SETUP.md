# Local Development Setup

Tested on Windows 11 with Node 22.14 / npm 11 and Python 3.13. macOS/Linux differ only in venv paths.

## 1. Prerequisites

| Tool | Version | Notes |
|---|---|---|
| Node.js | 22.x LTS | npm 10+ |
| Python | 3.12+ (3.13 used) | on Windows use the launcher: `py -3.13` |
| Git | recent | |
| A Supabase project | — | needed to sign in for real; see [SUPABASE_SETUP.md](SUPABASE_SETUP.md). **Not needed to run the tests.** |

## 2. Get the code

```powershell
cd D:\SalonOS          # use an UPPERCASE drive letter (see Troubleshooting)
```

## 3. Backend

```powershell
cd backend
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev,localdb]"     # localdb = embedded PostgreSQL for tests
copy .env.example .env                                           # then fill in (see SUPABASE_SETUP.md)
.\.venv\Scripts\python.exe -m alembic upgrade head               # needs DATABASE_URL
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```
- Health: http://localhost:8000/api/v1/health · Readiness: http://localhost:8000/api/v1/ready · Docs (non-production): http://localhost:8000/docs
- Without `DATABASE_URL` the API still starts; `/ready` answers `503` and protected endpoints answer `503 service_unavailable`.
- macOS/Linux: `python3 -m venv .venv && source .venv/bin/activate && pip install -e ".[dev,localdb]"`.

## 4. Frontend

```powershell
cd frontend
npm install
copy .env.example .env.local        # fill in VITE_SUPABASE_URL and VITE_SUPABASE_PUBLISHABLE_KEY
npm run dev                         # http://localhost:5173
```
Without the Supabase variables the app runs and shows "Sign-in is not configured for this environment".

Scripts: `npm run build` · `typecheck` · `lint` · `test` · `format` / `format:check`.

## 5. Run the whole application

Terminal 1 — backend (above). Terminal 2 — frontend (above). Open http://localhost:5173, register, then have an operator grant a role (see SUPABASE_SETUP §6) so the account can see a workspace.

## 6. Run all checks (same gates as CI)

```powershell
./scripts/check-all.ps1      # Windows
./scripts/check-all.sh       # macOS/Linux/Git Bash
```
Runs: secret scan → backend (ruff, format, mypy, pytest) → frontend (typecheck, oxlint, prettier, vitest, build). Details in [TESTING.md](TESTING.md).

## 7. Database and migrations

See [DATABASE_MIGRATIONS.md](DATABASE_MIGRATIONS.md). Operator commands for the first organization/owner: `python -m app.cli --help`.
The development Supabase project must hold **synthetic data only**.

## 8. Adding UI components (shadcn)

```powershell
cd frontend
npx shadcn@latest add dialog
```
Known quirk: this shadcn version imports `cn` from a stray npm package named `cn`. After adding components run:
```powershell
(Get-ChildItem src\components\ui\*.tsx) | ForEach-Object { (Get-Content $_ -Raw) -replace 'from "cn"','from "@/lib/utils"' | Set-Content $_ -NoNewline }
npm uninstall cn
```
(`src/lib/utils.ts` already exports the real `cn`.)

## 9. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Vitest: "failed to find the current suite" | Windows drive-letter casing. `cd D:\SalonOS\frontend` (uppercase `D`) before `npm test`. Not a code defect. |
| Backend tests skip with "No PostgreSQL available" | install `.[localdb]`, or set `TEST_DATABASE_URL` to a local PostgreSQL superuser URL |
| `python` is 3.10 | create the venv with `py -3.13` |
| Frontend: "Sign-in is not configured" | set the two `VITE_SUPABASE_*` variables in `frontend/.env.local` and restart `npm run dev` |
| Signed in but "not linked to a salon" | expected until an operator grants a role (SUPABASE_SETUP §6) |
| `/ready` is 503 | check `DATABASE_URL`, run `alembic upgrade head` |
| Port in use | change `--port` / `server.port` and update `VITE_API_BASE_URL` / `CORS_ORIGINS` |
