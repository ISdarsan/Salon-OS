# Phase 11 kickoff — Retail computer vision (M07)

Date: 2026-11-22 · Status: **PROPOSAL FOR OWNER REVIEW. Nothing in this document is implemented, and nothing is decided unless it says so.** No Phase 11 code, migration or dependency exists. Implementation must not begin until the owner approves this kickoff.

Sources (all read in the repository): `architecture/IMPLEMENTATION_ROADMAP.md` (Phase 11 entry), `requirements/BUSINESS_MODULES.md` §10, `requirements/OPEN_QUESTIONS.md` (P11-01..P11-04), `architecture/TECH_STACK_RECOMMENDATION.md` §2.5, `architecture/PROPOSED_SYSTEM_ARCHITECTURE.md`, `architecture/PHASE7_DESIGN.md`, `requirements/OWNER_DECISIONS.md`.

## 0. Ambiguities found (not silently resolved)

1. **Question numbering conflicts.** The roadmap says "licence decision (Q-CV-3)" and "target agreed in Q-CV-2". `BUSINESS_MODULES.md` §10 defines Q-CV-2 as the number of SKUs/shelves, Q-CV-3 as the accuracy target, and the licence as Q-CV-8. `OPEN_QUESTIONS.md` maps P11-02 (accuracy) to Q-CV-2 and P11-03 (licence) to Q-CV-3. So the same ID means different things in different files. This document uses the **P11-xx IDs of `OPEN_QUESTIONS.md`** (the working list) and names each question in words.
2. **Questions with no P11 ID.** `BUSINESS_MODULES.md` lists Q-CV-5 (who verifies), Q-CV-6 (permission and signage), Q-CV-7 (product images and packaging cycles) and the SKU/shelf count; `OPEN_QUESTIONS.md` folds some of these into P11-01/02/04 and drops product images and packaging cycles. They are listed in section 10 so they are not lost.
3. **Roadmap placement.** The dependency view makes Phase 11 follow Phase 7 (inventory). Phases 8 to 10 are now done locally, so nothing blocks it technically; the blockers are business decisions (section 10).
4. **Roadmap status table is stale** for Phases 6 to 8 (still shows pending). Corrected in `development/PROJECT_STATUS_PHASES_1_10.md`.
5. **"Fixed cameras / existing CCTV" versus "phone first".** The roadmap says pilot with phone photos at one branch before fixed cameras; P11-01 still asks for a camera plan. The scope proposed below assumes phone photos only.

## 1. Exact objective (from the roadmap)

Verify retail shelf stock from images against inventory records: **detect, count, compare with expected stock, raise a discrepancy, and require human verification.** Roadmap deliverables: data collection, dataset labelling, licence decision, detector and SKU identification, capture UI, reconciliation and verification queue, accuracy dashboard. **Exit criterion:** measured precision and recall on real shelves meet the target the owner agrees (P11-02). Pilot with phone photos at one branch before any fixed camera.

## 2. Why it is needed

The owner wants a check that retail stock on the shelf matches the books, without a manual count. Phase 7 holds the book figure (append-only stock ledger, retail products with barcode and SKU); there is currently no independent signal against it. Stated limits that stay true: the camera sees only visible items (back-row and stacked stock is missed), similar packaging confuses detectors, light and angle matter, and it cannot measure consumables used inside services.

## 3. Scope

**Proposed in scope (for approval):**
* Phone-photo capture and upload for **one pilot branch** and a small set of shelves.
* Shelf and slot definitions linking a shelf location to retail products.
* Detection and counting of retail products with a confidence per item, producing an **expected versus detected comparison**.
* A **discrepancy queue** where a Manager or Staff member confirms, corrects or dismisses each finding.
* Verified corrections stored as labels for later training.
* An accuracy dashboard (precision, recall, false-alarm rate) read from human verdicts.
* Reference-image management for retail products.

**Explicitly excluded (from the documents or by principle):**
* **No automatic stock change by the model.** A verified discrepancy may *suggest* an adjustment that goes through the existing Phase 7 stock-adjustment flow with its own permission and audit. (Principle recorded in Phase 7: no AI or CV changes inventory.)
* No face recognition or identification of people; images that show people are to be avoided or rejected.
* No fixed or CCTV integration, no continuous video, no multi-branch roll-out in this phase.
* No consumable measurement (the camera cannot see it).
* No AI agents (Phase 12) and no churn work (Phase 13). The Inventory Agent that later consumes this output is Phase 12.
* No external customer messaging.

## 4. Dependencies on Phases 1 to 10

| Phase | What Phase 11 relies on |
|---|---|
| 1 | Decision records; the CV question list |
| 2 | Auth, branch context, forced row-level security (RLS), audit log, role and permission tables, app shell |
| 3 | `products` catalogue (retail kind, barcode, SKU), branches |
| 7 | Branch stock levels, append-only stock ledger, stock adjustments with reasons and approval limits |
| 8 | Not a dependency (none) |
| 9, 10 | Notifications (in-app) for new discrepancies; reports framework (families, exports, branch-local dates) for the accuracy dashboard |
| Role consolidation | Owner, Manager and Staff plus add-ons; new permissions slot into this model |

Infrastructure not yet present: **object storage for images** and **a model runtime** (see sections 5 and 10). There is no storage bucket, queue or GPU in the repository today.

## 5. Architecture and data flow (proposal)

1. A Staff or Manager member opens the capture screen on a phone, chooses branch and shelf, and takes or uploads one or more photos.
2. The API validates type and size, strips location and camera metadata, stores the file in **private** storage under a tenant and branch prefix, and writes a `capture` row.
3. A detection step (background worker, no request-time inference) runs the chosen detector and writes `detection` rows (class, bounding box, confidence).
4. Reconciliation compares detected counts per product with the Phase 7 branch stock level for the shelf's products and writes a `reconciliation_result` (expected, detected, difference, confidence band). It only reads stock; it never writes to the stock ledger.
5. Results outside tolerance enter the **verification queue**. A human confirms, corrects the count or dismisses; the verdict is stored with reason and user.
6. A confirmed difference can open a pre-filled stock adjustment draft in the existing Phase 7 screen; the person performing it needs the Phase 7 permission.
7. Verdicts feed the accuracy dashboard and the labelled dataset.

Open design choices: where the worker runs (same host or separate), storage product, and whether inference is local or a managed endpoint (section 10).

## 6. Possible database and API changes (not designed in detail)

New tables, each with `org_id`, `branch_id` where relevant, forced RLS and audit as for all existing tables: shelf and slot definitions, product reference images, captures, detections, reconciliation results, verification decisions, model versions, accuracy snapshots. Next migration number would be `0016`. New API groups: shelves, captures (upload and list), reconciliation results, verification queue and decisions, accuracy report, model registry (read). No change to existing tables is expected except a read link from reconciliation to `products`. These are proposals to be refined in a Phase 11 design document after approval.

## 7. Security, permissions and branch isolation

* New permissions (proposed): `cv.capture`, `cv.verify`, `cv.read`, `cv.manage_shelves`, `cv.report`. Assigned by the same data tables as other permissions; branch-scoped for Manager and Staff; Owner sees all branches.
* Branch isolation is enforced twice, as elsewhere: the service resolves permitted branches and the database RLS filters rows independently. Storage paths carry org and branch, files are never public, access is by short-lived signed URL after a permission check.
* No model output changes stock; only the existing adjustment permission does.
* Images may contain people: guidance to the user at capture, metadata stripping, retention period (decision needed), no face recognition, audit of every view and export.
* Third-party model code and weights: licence review is a gate (P11-03).
* Tests required: cross-branch and cross-tenant isolation for every new table and endpoint, a test proving the CV path cannot write the stock ledger, and permission denial tests per role.

## 8. Implementation stages (after approval)

0. **Decisions and data readiness**: answer the section 10 questions; agree the pilot branch, shelves and products.
1. **Design document and threat model**: tables, API, storage, retention, permissions; owner review.
2. **Capture and storage**: shelves, upload, private storage, RLS tests. No model yet.
3. **Dataset and labelling**: collect pilot photos with consent, label, split train and test sets; measure a baseline.
4. **Detector and reconciliation**: chosen detector, counting, expected-versus-detected, offline evaluation against the agreed target.
5. **Verification queue and accuracy dashboard**: human flow, notifications, reports.
6. **Pilot and acceptance**: run at one branch, measure precision and recall on real shelves, owner acceptance.

## 9. Testing and acceptance criteria

* Backend, RLS and security tests for every new table and endpoint (same gates as Phases 1 to 10: ruff, mypy strict, pytest with real PostgreSQL).
* Frontend unit tests, mocked browser tests and live-stack browser tests for capture and verification, desktop and mobile.
* Model evaluation on a held-out set of real shelf photos with measured precision, recall and false-alarm rate against the agreed target (P11-02). **No threshold is invented here.**
* Acceptance: the owner reproduces a capture, a discrepancy, a human verdict and the resulting accuracy figure on the pilot branch; no stock level changed without a human adjustment.

## 10. Risks, unknowns and decisions needed from the owner

| ID | Decision or unknown | Why it blocks |
|---|---|---|
| P11-01 | Camera plan (phone photos recommended for the pilot), shelves per branch, check frequency, number of retail SKUs | Sizes the dataset and the UI |
| P11-02 | Acceptable accuracy and false-alarm rate; who verifies (also asked as Q-CV-5) | Defines the exit criterion; none was provided |
| P11-03 | **Detector licence route.** Ultralytics YOLO11 is AGPL-3.0: buy a commercial licence, comply with AGPL, or use a permissively licensed detector. A cost and legal decision | Gate before any model code is added |
| P11-04 | Signage and consent for photographing shelves; image retention period | Privacy and legal |
| (no ID) | Do retail product reference images exist, and how often does packaging change (Q-CV-7)? | Dataset effort |
| (no ID) | Hosting for storage and inference (cost, region); hosted environment does not exist yet because credential rotation is postponed | Infrastructure |

Risks: occlusion and back-row stock make "detected" an under-count by design (mitigated by the human queue and by reporting confidence rather than certainty); look-alike packaging; lighting; dataset collection effort and labelling cost; licence cost; storage cost and privacy exposure of images; accuracy may not reach the target with phone photos.

## 11. Readiness and recommended first task

Phase 11 is **not ready for implementation**: P11-01 to P11-04 are unanswered, there is no storage or model infrastructure, and the owner has not approved this kickoff. It is ready for a **decision session**.

Recommended first task after approval: a short **licence and feasibility spike with no product code**: decide P11-03, then photograph a handful of real retail shelves at the pilot branch (with consent) and measure what a candidate detector can count, so the target in P11-02 is set against evidence. Then the Stage 1 design document.
