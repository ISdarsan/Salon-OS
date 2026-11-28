# Stage 9: Notifications and churn

Branch `stage-09-notifications-churn` (from `stage-08-expenses-feedback`). Local only, not pushed. Hosted database untouched (D-017). Synthetic data only. Migration 0031.

## What was built
**Outbox and worker (3.9, F16; D-061, D-062, D-065)**
* The outbox holds the template key, category (transactional or marketing), customer, idempotency key, attempts and the last error class. One database function queues everything and is idempotent by key.
* `python -m app.cli worker` (once, or `--loop`): expires booking requests, escalates overdue complaints, refreshes churn, queues review links for billed visits, sends. Each step is its own transaction.
* Sending: one row per transaction (`SKIP LOCKED`), provider idempotency key on every send, retry after 1, 5, 15 minutes and 1 hour, failed after 5 attempts. The fake provider ignores a key it already accepted, like real providers that support idempotency keys.
* Automatic messages (transactional): review link per billed visit, booking confirmed, rejected, cancelled by the salon.

**Consent (D-063)**
* Marketing needs the customer's latest `marketing` consent to be `granted`. Checked when queued (otherwise stored as `suppressed`) and again when sending (a withdrawal in between wins). Nothing is seeded: the owner must publish a marketing text first.
* Opt-out: the customer withdraws in the portal, or the Admin records it. Append-only history.

**Churn (D-064)**
* 3 or more visits: at risk when days since the last visit are more than 1.5 times the median gap. Fewer: more than 60 days. Upcoming booking excludes. The reason sentence is stored and returned by `GET /churn`. Managers see their branch's customers. The Admin queues one win-back per lapse, only to consented customers.

## Done-when checks
* *Retries never double-send*: a provider that fails twice then succeeds is called three times and delivers once; a provider that **accepts the message and then times out** is asked twice and delivers once (the second call is recognised by its key); after 5 failures the row is `failed` and never retried; two workers run at once over 24 messages: every key handed out exactly once.
* *Consent enforced*: no consent gives a suppressed row and the provider is never called; consent withdrawn after queueing gives `consent_withdrawn` and no call; a Manager, staff, a customer and another organization cannot queue or record consent; people cannot queue transactional messages by hand.

## Tests
New `tests/test_notifications_churn.py` (28): churn boundaries (exactly 1.5 times is not at risk, 16 days is; median not average; 60/61 days; same-day visits; cancelled and no-show ignored; upcoming booking; inactive customers), idempotent refresh, clock cannot be set ahead by a person, branch scope and permissions of the churn list; outbox key, retry and backoff timing, lost acknowledgement, final failure, two workers, no-phone; consent and win-back end to end; review links queued by the worker and accepted by the public page, once; booking-status trigger; escalation by the worker audited as the system; one failing step does not stop the others; CLI; migration 0031 round trip with an old message. Updated pinned counts (105 tables, 115 owner permissions, permission sum) and the authz golden files.

## Results
Full backend suite: **1914 passed, 8 skipped, 0 failed** (23 min 28 s). `ruff`, `ruff format --check`, `mypy app` and the secret check are clean. Migration 0031 tested from the previous head with an old message, downgrade and upgrade again.

## Not built / not verified
* No real provider (D-020), so nothing leaves the system; real template wording and registration need the owner's provider.
* No STOP link or reply keyword (D-063). No scheduler: run the worker from the host's scheduler or with `--loop`.
* The worker never queues marketing; the S5 agent (Stage 10) will propose messages for a person to approve.
* Frontend untouched (no churn list, consent or outbox screens).
* Review-link and churn timing windows are defaults (7 days; 1.5 times; 60 days from the master prompt).

## Decisions needed from the owner
Write the marketing consent text and choose the provider and templates; confirm the 7-day review-link window; confirm the opt-out wording.
