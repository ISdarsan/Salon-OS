# Owner Decisions & Decision Register

**Purpose:** one place that separates what is *settled* from what is *ours to decide* from what is *genuinely open*.
**Rule:** nothing is marked ESTABLISHED unless it is traceable to the project brief, the infographic, or another provided asset. Owner conversations held outside this repository are **not visible to the documentation**; where the team says a topic was discussed but no answer is recorded here, it is marked **UNRECORDED** and the team should paste the answer into §C (no new questionnaire is needed).

| Status | Meaning |
|---|---|
| **ESTABLISHED** | Stated in the project brief, infographic or assets (source cited) |
| **TEAM** | Technical/design decision the development team can make; owner needs no input (may be revisited) |
| **UNRECORDED** | Business topic reported as discussed, but no answer exists in the project materials — team to record answer |
| **OPEN** | Genuinely unresolved business decision → `OPEN_QUESTIONS.md`, organised by phase |

---

## A. Established requirements (traceable)

| ID | Decision / requirement | Source |
|---|---|---|
| E-01 | One platform for one owner managing multiple branches; owner can switch branches and see consolidated and branch-wise reports | Brief; infographic |
| E-02 | Branch managers access only authorised branches; branch-level data isolation | Brief; infographic |
| E-03 | Roles: Owner/Super Admin, Branch Admin/Manager, Accountant, Staff, Customer | Brief |
| E-04 | Customers (eventually) register, browse services, book, view history; staff manage bookings, attendance, leave, usage entry | Brief; infographic |
| E-05 | Module scope and client-supplied order M01–M12; per-module cycle ending in **approve & freeze** | Infographic |
| E-06 | Inventory is consumed per service (600 ml − 150 ml = 450 ml) via service–product mapping | Brief; infographic |
| E-07 | Retail CV: detected counts are compared with records; **discrepancies require human verification** | Brief; infographic |
| E-08 | Payroll: advances, deductions and monthly salary must be **traceable** | Brief |
| E-09 | Complaints tracked to resolution; feedback/review requests must follow **fair review practices** | Brief |
| E-10 | AI: Inventory, Scheduling, Quality, Customer Experience agents coordinated by an Orchestrator; churn prediction | Brief; infographic |
| E-11 | Stack proposed: React/TS/Vite/Tailwind/shadcn · Python/FastAPI/SQLAlchemy · Supabase · Gemini/LangChain/LangGraph · YOLO11/OpenCV · GitHub/Docker | Brief |
| E-12 | Scheduling includes an **approval step** (System + Staff) between booking request and execution | Infographic |
| E-13 | Menu pricing has **Regular and Member** prices, hair-length tiers, and "taxes applicable" | Menu cards |
| E-14 | Service→product quantities exist partly as grams, partly as kits, partly "DEPENDS"; mapping differs per branch | Mapping workbook |
| E-15 | Current stock is tracked manually in Excel per branch/month, with mixed units and negative balances | `NATURALS.xlsx` |
| E-16 | **Adoor** and **Attingal** are branches (consistent in all sources) | Workbooks; infographic |

## B. Technical decisions the team can make (no owner input needed)

| ID | Decision | Rationale | Replaces former question |
|---|---|---|---|
| T-01 | Tenant = **Organization**; Branch = authorisation boundary; `organization_id` on all business rows | Brief/infographic already call for a multi-tenant database; costs little now, expensive to retrofit. Whether *other* businesses are ever onboarded is a commercial matter that does not change the foundation | Q-GEN-4 |
| T-02 | **Branches are data, not code.** No hard-coded branch names; third branch name is seed data only | Removes the Varkala/Trivandrum conflict from the critical path | (Q-BR-1 for foundation) |
| T-03 | Customer profile is **organization-scoped** with per-branch visits | Single-owner business; per-branch silos would duplicate customers. Reversible by policy because the data model keeps branch on every visit | Q-CUS-1 |
| T-04 | Roles are **permission bundles** assigned per branch via memberships; roles can be added/edited without code change | Makes Receptionist/Accountant-scope outcomes a configuration choice | Q-ROLE-4, Q-BR-4 |
| T-05 | Authorisation data lives in our tables, not JWT metadata; all client access via FastAPI; RLS with restricted DB role per request | Security (see architecture) | — |
| T-06 | **Alembic** owns the schema; RLS in versioned SQL; RLS isolation tests in CI | Maintainability/security | — |
| T-07 | **i18n-ready from day one**, English as first locale. Malayalam content scope is a Phase 4/5 business matter | Retrofit is costly; translation is cheap later | part of Q-GEN-3 |
| T-08 | UI uses **neutral design tokens** (themeable); the infographic's violet palette may serve as a provisional SalonOS identity. **No Naturals logos/marks in the app** until rights are confirmed | Avoids trademark risk and rework | part of Q-UX-1 |
| T-09 | Auth provider abstraction: staff/owner/accountant by email (+MFA for privileged); customer method decided in Phase 5 | Supabase supports email and phone; SMS has per-message cost | part of Q-CUS-2 |
| T-10 | **Feedback mechanism:** collect internal feedback from **every** customer; offer the **same public review link to every** customer; notify management of low ratings and feed them into the complaint workflow | The brief mandates fair review practices; this design satisfies it. The infographic's "≤3 → Admin, ≥4 → Google" rule is superseded by E-09 where they conflict. Owner is informed, but the constraint is already set | Q-CX-1 |
| T-11 | Inventory is an **append-only ledger**; base units (ml/g/piece/kit) with enforced conversions; **negative stock allowed but flagged** (configurable) | The existing books already contain negatives; hard-blocking would stop service | part of Q-INV-4 |
| T-12 | Mapping model supports: fixed quantity, length-dependent quantity, kit, brand-line choice, min/max ranges, "actual to be entered", per-branch override, effective dates | Directly mirrors the workbook patterns (E-14) | — |
| T-13 | Stock aggregate per product per branch first; schema allows opened-container tracking later | Matches current Excel practice; avoids over-engineering | part of Q-INV-1 |
| T-14 | AI agents **recommend/draft only**; no autonomous financial, payroll, refund, stock or personnel action; CV never writes stock directly | Brief (human verification) + capstone safety guidance | Q-AI-1 default |
| T-15 | Privacy baseline: consent records, data minimisation, PII redaction before external LLM calls, private storage, audit log, no facial recognition. Legal wording/retention periods remain a business/legal item (Phase 5) | Engineering baseline independent of exact legal text | part of Q-LEG-1 |
| T-16 | Money as exact decimals; invoices immutable (credit/debit notes); idempotent write endpoints; UTC storage + branch timezone | Correctness | — |
| T-17 | Modular monolith, PWA (mobile-first), monorepo, CI, Docker; background-job tooling chosen when first needed (Phase 4) | See tech stack doc | — |
| T-18 | Dev Supabase project holds **synthetic data only**; production project created in the chosen region before real data | Region cannot be changed after creation | part of Q-HOST-1 |
| T-19 | **Mapping resolution rules:** only approved lines in their date window; each component resolved independently; most specific wins (branch+variant > branch > organization+variant > organization); an `excluded` line removes an inherited component | Needed for per-branch overrides and length-dependent amounts; see `architecture/PHASE3_DESIGN.md` | — |
| T-20 | **Draft → approve:** manual and imported mapping lines start as drafts; a person approves (audited); approval needs an active product/group and no overlap | Phase 3 exit criterion (owner approves line by line) | — |
| T-21 | **Approved mapping lines are immutable** except end-dating/notes; changes are new lines from a later date | Traceable history | — |
| T-22 | A service can be **active only when every live variant has a regular price**; unknown prices are never defaulted to 0 | Data completeness | P3-04 |
| T-23 | Non-managers and customers see **only active** catalogue/product/mapping rows (RLS) | Drafts must not leak | — |
| T-24 | **Branch-level management is configuration:** by default only owners manage prices and mapping; granting `catalogue.manage`/`mapping.manage` to a branch-scoped role enables branch overrides with no code change | Owner has not said whether managers may set prices | P3-03 |
| T-25 | Staff privacy: branch roles see only staff assigned to their branch; phone/email only for organization-wide staff managers; never in audit metadata | Privacy by default | — |
| T-26 | Units `g`/`ml`/`piece`/`kit`; quantities in the product's own unit, no conversion; group members share a unit | Prevents silent unit errors | P3-07 |
| T-27 | **Imports are CSV, draft-only, dry-run by default, all-or-nothing on commit**; unreadable cells are errors, never guesses | Owner reviews; no invented data | P3-04, P3-06, P3-07 |

## B2. Phase 4 — scheduling and workforce

### Confirmed by the owner (recorded from the Phase 4 approval message; source documents for these conversations are not in the repository)
| ID | Decision | Effect in the system |
|---|---|---|
| C-01 | Booking confirmation is done by a **receptionist or authorized manager** | `appointment.confirm`; customer requests stay PENDING |
| C-02 | **Customers can choose their preferred stylist** | `requested_staff_id`, kept on record even if another stylist is assigned |
| C-03 | **Staff working schedules must be configurable** | schedules/breaks/overrides tables; nothing seeded |
| C-04 | **Service durations are not yet confirmed** | durations stay NULL; no end time is assumed (P3-05 still open) |
| C-05 | Attendance will **eventually be location-based at the branch** | prepared in the data model only |
| C-06 | **GPS/geofence enforcement is postponed** to a later enhancement | not requested, accepted, stored or claimed |
| C-07 | **Leave requests need an approval workflow** | PENDING → APPROVED/REJECTED/CANCELLED, audited |

### Team decisions for Phase 4 (revisable)
| ID | Decision | Why | Open question |
|---|---|---|---|
| T-28 | **Receptionist is a role defined as data** (branch- or organization-scoped) with the front-desk permission bundle; owners can edit it | The owner named receptionists as confirmers; T-04 already makes roles configurable | P6-01 (does a separate front-desk role bill?) |
| T-29 | **Walk-ins need no customer account**; a lightweight `customers` record (name, optional phone) is enough | Instruction for this phase; accounts belong to Phase 5 | P4-06 |
| T-30 | A booking made by a customer is **always PENDING and unassigned**; staff-made bookings are PENDING unless the creator may confirm and asks to | E-12 (approval step) and C-01 | P4-02 |
| T-31 | **Statuses** PENDING, CONFIRMED, IN_PROGRESS, COMPLETED, CANCELLED, NO_SHOW; the last three are final; history is append-only | Auditable, no silent reversal | P4-03 |
| T-32 | **Unknown duration ⇒ no end time**, flagged for manual scheduling; staff may enter an end time themselves | Never invent a duration | P3-05 |
| T-33 | **Missing schedule or branch time zone ⇒ availability "unverified"**, booking still allowed; verified conflicts and approved leave block (leave is never overridable; schedule reasons are overridable by people who may assign) | Honest about unknowns without blocking the front desk | P4-08 |
| T-34 | A stylist is never double-booked across branches; cancelled and no-show bookings free the slot | Basic correctness | P4-14 |
| T-35 | Attendance records presence **claims**, not proof; LATE/HALF_DAY only set by a person with a reason; no thresholds | C-05/C-06 and "do not invent thresholds" | P4-07, P4-08 |
| T-36 | Corrections are append-only with before/after and a mandatory reason | Traceability (E-08 spirit) | — |
| T-37 | **Leave types are owner-defined; no entitlements or balances** | Policy unknown | P4-08 |
| T-38 | **Notifications are in-app only**; external channels need a provider decision and approval | Nothing external is configured | P4-09 |
| T-39 | Internal notes are staff-only (separate table); customers never see them or booking history | Privacy | — |
| T-40 | The branch **time zone is a branch setting** (IANA), set by the owner; scheduling shows branch-local time | Correct local times; the value is the owner's to confirm | P4-11 |

## B3. Phase 5 — customer portal

None of P5-01…P5-06 is answered anywhere in the project materials (U-06, U-07, U-08 remain UNRECORDED). The portal is therefore built **policy-neutral**; these team decisions only keep it safe and are revisable.

| ID | Decision | Why | Open question |
|---|---|---|---|
| T-41 | Customers sign in with the **existing e-mail sign-in**; no OTP/SMS provider is built or activated | Provider and per-SMS cost are an owner decision | P5-01 |
| T-42 | **Self-registration is off** until an owner enables it; joining needs the salon code and grants only the `customer` role | No uninvited sign-ups | P5-01 |
| T-43 | An account is attached to an existing customer record **only after a person reviews a link request**; an e-mail match is a hint, never proof | Prevents claiming someone else's history | P5-05 |
| T-44 | The portal uses neutral styling and the organization's own name; **no Naturals marks or other third-party assets** | Permission not recorded | P5-02 |
| T-45 | Consent texts are **owner-authored and versioned**; the system contains **no legal wording**, retention period or deletion rule; deletion requests are reviewed by a person and approving one deletes nothing | Policy unresolved | P5-03 |
| T-46 | **No health, allergy, skin, hair or patch-test data** is collected or shown | Visibility rules unresolved | P5-04 |
| T-47 | Customers see **verified time slots only**; with no slot length, unknown duration, no schedule or no branch time zone they ask for a time and the salon confirms. Slots are re-validated on submit | Never invent availability | P3-05, P4-11 |
| T-48 | Customers do **not** see member prices, stylist skills or designations; web only | Membership rules and public-display approval unresolved | P6-04, P5-06 |

## B4. Phase 6 — billing, payments and membership

Confirmed by the owner in the Phase 6 brief (recorded here as decisions; the brief is the source).

| ID | Decision | Implementation |
|---|---|---|
| C-08 | The **receptionist handles billing and payment collection** (answers U-04 / P6-01) | receptionist role bundle (data) carries `invoice.create`, `payment.record`, `invoice.read`, `membership.issue` |
| C-09 | The **accountant sees assigned branches only** (answers U-05 / P6-02) | branch-scoped accountant memberships; `invoice.read`, `report.financial`, `cash.reconcile`; no create/pay/refund rights |
| C-10 | **Membership card fee is ₹100; lifetime, no expiry; tied to a customer** | `billing_settings.membership_fee` default `100.00`; `membership_cards` has no expiry column; one active card per customer |
| C-11 | **Regular and member prices** are supported | variant/branch-override prices; member price applied automatically with an active card |
| C-12 | Payment methods are **cash, UPI and card**, including split payments | `payments` ledger; "Gpay" on the paper forms is UPI |
| C-13 | The **receptionist may give discounts and approve refunds**; staff, reason, amount and time are recorded; **no limits are set**; the system must allow limits and escalation later | rights granted; `discount_limit_percent` / `refund_limit_amount` settings (unset) with `discount.override` / `refund.override` escalation |
| C-14 | **GST Option A, explicitly selected by the owner (2026-11-17): the menu price is the final customer-payable price and already includes GST. Do not add GST on top.** Example: menu price ₹1,000, customer pays ₹1,000, GST is included within the ₹1,000. Each branch has its own GST registration; GST is never typed per bill | per-branch `branch_tax_settings`; tax is extracted from the price; a payment above the price (₹1,120) is refused; regression test `test_a_menu_price_of_1000_is_the_final_price_and_gst_is_not_added_on_top` |
| C-15 | **The exact GST rate(s) and branch registration numbers are still deferred (configurable, never invented)** | nothing seeded; a branch without a rate (or, when the rate is above 0, without a registration number) cannot issue invoices |
| C-16 | **The photographed salon bill / job card is the authoritative reference for the invoice PDF, and the owner confirms the contents shown in it are required** (2026-11-17): Serial No., Date, Full Name, Customer Status, Contact Details, Service Requested, Technician Assigned; the table Sl. No, Service, Provider, ST, ET, Cash, GPay, Card, Sale; Service Total, Sales Total, Client Feedback, Client Source, Product Purchased | `INVOICE_REFERENCE.md` (field-by-field), `invoice_pdf.py`, product-sale lines, `client_feedback` / `client_source` on the invoice |
| C-17 | **Skin sensitivity / rashes and recent surgeries / medical conditions on the form are sensitive health data.** They are **not** part of ordinary invoice records; they need a separate feature with explicit owner approval, consent, restricted permissions and privacy controls | not built; the API rejects such fields (test); question P6-20 |

Team decisions made so billing is safe to operate (revisable; each has an open question).

| ID | Decision | Why | Open question |
|---|---|---|---|
| T-49 | A member price of **NA** (or missing) is **never decided silently**: the receptionist must confirm charging the regular price (recorded on the line) or type an amount | The meaning of NA is unknown | P6-10 |
| T-50 | An **"onwards" or unpublished price** needs a typed final amount and a note; it never defaults to 0 | How final prices are set is unknown | P6-11 |
| T-51 | **Partial payment / unpaid balance is off** until an owner enables it; otherwise payments must equal the total | Credit policy not stated | P6-13 |
| T-52 | Discount/refund **limits are empty**; going over a configured limit needs a manager-level right | Limits not stated | P6-06 |
| T-53 | Invoice numbers are `{branch code}-{6-digit counter}` per branch, gap-free for issued invoices | Format not stated | P6-07 |
| T-54 | An issued invoice is **immutable**; corrections are refund ledger rows, cancellation is allowed only when the net received amount is zero | Auditable money | — |
| T-55 | ~~Membership is valid at every branch~~ **WITHDRAWN (2026-11-17).** Where a card is valid is now an **owner setting** (`billing_settings.membership_branch_scope`: `all_branches` or `issuing_branch`). It is **unset by default and membership cards cannot be issued until the owner chooses.** Changing it later affects how existing cards are honoured | The earlier assumption was not owner-confirmed | P6-14 |
| T-56 | Receptionists are **not** given invoice cancellation, price override, limit override, GST configuration, the daily collection report or the cash count | Not confirmed; the role is data and can be changed | P6-06, P6-15 |
| T-57 | The invoice PDF follows the **owner-confirmed job card** (C-16). The Naturals logo and slogan stay **out** until branding permission is confirmed; the header shows the branch's own legal name. The PDF adds what a GST invoice needs (seller block, GST included, discount reason, balance due) and the *Amount* column. The previous "provisional" status is **lifted** | The owner confirmed the reference; branding permission is not given | P6-12 (only the margin note "GR:" remains open) |
| T-58 | Payment references must never hold a **card number** (rejected at the API) | Minimise payment data | — |
| T-59 | A branch that **charges GST (rate above 0) must also have a GST registration number** configured before it can issue an invoice (`gst_registration_missing`). A deliberately zero rate does not need one | An invoice charging GST without the seller's registration number would be incomplete. This is a safeguard, not an owner decision; revisable | P6-03 |
| T-60 | **GST on the membership fee is an owner setting** (`billing_settings.membership_fee_tax`: `taxable` = included in the fee at the branch rate, or `not_applied`). It is **unset by default and cards cannot be issued until the owner chooses.** With `not_applied` the invoice is stored with treatment `not_applied`, rate 0, tax 0, and the PDF says "GST not applied to this item"; with `taxable` it is taxed exactly like a service line and needs the branch rate and registration number | Service tax and membership-fee tax are separate questions; neither is known | P6-16 |
| T-61 | Where a card is **not valid** at a branch (scope `issuing_branch`), the customer is billed the regular price there and the POS says so; a second card is still refused (one active card per customer) | Keeps the one-card rule independent of scope | P6-14 |
| T-63 | **Product sales are lines on the same invoice** (`product` lines, price basis `sale`): the receptionist types name, quantity and the GST-inclusive price charged, optionally linking an active **retail** product. No discounts or stylist on product lines in this version; sales-only bills are allowed. Products have no price list until Phase 7 | The form has a Sale column and Sales Total, but no product prices exist yet | P6-21 |
| T-64 | **Client Feedback and Client Source are optional free-text fields on the invoice** (1,000 and 120 characters), stored with the invoice and immutable once issued; the POS says not to enter health information | They are on the form; their intended use is unknown | P6-21 |
| T-62 | The **rupee sign** is printed with an embedded DejaVu Sans font (bundled in `backend/app/assets/fonts`, Bitstream Vera licence) | Standard PDF fonts have no ₹ | — |

## B5. Phase 7 — inventory

**No new owner answers were recorded for Phase 7**: P7-01…P7-15 are open (OPEN_QUESTIONS). The entries below are **team decisions** made so inventory is safe and neutral; each is revisable and none states a business fact.

| ID | Decision | Why | Open question |
|---|---|---|---|
| T-65 | Inventory permissions are 12 granular rights: owner all; branch manager all except `configure`, `supplier.manage`, `import.approve`; accountant `read` + `report` (assigned branches); receptionist, staff and customer none | Least privilege; roles are data | P7-15 |
| T-66 | Stock is an **append-only ledger** with a trigger-maintained aggregate; corrections are reversals/adjustments; negative stock is allowed and **flagged**, never blocked | Matches the approved ledger decision; the source sheets contain many negatives | P7-02 |
| T-67 | **Usage is a human confirmation**, never a silent deduction; the trigger only configures the queue; recommended default `appointment_completed` while unset | P7-01 is unresolved | P7-01 |
| T-68 | **Retail posting follows an owner setting**; unset = no automatic posting; a failure to post never blocks a sale and is audited; cancelling a posted sale reverses it | Avoid inventing a stock policy; billing must keep working | P7-13 |
| T-69 | A quantity needs an explicit unit that fits the product; kg/l are the only conversions; > 3 decimals, fractional pieces and (until decided) fractional kits are refused | "Never mix g, ml, pieces, kits" | P7-06 |
| T-70 | A stock sheet is **never imported blindly**: ambiguous rows are excluded and reported; the unit must be mapped or explicitly confirmed; approval needs a count date; products are matched, never created | The workbooks have negatives, notes, repeats and no units | P7-02 |
| T-71 | Transfers: stock leaves on dispatch, arrives only on confirmed receipt; a shortfall is flagged and left for a person | Paired movements preserve the total | P7-05 |
| T-72 | Expiry is per batch; expired stock is flagged and never assumed usable; the alert period is an owner setting; using the earliest expiry first is a recommendation | Existing records contain expired products | P7-05 |
| T-73 | Purchasing never changes stock or creates payments/expenses; only a confirmed receipt raises stock; over-receipt is allowed but flagged | Phase 8 owns expenses | P7-04 |
| T-74 | The product master is reused; inventory facts (category, expiry tracking, supplier, optional retail price) live in a 1:1 profile table | No duplicate product entity | — |

## C. Reported as discussed — answer not in project materials (team to record)

Fill the **Recorded answer** column from your owner discussions. Leave blank if unknown; do not guess. Anything still blank moves to OPEN (see `OPEN_QUESTIONS.md`, which already lists these by the phase that needs them).

| ID | Topic | Recorded answer | Needed by |
|---|---|---|---|
| U-01 | Final third branch (Varkala vs Trivandrum) and any further branches | | Phase 3 |
| U-02 | Naturals franchise: are all branches under it; restrictions on pricing, products, branding, **software** | | Phase 3 |
| U-03 | Language: English only or also Malayalam (staff and/or customer) | | Phase 4 |
| U-04 | Who bills/takes payment today; Receptionist/front-desk role needed | Receptionist bills and collects (stated in the Phase 6 brief, C-08) | Phase 6 |
| U-05 | Accountant: all branches or assigned only | Assigned branches only (stated in the Phase 6 brief, C-09) | Phase 6 |
| U-06 | Customer login: mobile OTP or email | | Phase 5 |
| U-07 | Branding: Naturals, own, or SalonOS identity; logo/design references provided | | Phase 5 |
| U-08 | Privacy/consent/data-storage requirements the owner wants | | Phase 5 |
| U-09 | Expected timeline and who reviews/approves each module | | Programme (non-blocking) |
| U-10 | Whether SalonOS is to serve other independent salon businesses (commercial intent) | | Does not block (T-01) |

## D. Old question IDs → disposition

Documents written in Phase 1 reference earlier IDs. They map as follows.

| Old IDs | Disposition |
|---|---|
| Q-GEN-4, Q-CUS-1, Q-ROLE-4, Q-BR-4, Q-ROLE-5, Q-GEN-1 | Team decision (T-01, T-03, T-04) / team-internal |
| Q-CX-1 | Mechanism decided (T-10); remaining CX items are Phase 9 |
| Q-AI-1, Q-INV-1 (default), Q-INV-4 (default) | Team default (T-14, T-13, T-11); owner may override |
| Q-BR-1, Q-BIZ-1, Q-GEN-3, Q-CUS-2, Q-ROLE-1, Q-ROLE-2, Q-UX-1, Q-LEG-1, Q-GEN-2 | Section C (UNRECORDED) and open items by phase |
| Q-HOST-1, Q-HOST-2 | Team (T-18); production region/budget owner item before go-live |
| All other Phase 1 IDs | Re-issued, de-duplicated, by phase in `OPEN_QUESTIONS.md` (column "Old ID") |
| T-75 | **Complaint authority (D1):** the Owner and the Manager of a branch assign, set priority and resolve complaints at that branch; staff add internal notes only on complaints assigned to or involving them | Matrix in `USER_ROLES_AND_PERMISSIONS.md` | P9-01 |
| T-76 | **Reopening (D2):** a customer may reopen a resolved complaint within 14 days (owner-configurable); Owner/Manager at any time, audited | Fairness to the customer; bounded for staff | P9-01 |
| T-77 | **No automatic closure (D3)**, **no branch transfers (D4)**; cross-branch assignment is rejected | Predictable ownership | — |
| T-78 | **Compensation, refunds and redo (D5)** stay in the existing approval workflows; the complaint module records only the outcome in words | Single place for money decisions | P9-01 |
| T-79 | **Public review link (D6, T-10 preserved):** every customer is offered the same external link whatever their internal rating; internal feedback stays private; the destination is configurable and empty until the provider is decided | Fair review practices (E-09) | P9-03 |
| T-80 | **Staff visibility (D7):** staff see their own published reviews (without the customer's name) and only complaints they are involved in; never management's internal notes or other staff's reviews | Fairness and confidentiality | — |
| T-81 | **Customer edits (D8):** a review can be edited once within 24 hours with the original preserved, and withdrawn but never deleted; complaint messages cannot be edited, customers may add messages | Integrity of the record | — |
| T-82 | **Walk-ins (D9):** Front desk or Manager may log a complaint for a customer who is not signed in (`submitted_via = 'staff'`) | Q-CX-7 | — |
| T-83 | **SLA (D10):** an optional `due_at` is stored; no automatic escalation or breach alerts yet | Policy not provided | P9-01 |
| T-84 | **Retention (D11):** nothing is deleted automatically; the privacy workflow applies | T-45 | P5-03 |
| T-85 | **Evidence uploads (D12)** are deferred | Needs consent and storage design | P9-05 |
| T-86 | Complaints and reviews are **separate concepts**: a private complaint never becomes a review, a low rating never gates the public link, and only a person may take a review into the complaint workflow | Brief E-09, T-10 | — |
| T-87 | **Phase 10 financial definitions (D1–D4, D6–D9):** headline revenue is net billed ex-GST; GST-inclusive billed and collected shown beside it; a refund reverses revenue (GST apportioned pro rata per refund row, labelled an estimate); cancelled invoices are excluded from billed in every period and reported by cancellation date; the margin is "Operating margin (management estimate)" with a mandatory completeness panel; no overhead allocation; operating costs are APPROVED and PAID expenses (SUBMITTED shown apart); payroll accrues from FINALIZED, PARTIALLY_PAID and PAID runs at line level (gross - unpaid deduction + adjustments) and cash is shown separately; stock is valued at the weighted average cost of costed receipts | Brief; verification in `PHASE10_DESIGN.md` §2 | P10-01 |
| T-88 | **Phase 10 expense safeguards (D8, D10, Q5):** warn when APPROVED or PAID amounts exist in "Product Purchases" or "Salon Supplies"; never silently exclude or reclassify | Avoids silent double counting | — |
| T-89 | **Phase 10 payroll (Q1, Q6):** a payroll adjustment belongs to the period of its run; legacy runs are labelled exactly "Legacy settled", undated and never a dated cash transaction | Payroll accuracy | — |
| T-90 | **Phase 10 staff reporting (D11–D14, D23):** revenue attribution only from `invoice_lines.staff_id` (ex-GST, billed; unassigned kept apart); no leaderboard, ranking or score; management sees all non-withdrawn, non-rejected reviews, staff see their own published ones (labelled); staff do not see their own attributed revenue; ratings suppressed below five reviews; complaints involving staff are management-only | Fairness and confidentiality | — |
| T-91 | **Phase 10 operational rules (D15–D21):** 90-day retention, new customer = first completed visit, recent periods marked incomplete; past unresolved appointments are exceptions, not outcomes; cancellation actor only where proven; Monday weeks; branches without a time zone excluded and flagged; attendance rate only with a schedule; reorder = below-minimum list only; no expiry-alert window | No invented rules | P7 |
| T-92 | **Phase 10 exports, audit, insights, access (D22, D24–D27, Q2, Q7):** CSV and PDF only, aggregate data, no names or phones; audit financial and staff views and every export; the existing expense CSV is fixed for formula injection; insights off until the Owner sets thresholds (no notifications, no actions); no named customer lists; Front Desk and Receptionist have no reports; `report.read_own` for Owner and Manager keeps the delegate guard working and stays own-data only | Brief | — |
| T-93 | **Role consolidation:** exactly three internal business roles (Owner, Manager, Staff) plus the separate Customer portal account. Front desk and accounting duties are **technical permission add-ons**, never business roles, and never listed in role pickers | Supersedes C-08, C-09, T-28, T-56 and the Accountant part of T-65 | — |
| T-94 | **Option B (technical add-ons)** rather than per-membership grants: add-ons are role rows flagged by `roles.addon_base_role`, branch-scoped only, assignable by an Owner only, need an active base membership (Staff or Manager) at the SAME branch, end with it in the same transaction, every change audited. No RLS policy or permission function was rewritten | Smallest secure design | — |
| T-95 | **Add-on contents (exact):** `addon_billing_desk` (Staff; 12: invoice.create/read, payment.record, discount.apply, refund.approve, membership.issue/read, appointment.create/read, complaint.log/read, staff.read), `addon_booking_desk` (Staff; 6: appointment.confirm/cancel/assign/update, schedule.read, customer.link), `addon_financial_reports` (Manager; 4: report.financial, report.export, cash.reconcile, inventory.report). No payroll, salary, advance, expense, override, user-administration or cancellation permission in any add-on | Least privilege | — |
| T-96 | **Limits for everyone but the Owner:** `discount.override`, `refund.override` and `invoice.price_override` are removed from the Manager bundle; the configured discount and refund limits apply to Managers and to Staff with billing access; with no limit configured a non-Owner cannot discount above it or refund. The Owner keeps the overrides | Money controls | — |
| T-97 | **Accountant stays unchanged as a legacy role.** It is never converted to Manager or Staff and the migration tool does not offer it; its read-only access keeps working until the owner decides outside the tool | Avoids silent elevation | — |
| T-98 | **Legacy Receptionist and front desk** may be mapped only as an explicit per-person, per-branch Owner confirmation to Staff plus add-ons (front desk: Staff + billing desk; Receptionist: Staff + billing desk + booking desk). The dry run shows every permission gained and lost; the Staff self-service permissions are accepted only when individually shown and accepted; organization-wide memberships need the Owner to choose the branches; suspended or revoked memberships are never reactivated by a mapping; old memberships are revoked, never deleted | Preserves history, no automatic conversion | — |
| T-99 | **Manager financial reports become an Owner-granted add-on in two steps.** Step 1 (migration 0014): the add-on and the audited grant workflow exist, nothing is removed. Step 2: a separate explicit operator command (`manager-reports-apply --confirm`) removes the four reporting permissions from the Manager bundle and refuses unless every active Manager branch membership already holds the add-on; `manager-reports-restore` rolls it back. Never auto-granted | No Manager loses reports before being granted | — |
| T-100 | `delegate_staff_admin` stays a technical delegation role, not a business role. Manager keeps its payroll, salary, expense, advance and other non-reporting permissions unchanged | Owner decision 4 and 9 | — |
| T-101 | **HR and Accountant are required (client, confirmed after the role consolidation).** The internal structure is Owner, Manager, HR, Accountant, Staff; Customer stays a separate portal account. Supersedes the "exactly three roles" wording of T-93 and the "no Accountant job" note of T-97 for NEW assignments only | Client requirement | — |
| T-102 | **HR and Accountant are delivered with the existing add-on architecture (migration 0015, no second authorization system, no RLS change):** `addon_hr` and `addon_accountant` need an ACTIVE Staff membership at the SAME branch, are branch-scoped, Owner-assigned only, end with the base membership in the same transaction, and every change is audited. In the screens they are labelled "HR access (add-on)" and "Accountant access (add-on)"; role pickers still offer only Owner, Manager and Staff | Smallest secure design (T-94) | — |
| T-103 | **HR safe minimum (11):** staff.read, staff.contact.read, attendance.read/correct, leave.read/approve, payroll.read/generate/review, advance.read, report.staff. No customer billing, refund, inventory, complaint, financial-report, administration or all-branch access. Employee records, branch assignments and salary structures (`staff.manage`, `salary.manage`) stay Owner-only until the client decides | No access invented | P10-03 |
| T-104 | **Accountant safe minimum (10):** invoice.read, cash.reconcile, report.financial, report.export, inventory.read, inventory.report, expense.read, payroll.read, advance.read, staff.read. Read-only: no payment, refund, expense approval, staff performance, complaint, audit, inventory-write or administration access. Equal to the legacy Accountant bundle minus `audit.read` | Narrower than the legacy role | P10-04 |
| T-105 | **The legacy Accountant role is preserved unchanged** and is NOT offered for conversion by the migration tool (T-97 stands) until the owner approves a per-person migration to Staff + `addon_accountant`. Nothing is converted, granted or reactivated automatically; the Manager reporting rollout (T-99) is unchanged and not applied | Owner instruction | P10-05 |
| T-106 | **Stock cost (D1, delegated):** an entered `unit_cost` is the cost of ONE selected entered unit, never the line total; no revaluation of history. The stock forms label it "Unit cost per kg" | Closes P10-02 for the working build; client confirmation recommended | P10-02 |
| T-107 | **HR and Accountant working decisions (D2, D3, delegated):** see `development/PHASE_10_DECISION_LOG.md`. HR maintaining employee records and drafting salary changes with Owner approval is NOT built (needs a branch-level permission and a `salary_structures` policy change, both reviewed security changes); HR is read-only there | Safe minimum | P10-03 |
