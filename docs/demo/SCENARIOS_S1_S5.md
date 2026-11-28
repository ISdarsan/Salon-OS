# Demo scripts: scenarios S1 to S5 (synthetic data only)

Before the demo (once): `python -m app.cli warmup` so the first run is not a cold model start.
Run the background worker in a second terminal: `python -m app.cli worker --loop --interval 15`.
Each scenario below is also an automated end-to-end test in `backend/tests/test_scenarios.py` (named in brackets).

For every scenario the flow is the same:
1. The worker's detector notices the fact and a **case** appears in `GET /api/v1/organizations/{org}/scenario-cases`, already holding the findings that code computed (no model involved yet).
2. A person with `agent.run` (a Manager) opens the case and presses start: `POST .../scenario-cases/{id}/start` returns **202** at once.
3. The worker runs only the relevant agents; poll `GET .../scenario-cases/{id}` to watch each step go queued, running, completed.
4. The designated agent's proposal appears under `proposals`. It changes nothing by itself.
5. The Admin approves (`POST /agent-proposals/{id}/approve`) and executes it (`.../execute`). It happens once.

| # | Setup (synthetic) | What you should see | Test |
|---|---|---|---|
| S1 shelf count below ledger | A product with 10 in the ledger and a shelf count (vision or manual) of 4 | Findings: difference 6 and the caveat that a count is evidence. Orchestrator runs Inventory and Quality. Proposal `inventory.shelf_recount`. Execute with `{"decision":"adjust","verified_quantity":"8"}`: the ledger becomes 8 (the person's number). `{"decision":"recount"}` changes nothing | `test_s1_*` |
| S2 stylist away | A stylist with approved leave and a confirmed booking that day; another stylist free | Findings list the booking and the free stylists. Scheduling then Customer Experience. Proposal `scheduling.reassign_booking`. Execute with `{"parameters":{"staff_id":"<free stylist>"}}`: booking moves, one message is queued. Naming anyone else is refused | `test_s2_*` |
| S3 low rating | A 2-star review that opened a complaint (rating 3 or below) | Findings: rating and category only (comment text never copied). Quality then Customer Experience. Proposal `cx.complaint_followup`. Execute: one follow-up message queued (refused if the customer has no phone) | `test_s3_*` |
| S4 product shortfall | Bookings in the next 7 days need 4 pieces of a product, 1 in stock | Findings: needed, on hand, shortfall. Scheduling then Inventory. Proposal `inventory.reorder_review` (existing purchasing flow, a draft order only after approval) | `test_s4_*` |
| S5 churn win-back | Customers who stopped visiting; one with marketing consent, one without | Findings show consent per customer and real open slots. Customer Experience then Scheduling. Proposal `cx.winback_offer`: a Manager cannot approve it, the Admin can. Execute: one marketing message for the consented customer only | `test_s5_*` |

Safety checks to show: a Manager of another branch sees no case; starting twice gives 409; disabling an agent makes only its step fail; removing the starter's rights before the worker runs fails the case with no proposal.

## S1 from a real photo (Stage 11)
1. Draw a zone per product on the fixed reference view: `POST .../branches/{b}/shelf-zones` (fractions 0 to 1).
2. Upload a photo (raw JPEG body): `POST .../branches/{b}/shelf-photos` returns 202 (queued). A blurry, dark or tiny photo is rejected with the reason.
3. The worker counts per zone (needs `VISION_PYTHON`, `VISION_DETECTOR_DIR`, `VISION_CHECKPOINT`); `GET .../shelf-photos/{id}` shows counts and boxes, `.../image` the private photo.
4. If a count is below the ledger, scenario S1 appears. Approve, then execute with `{"decision":"adjust","verified_quantity":"<stock>","shelf_count_seen":<units you saw>}`.
5. `GET .../shelf-vision/accuracy` shows how often people had to correct the count.
Measure the real accuracy any time with `backend/scripts/vision_eval.py` (see its docstring).
