# Stage 5: Usage and inventory

Branch `stage-05-usage-inventory` (from `stage-04-public-booking`). Local only, not pushed. Hosted database untouched (D-017). Synthetic data only (D-022).

## What was built (master prompt 3.3, 2.1, F9)
* **Who may enter usage (D-047).** Admin and Manager as before; Accountant by Admin switch (off by default); **Staff for their own appointments only** through the new permission `inventory.consume.own`. The rule is enforced in the service and again by row-level security (`is_own_consumption`), so a direct database write for someone else's appointment is refused.
* **Default tolerance 20 percent (D-048).** When the Admin has set no tolerance, usage above the standard plus 20 percent is flagged. Stock is still taken, never blocked.
* **Manager review queue (D-049).** Flagged usage gets `review_status = pending`. `GET /consumption/review-queue`, `POST /consumption/{id}/review` (permission `inventory.consume.review`, note required, once, audited, no stock effect).
* **Migration 0026.** Two permissions, four review columns plus constraints and a partial index, `is_own_consumption`, adjusted policies on `service_consumptions`, `service_consumption_lines` and `stock_movements`, column grants for the review columns. Tested from empty to head, from 0025, and downgrade/upgrade.
* **Already in place and re-checked by existing tests:** negative stock allowed and flagged, retail sale stock posting exactly once under every setting including concurrent manual postings, pending list of completed services without confirmed usage, reversal by compensating rows.

## Tests
New `tests/test_usage_review.py` (9): staff own vs other appointment (API and database), Accountant switch off/on/off, default 20 percent boundary (29 g fine, 31 g flagged for a 25 g standard), Admin-changed tolerance, review once/denied roles/409 for usage that needed none/audit row/stock unchanged, **ledger 600 -> 150 used -> 450 -> reversal -> 600 with rows opening 600, consumption -150, reversal +150 and sum 600**, pending list, migration round trip.

Tests changed because they encoded an old rule: `test_phase7_rls` (owner now has 14 inventory permissions; staff hold exactly `inventory.consume.own`), `test_schema_constraints` (109 owner permissions), authz registry (two route guards widened, two routes added, matrix diff = the new permissions only).

## Results
Full backend suite: **1829 passed, 8 skipped, 1 failed** (21 min 46 s). The one failure was `test_phase7_migration` pinning the permission count (113 instead of 111: the two new permissions); the pin was updated and that test then passed on its own. The full suite was not re-run after that one-line test change. `ruff check`, `ruff format --check`, `mypy app`, `scripts/check_secrets.py` clean.

## Not built / not verified
* **Reorder approval limit (D-050).** No Admin limit exists and none may be invented; open.
* Retail stock-posting rule and tolerance are still decided by the Admin in settings; only the tolerance now has a default (stated in the master prompt).
* Frontend untouched (review queue screen is Stage 13).
* Review queue is per page filtered by branch permission; counts for a Manager of one branch are exact only when the page holds their rows (organization-wide Admin sees the whole queue).

## Decisions needed from the owner
* The reorder limit (D-050).
