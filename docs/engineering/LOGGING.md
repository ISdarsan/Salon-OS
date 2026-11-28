# Logging and how to inspect it

Status: implemented locally (`backend/app/core/logging.py`, request middleware in `backend/app/main.py`), covered by
`backend/tests/test_logging.py` (40 tests). No log shipping, retention or alerting is configured; that is a deployment decision.

## Format
`LOG_FORMAT=auto|json|text`. `auto` = JSON lines in `staging`/`production`, readable text otherwise. JSON example:

```json
{"ts":"2026-11-26T09:12:44.381+00:00","level":"INFO","logger":"salonos.access","message":"request","request_id":"3f2a...","method":"POST","route":"/api/v1/organizations/{organization_id}/invoices/{invoice_id}/payments","status":201,"duration_ms":38.2}
```

## What every request logs
One `salonos.access` record: `method`, `route` (the **template**, never the real path or query string), `status`,
`duration_ms`, `request_id`. 5xx are `ERROR`, everything else `INFO`. No client address, token, header or body is logged.

## Correlation
* `request_id` is on every record written during a request and is returned in the `X-Request-ID` response header and in
  every error body. A caller may supply one only if it is ASCII alphanumeric and at most 64 characters; anything else is
  replaced by a generated id, so a correlation id can never inject content.
* `agent_run_id` is added to every record written while an agent run executes (`bind_agent_run`).

## Other events
* **Unhandled error:** `message="Unhandled error"` with `exception: {type, message, stack[]}` (no raw traceback text, and
  source paths are shortened so machine-specific directories do not appear).
* **Provider failure/retry:** `message="llm provider call failed"` with `provider`, `model`, `error_code`, `retryable`,
  `will_retry`, `retries_left`, `fallback_from`. Never the prompt or the answer.
* **Database:** `message="database error; transaction rolled back"` with `error_type`. SQL text, parameters and the
  server's `LINE n:` / `DETAIL:` echo are stripped.
* **Rate limit:** warning `rate limit exceeded` with `limit_class`, `retry_after`.
* **Background jobs:** the product has no background worker; agent runs and the approved-proposal executor are synchronous
  inside a request, so their failures are request-scoped records. Add job logging when a queue exists.
* Library loggers that print full URLs (`httpx`, `httpcore`, `uvicorn.access`) are held at WARNING.

## Protections (one filter on the application handler)
Masked in messages and in every `extra` field: passwords, tokens, API keys, `Authorization`/`Bearer`/`Basic` values, cookies,
JWTs, provider key shapes, `scheme://user:pass@host` connection strings, key-like query parameters, e-mail addresses and
phone-like numbers. Control characters and line breaks are escaped (no forged log lines); values are truncated at 1000
characters. Full LLM prompts and responses are not logged by any code path. Redaction is pattern-based: it is a safety net,
not a licence to log customer data. **Call sites must not log request bodies, prompts or personal data.**
Limitation: records emitted through a handler other than the application one (for example a test's) are not sanitised.

## Inspecting logs
```bash
# JSON in production: one record per line
jq -c 'select(.level=="ERROR")' app.log
jq -c 'select(.request_id=="<id from the X-Request-ID header or an error body>")' app.log   # everything one request did
jq -c 'select(.agent_run_id=="<run id>")' app.log                                          # one agent run
jq -c 'select(.logger=="salonos.access" and .status>=500)' app.log
jq -c 'select(.logger=="salonos.access" and .status==429)' app.log                          # rate limiting
```
Locally the text format prints `HH:MM:SS LEVEL logger req=<first 8> run=<first 8>: message key=value`; grep the 8-character prefix.
To report a problem, quote the `request_id` from the response; never paste tokens or customer data.

## Not done
Metrics, tracing, alerting, log retention and a log shipper are not set up and are not claimed.
