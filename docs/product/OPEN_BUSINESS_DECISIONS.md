# Open business decisions (what is blocked, and what the product does meanwhile)

Consolidated 2026-11-26 from `docs/requirements/OPEN_QUESTIONS.md` and `OWNER_DECISIONS.md` (those remain the full,
numbered source). Nothing here has been assumed in code: where a value is unknown the product leaves it unset and blocks
the affected operation, or stays neutral.

## Blocks go-live of a feature

| Decision | Blocked behaviour | Ref |
|---|---|---|
| GST registration number and **rate** per branch | The branch cannot issue invoices | P6-03 |
| Membership scope (all branches or issuing branch) and whether the fee carries GST | Membership cards cannot be issued | P6-14, P6-16 |
| Discount and refund **limits** for the front desk | A receptionist cannot approve discounts or refunds independently; managers and owners can | P6-06, P8-08 |
| Branch **time zone** | Availability reports "cannot be verified" | P4-11 |
| Stock-usage trigger (appointment completed, invoice issued, or manual) | Nothing deducts silently; confirmation stays manual | P7-01 |
| Opening stock figures and cut-off date | No stock value is seeded; imports need an explicit count date | P7-02 |
| Customer sign-in method (email or mobile OTP) | Email sign-in only; self-registration off | P5-01, P5-09 |
| Consent wording, retention and deletion rules | Mechanism only; nothing is deleted automatically | P5-03 |
| Slot length for online booking | Customers request, the salon confirms | P5-07 |

## Needed before a capability can be built

| Decision | Capability waiting | Ref |
|---|---|---|
| Notification channel (SMS, WhatsApp, email) and budget | Reminders, review requests, win-back messages: none are sent | P4-09, P9-03, P13-03 |
| Online payment gateway | None built; payments are recorded at the salon | P6-05 |
| Credit notes and corrections policy (follows the GST decision) | No credit-note entity yet | new |
| Cancellation and no-show policy, deposits | None enforced | P4-03, P5-10 |
| Churn definition (days since last visit, per service type) | Churn analytics not built | P13-01 |
| Complaint SLA and escalation chain | `due_at` is stored; no timers or alerts | P9-01 |
| Identity provider admin access for invitations, password reset, session revocation | Not built; credentials must never reach the frontend | RR-02, RR-03 |
| Shelf-vision camera plan, accuracy target, YOLO licence route | Research prototype only | P11-01..03 |
| Consent to send redacted customer text to a hosted model, AI budget | Customer data never leaves the machine (`LLM_ALLOW_CUSTOMER_DATA_EXTERNAL=false`) | P12-02 |
| Production hosting region, plan, budget, administrator | No deployment | P13-04 |
| Payroll, commission and incentive policy beyond monthly fixed salary | None invented | P8-01 |

## Added 2026-11-26
| Decision | Why it matters |
|---|---|
| Who may create a salon (organization): platform operator only (today), or self-service signup | API-level creation is deliberately absent; it implies billing, abuse and verification rules |
| Should business hours restrict online booking and appointment creation, or only inform | Today they are recorded and not enforced; staff schedules govern |
| How long an agent approval stays executable (setting `AGENT_APPROVAL_TTL_HOURS`, default 72, a safety bound) | Longer means more risk of acting on stale stock |
| Which other agent proposals should ever become executable, and under what limits | Only the reorder review executes (into a draft order); refunds and discounts need the unresolved limits first |
| Credit notes: use at all, numbering, reasons, approval limit | See `docs/engineering/CREDIT_NOTE_DESIGN.md` |

## Owner actions that are not decisions

* Rotate the Supabase database password and secret key that were exposed earlier. No hosted work proceeds until this is done.
* Rotate the Gemini key that was pasted in chat (the owner said they will).
* Confirm the role mapping: the prompt names Admin, Receptionist and Inventory manager; the product uses Owner, Manager,
  Receptionist (front desk) and Staff with permission add-ons (HR, Accountant). Confirm that no separate Inventory-manager role is wanted.
* Confirm the recommendation not to adopt LangGraph yet (see `docs/engineering/BASELINE_AUDIT.md` section 7).
