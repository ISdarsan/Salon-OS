# Rate limiting

Status: implemented locally (`backend/app/core/ratelimit.py`, one ASGI middleware), covered by `backend/tests/test_rate_limit.py`
(34 tests). Not load-tested. Not exercised behind a real reverse proxy.

## What is limited
Requests per 60-second sliding window. Every limit is configurable; defaults are in `backend/.env.example`.

| Class | Applies to | Key | Default |
|---|---|---|---|
| `ip` | every `/api/v1` request except `/health`, `/ready` | client address | 600 |
| `unauth` | a **write** (POST/PUT/PATCH/DELETE) with a missing or invalid bearer token | client address | 30 |
| `agent` | create/execute/retry agent runs, LLM warm-up (one run = two calls) | verified user (+ organization) | 60 |
| `sensitive` | payments, refunds, payroll writes, advance/expense approve/pay, agent-proposal approve/reject/execute, access grants and lookups, customer lookup, `/portal/enroll` | verified user (+ organization) | 60 |
| `export` | CSV/PDF exports (a backstop; the per-person export throttle of 20 per 10 minutes also applies to reports) | verified user (+ organization) | 120 |
| `write` | every other mutation | verified user (+ organization) | 240 |

The older per-person lookup throttle (20 per 10 minutes, `app/core/throttle.py`) is unchanged and still applies on top.

## Properties
* **429 shape:** standard error envelope `{"error": {"code": "rate_limited", "message", "request_id", "retry_after_seconds"}}`
  plus a `Retry-After` header. It carries the request id and CORS headers.
* **No existence leaks:** the limiter runs before authorization and answers every caller identically. A real and an
  unknown organization id produce the same 429 (tested). Bad tokens only ever consume the caller's own *address* bucket,
  never an account's bucket, so nobody can lock another person out.
* **Not spoofable by headers:** identity keys are the client socket address or the subject of a *verified* token.
  `X-Forwarded-For` is ignored unless `RATE_LIMIT_TRUSTED_PROXY_HOPS` > 0; then only the entry that many hops from the
  right (the one your own proxy appended) is used, and malformed entries fall back to the socket address.
* **Tenant- and user-aware:** each limited request counts in a (class, user, organization) bucket at the configured limit
  and in a (class, user) bucket at twice the limit. Changing the organization id in the URL therefore cannot buy a fresh
  allowance (tested). There is deliberately **no organization-wide aggregate bucket**: it cannot be enforced before
  authorization without letting a stranger observe or exhaust another tenant's budget. A per-organization quota needs the
  check after authorization and is a follow-up.
* **No authorization bypass:** the middleware only ever *refuses*; it grants nothing and skips no check.

## Limits you must know about
* **Per process.** Counters live in memory: with N API workers/instances the effective allowance is up to N times larger and
  counters reset on restart. A shared store (Redis) is the follow-up for multi-instance deployments. The backend sits behind
  the `RateLimitBackend` protocol (`hit`, `reset`), so Redis is an additional implementation, not a rewrite. It is **not** a
  required dependency and nothing silently depends on it.
* Users behind one NAT share the `ip` and `unauth` buckets; raise `RATE_LIMIT_IP_PER_MINUTE` if that matters.
* JWT verification happens twice per limited request (middleware and endpoint). Keys are cached; the cost is small but real.
* Reads other than exports are only subject to the `ip` limit.

## Operating it
Tune with the `RATE_LIMIT_*` variables; `RATE_LIMIT_ENABLED=false` switches it off (not recommended outside local work).
A 429 appears in the access log with `status=429` and a `rate limit exceeded` warning that names the class, never the key.
