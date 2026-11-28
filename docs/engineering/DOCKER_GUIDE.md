# Docker guide

**Status: the Dockerfiles were written but never built or run (Docker build and container health check: not yet verified).** The nearest local evidence is indirect: on Linux (WSL) the hash-pinned runtime install works and the backend starts with no credentials and answers `/api/v1/health` with 200, which is what the image's start command and `HEALTHCHECK` rely on. That is not an image build. The authoring machine has no Docker. Treat the first
build as a verification step and record the result here.

## Files
* `backend/Dockerfile`: Python 3.13 slim, installs the hash-pinned `backend/requirements/runtime.lock` (`pip install --require-hashes --no-deps -r ...`) and then the package (`pip install --no-deps .`), runs as an unprivileged user (uid 10001),
  `SALONOS_ENV_FILE=/dev/null` so no `.env` is read (configuration comes only from the container environment), a `HEALTHCHECK`
  on `/api/v1/health`, and runs `uvicorn app.main:app` on port 8000 with `--proxy-headers`.
* `frontend/Dockerfile`: Node 22 build stage (`npm ci`, `npm run build`), then nginx serving `dist/` with SPA fallback.
  The `VITE_*` values are public by design and are passed as build arguments (never the service/secret key).
* `.dockerignore` files exclude `.env*`, virtualenvs, tests, caches and build output.

## Build and run (example; values come from your own secret store)
```bash
docker build -t salonos-backend ./backend
docker build -t salonos-frontend ./frontend \
  --build-arg VITE_API_BASE_URL=https://api.example.test \
  --build-arg VITE_SUPABASE_URL=... --build-arg VITE_SUPABASE_PUBLISHABLE_KEY=...
docker run --rm -p 8000:8000 --env-file ./backend.runtime.env salonos-backend   # env file kept OUT of the repo
```
Required runtime variables are listed in `DEPLOYMENT_GUIDE.md` (names only). With no `DATABASE_URL` the API starts but
`/api/v1/ready` answers 503, which is the intended signal for an orchestrator.

## Not provided, on purpose
* No `docker-compose.yml`: the application expects a Supabase-style PostgreSQL and identity provider, and a compose file
  with invented credentials would be misleading. A local database for development is the embedded server in `LOCAL_SETUP.md`.
* No migration step in the image start command. Migrations are an explicit, reviewed operator step.

## Troubleshooting
| Symptom | Likely cause |
|---|---|
| container unhealthy | `/api/v1/health` is liveness only; check the logs. `/ready` shows database reachability |
| `ready` = 503 | `DATABASE_URL` missing or unreachable; use the direct or session-pooler connection |
| CORS errors in the browser | `CORS_ORIGINS` must list the exact frontend origin |
| JWT errors | `SUPABASE_URL` / `SUPABASE_JWKS_URL` do not match the project that issued the token |
