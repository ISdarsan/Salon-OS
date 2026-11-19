# Phase 9 design — complaints and customer reviews

Status: implemented locally and verified (see `docs/development/PHASE_9_FINAL_ACCEPTANCE_REPORT.md`). Migration
`0012_complaints_reviews` is additive. Nothing was run against a hosted database.

## 1. Principles

* **A complaint and a review are different things.** A complaint is private and handled by people; a review is
  customer feedback with moderation. Neither becomes the other automatically. A person can take a review into the
  complaint workflow (`POST /reviews/{id}/complaint`); nothing is ever opened by the system.
* **T-10 is preserved.** Every customer is offered the **same** external public-review link, whatever they rated. The
  link lives in `feedback_settings` / `feedback_branch_settings` (empty until the owner decides where public reviews
  go), is returned by `GET /portal/review-link` independently of any review, and never appears inside a review response.
  Internal feedback is private inside SalonOS; this module never publishes anything outside the system.
* **Security in layers:** route guard → service check at the record's branch → row-level security (forced) → column
  grants → database triggers (state machine and field rules) → append-only history written by triggers → audit log.
* **Nothing is ever deleted** (D11): complaints, messages, reviews, responses and both history tables are retained;
  the application role has no DELETE or TRUNCATE privilege anywhere.

## 2. Owner decisions (D1–D12, approved) and how they are implemented

| # | Decision | Implementation |
|---|---|---|
| D1 | Owner and Manager assign, set priority and resolve within their branches; staff add internal notes only on complaints assigned to or involving them | `complaint.manage` / `complaint.resolve` at the branch; `complaint.note` + `complaint_involves_me(...)` for staff |
| D2 | Customers reopen a resolved complaint within 14 days; Owner/Manager at any time, audited | `feedback_settings.complaint_reopen_days` (default 14, owner-configurable 1–365); enforced in the trigger; `complaint.reopened` audit event and a history row |
| D3 | No automatic closure | There is no scheduler; RESOLVED stays until a manager closes it |
| D4 | No branch transfers; cross-branch assignment rejected | `branch_id` is immutable; the assignment trigger requires an active `staff_branch_assignments` row for the complaint's branch |
| D5 | Compensation, refunds and redo stay outside | Only free-text resolution notes; refunds use the existing Phase 6 approval flow |
| D6 | Same external review link for everyone, configurable, never rating-dependent | See §1; HTTPS-only, ≤ 500 characters, validated in the API and by a database CHECK |
| D7 | Staff see their own reviews and only complaints they are involved in; never management's internal notes or other staff's reviews | RLS: `review.read_about_me` + own staff row + PUBLISHED + not withdrawn; `complaint.read_involved` + involvement; staff read only the internal notes they wrote |
| D8 | A customer edits a review once within 24 hours (original preserved), withdraws instead of deleting; complaint messages are not editable, customers add messages | `reviews.original_rating/original_feedback` are immutable; `edit_count ≤ 1`; `withdrawn_at`; `complaint_messages` is append-only |
| D9 | Front desk or Manager logs a complaint for a walk-in customer, `submitted_via = 'staff'` | `complaint.log` at the branch |
| D10 | `due_at` stored, no escalation or breach alerts | Column + manager-only edit; no job, no notification |
| D11 | No automatic deletion; follow the privacy workflow | Nothing is deleted; privacy requests keep their existing, human-reviewed process |
| D12 | Evidence uploads deferred | No upload endpoint or storage |

### Reconciliations (documented interpretations)

* **D1 vs D7 (staff and internal notes).** Staff may add internal notes on complaints they are involved in (D1) but
  must not see *management's* internal notes (D7). Therefore internal messages are readable by `complaint.manage`
  holders, and by a staff member only for the notes **they wrote themselves**. Staff do see the customer-visible
  thread of an involved complaint.
* **Delegated Staff administration.** A delegate may grant only permissions they hold (migration 0008). The Staff role
  gained `complaint.read_involved`, `complaint.note` and `review.read_about_me`, so the Manager bundle includes
  `complaint.read_involved` and `review.read_about_me` (they add nothing a Manager cannot already see). The guard
  itself is unchanged.
* **Staff reviews.** Staff see published reviews about themselves **without the customer's name**. New reviews are
  PENDING until a moderator publishes them, so staff see nothing before moderation.

## 3. Schema (migration `0012_complaints_reviews`, nine tables, 87 in total)

| Table | Purpose |
|---|---|
| `feedback_settings` | per organization: `public_review_url`, `complaint_reopen_days` |
| `feedback_branch_settings` | per branch override of the public review link |
| `complaint_categories` | configurable; the eight defaults are seeded for existing and new organizations; never deleted, deactivated |
| `reviews` | one per appointment (`ux_reviews_appointment`); rating 1–5; `status` PENDING / PUBLISHED / HIDDEN / FLAGGED / REJECTED; `original_rating`, `original_feedback`, `edit_count`, `edited_at`, `withdrawn_at` |
| `complaints` | branch, customer, optional appointment / service / review / assigned staff, category, subject, description, `priority`, `status`, `submitted_via`, `due_at`, assignment / resolution / close / reopen stamps, `resolution_notes` |
| `complaint_messages` | append-only; `visibility` customer or internal; author and role |
| `complaint_status_history` | written only by a trigger (the application role has SELECT only) |
| `review_responses` | append-only management responses; the customer's words are never overwritten |
| `review_moderation_history` | written only by a trigger |

All tables are organization-scoped with composite tenant foreign keys, RLS enabled and **forced**. Money is not
involved. Helper functions (`SECURITY DEFINER`, fixed `search_path`): `complaint_involves_me`,
`complaint_reopen_days`, `complaint_customer_names`, `review_customer_names`, `customer_login`,
`seed_organization_feedback`; triggers: `guard_complaint`, `complaint_history`, `guard_complaint_message`,
`guard_append_only`, `guard_review`, `review_history`, `guard_review_response`.

## 4. Complaint workflow

`SUBMITTED → UNDER_REVIEW / ASSIGNED / WAITING_FOR_CUSTOMER / RESOLVED / REJECTED`, then the open states move among
`UNDER_REVIEW`, `ASSIGNED`, `IN_PROGRESS`, `WAITING_FOR_CUSTOMER`; `RESOLVED` / `REJECTED` → `CLOSED` or `REOPENED`;
`REOPENED` re-enters the open states; `CLOSED` is final. The full table is `COMPLAINT_TRANSITIONS` in the migration
and `NEXT_STATUSES` in the frontend (the screen only offers valid moves; the database decides).

* Resolving or rejecting needs `complaint.resolve` and notes (also a CHECK constraint). Closing, assigning, changing
  priority, due date or category and replying to the customer need `complaint.manage`.
* A customer may move only RESOLVED → REOPENED (inside the window) and WAITING_FOR_CUSTOMER → UNDER_REVIEW (by
  replying). A manager may reopen a RESOLVED or REJECTED complaint at any time.
* The submitted subject, description, branch, customer, appointment, service and category-at-submission fields cannot
  be updated (column grants and the trigger). A closed complaint is read-only and refuses messages.
* Every status change inserts a history row (actor, from, to, reason) from the trigger and an audit event from the
  service. The reason comes from the transaction-local setting `app.reason`.

## 5. Review workflow

* Created by the customer for a **COMPLETED** appointment of their own; the trigger sets the branch and the staff
  member from the appointment, forces `PENDING`, and copies the original rating and text.
* One edit within 24 hours (rating and/or text), or withdrawal; both are audited. A moderator changes only the status:
  `PENDING → PUBLISHED / HIDDEN / FLAGGED / REJECTED`, `PUBLISHED → HIDDEN / FLAGGED / REJECTED`,
  `HIDDEN → PUBLISHED / FLAGGED / REJECTED`, `FLAGGED → PUBLISHED / HIDDEN / REJECTED`, `REJECTED → PENDING`; hiding,
  flagging or rejecting needs a reason. Moderation never alters the customer's rating or text.
* A rating of 3 or lower notifies the managers of the branch (and is filterable); a person may open a complaint from it.

## 6. Permissions (16 new, none removed)

| Permission | Owner | Manager | Front desk | Staff | Customer |
|---|---|---|---|---|---|
| `complaint.submit`, `complaint.read_own` | ✔ | | | | ✔ |
| `complaint.log` | ✔ | ✔ | ✔ | | |
| `complaint.read` | ✔ | ✔ | ✔ | | |
| `complaint.read_involved` | ✔ | ✔ | | ✔ | |
| `complaint.manage`, `complaint.resolve` | ✔ | ✔ | | | |
| `complaint.note` | ✔ | ✔ | | ✔ | |
| `complaint.category.manage`, `feedback.configure` | ✔ | | | | |
| `review.submit`, `review.read_own` | ✔ | | | | ✔ |
| `review.read`, `review.moderate`, `review.respond` | ✔ | ✔ | | | |
| `review.read_about_me` | ✔ | ✔ | | ✔ | |

The Owner holds every permission (the role design gives the Owner all rights); an Owner without a customer record of
their own cannot submit or edit reviews or complaints. Legacy Accountant and Receptionist roles are unchanged.

## 7. API (all under `/api/v1/organizations/{organization_id}`)

Customer: `GET /portal/complaint-categories`, `POST|GET /portal/complaints`, `GET /portal/complaints/{id}`,
`POST /portal/complaints/{id}/messages`, `POST /portal/complaints/{id}/reopen`, `GET /portal/reviews/eligible`,
`GET /portal/review-link`, `GET|POST /portal/reviews`, `PATCH /portal/reviews/{id}`,
`POST /portal/reviews/{id}/withdraw`.

Management and staff: `GET|POST /complaint-categories`, `PATCH /complaint-categories/{id}`, `GET /complaints`
(filters: branch, status, priority, category, assignee, unassigned, overdue, search, date range; paginated),
`GET /complaints/summary`, `POST /complaints`, `GET|PATCH /complaints/{id}`, `POST /complaints/{id}/assign`,
`POST /complaints/{id}/status`, `POST /complaints/{id}/messages`, `GET /reviews` (filters: branch, rating range,
service, staff, status, low ratings, text, dates), `GET /reviews/{id}`, `POST /reviews/{id}/moderate`,
`POST /reviews/{id}/responses`, `POST /reviews/{id}/complaint`, `GET|PUT /feedback-settings`,
`PUT /feedback-settings/branches/{branch_id}`.

Requests reject unknown fields (a client cannot send `organization_id`, a status or a moderation state). A record the
caller may not see answers 404, never revealing that it exists.

## 8. Notifications (existing in-app mechanism, no new provider)

`complaint_submitted` and `complaint_message` (managers, and the assigned staff member for customer replies),
`complaint_assigned` (assigned staff), `complaint_status`, `complaint_info_requested`, `complaint_resolved` and
`complaint_message` (the customer), `review_submitted` (managers with `review.read` at the branch),
`review_responded` (the customer). Titles are generic: **no notification contains complaint or review text.**
Moderation notifies nobody. One notification is created per recipient per event; the actor is never notified.

## 9. Audit

`complaint.submitted|assigned|updated|status_changed|reopened|message_added`, `review.submitted|edited|withdrawn|
moderated|responded`, `complaint_category.created|updated`, `feedback.settings_updated|branch_link_updated`. Metadata
holds ids, states and ratings only, never free text.

## 10. Frontend

Customer: `/customer/feedback` (Reviews and Complaints sections: visits to rate, my reviews with edit-once and
withdraw, the public link, submit complaint, conversation, reply, reopen). Management and staff: `/complaints`
(summary, filters, list, detail sheet with conversation, assignment, priority, status moves, history, log a
complaint), `/reviews` (filters, detail sheet with moderation, responses, history, open a complaint),
`/feedback/settings` (Owner: public link, branch links, reopen window, categories). Strings are in
`en.feedback.ts`; navigation follows permissions (the server still enforces everything).

## 11. Known limitations (see the acceptance report)

No SLA timers or escalation (D10), no evidence upload (D12), no compensation or refund in this module (D5), no
public page or automatic publishing (D6), staff see published reviews only after a moderator publishes them, English
strings only, report/analytics for complaints and reviews belong to Phase 10.
