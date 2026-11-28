# Open Questions (genuinely unresolved business decisions)

**Scope of this file:** only decisions that (a) are *business* decisions, (b) are **not** answered in the brief, infographic or assets, and (c) are **not** decisions the development team can make (see `OWNER_DECISIONS.md` §A/§B).
**Not a questionnaire.** It is a tracker, organised by the implementation phase that needs each answer. Items marked ◆ were reported as already discussed with the owner — if you have the answer, record it in `OWNER_DECISIONS.md` §C and delete the row; they remain here only because no answer exists in the project materials.

Phase numbers follow `IMPLEMENTATION_ROADMAP.md`. Blocking = the phase cannot be *designed* correctly without it.

---

## Phase 2 — Foundation: **no blocking business decisions**
Technical foundation proceeds on team decisions T-01 – T-18. Non-blocking, track only:
| ID | Item | Old ID |
|---|---|---|
| P2-01 ◆ | Timeline and who signs off each module (process itself is established: approve & freeze) | Q-GEN-2 |

## Phase 3 — Catalogue, staff, service–product mapping
> **Build status:** Phase 3 is implemented and tested locally **without** any of these answers: the model supports either answer and leaves unknown values empty (`architecture/PHASE3_DESIGN.md` §1). These items are now needed to **populate real data and to switch on real use**, not to build. Import preparation: `development/DATA_IMPORT.md`.
| ID | Decision needed | Why it matters | Old ID |
|---|---|---|---|
| P3-01 ◆ | **Final branch list** (Varkala vs Trivandrum; others planned?) | Seed data; workbook for the third branch is Varkala | Q-BR-1 |
| P3-02 ◆ | **Franchise restrictions** (Naturals): mandated pricing, products/suppliers, branding, **mandated software** | Could limit price editing, product choice, or require a franchisor system alongside SalonOS | Q-BIZ-1 |
| P3-03 | Are catalogue and prices **identical at all branches** or branch-specific? | Import structure (model supports both) | Q-BR-3, Q-SVC-1 |
| P3-04 | **Corrections to menu data:** duplicate "Frizz Ease"; Ladies Tongs member price "1200 \| 350"; Men "Intense Alchemy" has no price; Keratin Restore 3533 (mapping) vs 3535 (menu) | Cannot import wrong prices | Q-SVC-5 |
| P3-05 | **Remaining menu pages** (skin, nails, etc.) and **service durations** per service/length | Needed to populate catalogue and scheduling | Q-SVC-2, Q-SVC-5 |
| P3-06 | Which mapping source is authoritative: `PDT MAPPING` vs branch sheets; which column ("Suggested by Naturals" vs "Product") wins | Mapping import | Q-MAP-1, Q-MAP-2 |
| P3-07 | Default deduction when mapping says a range ("15–20 gms") or "DEPENDS"; quantities for `VARKALA` (brands only) and for colour services | Expected-usage and variance logic | Q-MAP-3, Q-MAP-4 |
| P3-08 | Staff **designations** and whether price depends on stylist level (menu has a "Senior Stylist" tier) | Catalogue/staff model | Q-STF-1, Q-APT-3 |

## Phase 4 — Scheduling, staff portal, attendance & leave
Implemented locally with **no business value assumed**; the answers below only configure or tighten behaviour.

| ID | Decision needed | Status | Old ID |
|---|---|---|---|
| P4-01 ◆ | **Language:** English only, or Malayalam too (staff UI? customer UI?) | Open — Phase 4 strings are English (fallback) | Q-GEN-3 |
| P4-02 | Which bookings (if any) may be confirmed automatically | **Partly decided:** a receptionist or authorized manager confirms (C-01); customer requests are never auto-confirmed. Open: whether any staff-created or trusted-customer bookings should skip confirmation | Q-APT-1 |
| P4-03 | Cancellation / no-show policy; deposits; cancellation deadline | Open — no deadline or fee is enforced | Q-APT-2 |
| P4-04 | Physical resource limits (chairs, basins, rooms) that cap parallel bookings | Open — only per-stylist overlap is enforced; `salon_resources` not created | Q-APT-4 |
| P4-05 | Who decides hair length (booking vs at chair) and how price changes if it differs | Open (billing, Phase 6) | Q-SVC-3 |
| P4-06 | Walk-ins: do they need an account? | Handled by design: **no** (T-29); owner to confirm | Q-CUS-4 |
| P4-07 | Attendance capture detail | **Partly decided:** location-based punching at the branch is intended (C-05), enforcement postponed (C-06). Open: geofence radius, GPS accuracy limit, selfie/biometric, how exceptions are handled | Q-ATT-1 |
| P4-08 | Shifts, weekly off, leave types/allowances, holiday calendar, **late-arrival grace**, half-day rule, overtime | **Partly decided:** schedules are configurable (C-03), leave needs approval (C-07). Open: the actual shifts/hours, leave types and allowances, holidays, late/half-day/overtime rules (none applied) | Q-ATT-2 |
| P4-09 | Reminder channel (SMS/WhatsApp/email), budget and reminder lead time | Open — in-app only; the reminder job requires an explicit lead time | Q-APT-5 |
| P4-10 | Devices and connectivity at branches (front-desk PC/tablet, staff phones) | Open | Q-UX-2 |
| P4-11 | **Branch time zone** for every branch (and opening hours, if wanted) | Open — unset until the owner sets it; unset means availability "cannot be verified" | new |
| P4-12 | Should a customer's record be visible across all branches, or only where they have booked? | Open — currently organization-level for front-desk roles | new |
| P4-13 | Leave supporting documents: allowed file types, where stored, who may view | Open — references only, no upload | new |
| P4-14 | Whether staff working in two branches may be booked back-to-back across branches (travel time) | Open — currently any overlap is blocked | new |

## Phase 5 — Customer portal
> **Build status:** Phase 5 is implemented and tested locally **without** any of these answers (`architecture/PHASE5_DESIGN.md` §1). Each item below says what the system does meanwhile.

| ID | Decision needed | What the system does until it is answered | Old ID |
|---|---|---|---|
| P5-01 ◆ | **Customer login:** mobile OTP or email (OTP has per-SMS cost) | E-mail sign-in only; no OTP/SMS provider; self-registration off until the owner enables it | Q-CUS-2 |
| P5-02 ◆ | **Branding:** Naturals identity, own identity, or SalonOS identity; logo files; right to use Naturals marks | Neutral styling; no logo or third-party mark | Q-UX-1 |
| P5-03 ◆ | **Privacy/consent requirements:** consent wording, retention period, deletion rules and what "fulfilled" removes, minors' data (kids' cuts), legal review | Mechanism only: owner-authored consent texts, append-only decisions, reviewed requests; nothing seeded; **nothing is ever deleted automatically**; minors unhandled | Q-LEG-1 |
| P5-04 | Sensitive customer notes (skin/hair/allergy/patch-test): which are recorded today and who may see them | Not collected; staff-only free-text notes are never shown to customers | Q-CUS-5 |
| P5-05 | Existing customer data to import (source, volume, whether consent exists) | Nothing imported; existing front-desk records link to accounts only through staff review | Q-CUS-3 |
| P5-06 | Customer channels: web only, or also app/WhatsApp | Web only | Q-UX-4 |
| P5-07 | **Slot length** for online time selection, and whether customers should be able to pick times at all before durations are confirmed | Off until the owner sets a slot length; otherwise the customer asks and the salon confirms | new |
| P5-08 | May customers see **stylist skills/designations** and **member prices**? Which stylist profiles are public? | Not shown | new |
| P5-09 | Should self-registration be open to anyone with the salon code, or by invitation only? | Closed until enabled | new |
| P5-10 | Cancellation / reschedule rules for customers (deadline, fee, deposit, no-show) — see also P4-03 | None enforced; customers send requests the salon decides | new |
| P5-11 | Customer e-mail change and account deletion in the identity provider (who does it, and how it relates to the customer record) | Not built; e-mail is read-only in the portal | new |

## Phase 6 — Billing & payments
Status after the Phase 6 build: the first block is **answered** (see OWNER_DECISIONS C-08…C-15); the rest is **still open** and the product blocks or stays neutral on each.

| ID | Decision needed | Status / what the product does meanwhile | Old ID |
|---|---|---|---|
| P6-01 ◆ | Who bills and takes payment | **Answered:** receptionist (C-08) | Q-ROLE-2 |
| P6-02 ◆ | Accountant scope | **Answered:** assigned branches only (C-09) | Q-ROLE-1 |
| P6-03 | GST: registration number(s), **rate(s)**, whether services have different rates, CGST/SGST treatment | **Partly answered** (inclusive prices, one registration per branch). Rates and numbers are **unset: a branch cannot issue invoices until an owner enters a rate**; one rate per branch; no CGST/SGST split | Q-SVC-6, Q-BILL-1, Q-BR-2 |
| P6-04 | Membership benefits | **Partly answered** (₹100, lifetime). Benefits beyond member prices, renewal and transfer are not built | Q-MEM-1 |
| P6-05 | Payment methods; online gateway | **Answered:** cash, UPI, card recorded at the salon; no online gateway | Q-BILL-2 |
| P6-06 | Discount/refund **limits** and who approves above them | Rights confirmed for the receptionist; **limits unset** (settings exist); managers/owners hold the override rights | Q-ROLE-3 |
| P6-07 | Invoice **numbering** format (prefix, yearly reset?), tips/service charge | Placeholder `{branch code}-{counter}`; no tips or service charge | Q-BILL-3 |
| P6-08 | "Onwards" prices: how the final price is set | See P6-11 | Q-SVC-4 |
| P6-09 | Packages, prepaid wallets, loyalty points | Not built | Q-MEM-2 |
| P6-10 | What does **NA** in the member-price column mean (members pay the regular price? the service is not offered to members?) | Each such line is blocked until the receptionist confirms the regular price or types an amount | new |
| P6-11 | "Onwards" and unpublished prices: who decides the final amount and is there a limit | Receptionist types an amount with a note; the note is on the invoice and audited | new |
| P6-12 | ~~Is the job card the invoice reference?~~ **Answered 2026-11-17:** yes, the supplied photograph is authoritative and its contents are required (C-16). Still open: the meaning of the handwritten **"GR:"** in the margin, and permission to print the **Naturals logo** | **Mostly answered.** PDF follows the photograph without the logo; "GR:" not reproduced | new |
| P6-13 | **Credit / part payment** policy: may a customer leave with a balance, and how is it collected | Off by default (owner switch); no credit terms, no reminders | new |
| P6-14 ◆ | Is a membership valid at **every branch** or only where it was issued; can it be transferred or reissued after loss | **Unresolved; no assumption.** It is an owner setting (all branches / issuing branch only). Until it is set, **cards cannot be issued**. Revoke only; a reissue charges the fee again | new |
| P6-15 | Who may **cancel invoices**, override a published price, run the **cash count** and see the **collection report** | Managers/owners/accountants as listed in PHASE6_DESIGN; receptionist not | new |
| P6-16 ◆ | Does the **membership fee carry GST**, and at which rate (separately from the service rate) | **Unresolved; no assumption.** Owner setting (taxable at the branch rate / not applied). Until it is set, **cards cannot be issued** | new |
| P6-17 | Opening cash float, expenses and petty cash in the daily cash count (the paper summary has expenses and cash in hand) | Not included; Phase 8 | new |
| P6-18 | Should customers see their own invoices in the portal | Not built | new |
| P6-19 | ~~Menu says "Taxes are Applicable" but the brief says prices include GST~~ **Answered 2026-11-17: Option A.** The menu price is final and includes GST; GST is never added on top (C-14). Menu footer wording is the owner's to correct on future menus | **Answered.** Implemented and regression-tested | new |
| P6-20 ◆ | **Health fields on the job card** (skin sensitivity / rashes; recent surgeries or medical conditions): do you want them recorded digitally? If so: the consent wording, who may see them (a restricted permission), how long they are kept, deletion on request, and whether they belong to the customer profile rather than the invoice | **Not built.** Treated as a separate sensitive-data feature needing your approval, consent, restricted permissions and privacy controls. Staff keep using the paper form meanwhile | new |
| P6-21 | **Product sales and the free-text fields:** which products are sold at the counter and at what prices (a retail price list belongs with Phase 7 inventory); should product sales allow discounts, a salesperson or commission; what are *Client Feedback* and *Client Source* used for, and should "Source" be a fixed list (e.g. Walk-in, Instagram, Referral) | Receptionist types the name and price; no discounts or commission on product lines; both fields are optional free text | new |

## Phase 7 — Consumable & retail inventory
Status after the Phase 7 build: **none of these is answered.** The product is neutral on each (see PHASE7_DESIGN §1): every policy value is NULL until the owner sets it and is configurable. ◆ = blocks go-live of that feature.

| ID | Decision needed | What the product does meanwhile | Old ID |
|---|---|---|---|
| P7-01 ◆ | **Who records product usage and when stock decreases** (staff entry vs service completion vs invoice) | An explicit, authorized *confirmation* step; nothing deducts silently on invoicing or appointment changes. The trigger (`appointment_completed` / `invoice_issued` / `manual_only`) is configurable and only decides what appears in the "waiting" queue; **recommended default** `appointment_completed` while unset. Only `inventory.consume` holders (owner, branch managers) can confirm; stylists cannot until the owner grants it | Q-INV-2, Q-MAP-5 |
| P7-02 ◆ | **Opening stock:** which figures are trusted, the cut-off date, and what negative values and the `CHERYLS` / `ONAM` labels mean | Import previews exclude negatives, text, notes, repeats; approval needs an explicit count date; no stock value is seeded. Analysis: INVENTORY_IMPORT_GUIDE §1 | Q-INV-4, Q-INV-5 |
| P7-03 | Tolerance before over-use is flagged; who handles over-use | Over-standard usage is flagged (tolerance setting empty = any excess); never blocked; no escalation workflow | Q-INV-3 |
| P7-04 | Purchasing flow: suppliers, head-office orders, approvals, payment terms | Suppliers (owner-managed), purchase orders and goods receipts exist; **no approval or payment/expense logic**; stock rises only on a confirmed receipt | Q-INV-6 |
| P7-05 | Branch transfers and expiry policy (FEFO, who resolves a shortfall) | Transfers with in-transit and receipt confirmation; a shortfall is flagged and stays visible; FEFO is a recommendation only; expiry alert period is an owner setting (empty = none) | Q-INV-7, Q-INV-8 |
| P7-06 | Kits: always consumed whole, or partial use | Whole only until the owner sets `kits_may_be_partial` | Q-INV-9 |
| P7-07 | Whether individual opened bottles/tubes are tracked (team default: aggregate, T-13) | Aggregate per product per branch; batches and the ledger leave room for it; nothing built | Q-INV-1 |
| P7-08 | Retail: SKU count, barcodes, current retail stock records, retail prices, whether sales are discounted or earn commission | Retail products live in the Phase 3 master; an optional retail price per product (empty = none, the biller types it); no discount/commission rules | Q-RET-1 |
| P7-09 | Is `PDT MAPPING` the approved standard? | Phase 3 mapping lines are drafts until a person approves them; only approved lines are ever used | new |
| P7-10 | How do the "suggested by Naturals" and "product" columns of the mapping sheets differ, and which governs? | Not interpreted; reviewed line by line at approval | new |
| P7-11 | Varkala and colour mapping quantities are missing (brand lists only) | Services without an approved quantity record nothing and say so | new |
| P7-12 | Reorder thresholds and who is told when stock is low | Optional per-branch minimum, unset by default; products without one are never reported low; no notifications | new |
| P7-13 | Should a retail sale's stock be taken on invoice, on full payment, or by hand? | Owner setting; unset = nothing automatic and an authorized person posts explicitly | new |
| P7-14 | Retail product sold in grams/ml: the pack size for one unit sold | `pack_size` of the product is required; without it the line is reported and not posted | new |
| P7-15 | Which stylist-level roles may confirm usage in practice (a data change to the role bundle) | Managers and owners only | new |

## Phase 8 — Expenses & payroll
| ID | Decision needed | Old ID |
|---|---|---|
| P8-01 | Salary structure (fixed/commission/hybrid) and incentive rules | Q-PAY-1 |
| P8-02 | Statutory deductions (PF/ESI/PT/TDS) applicability and who handles them | Q-PAY-2 |
| P8-03 | Advance rules (limits, instalments, recovery) and permitted deduction types with authorisers | Q-PAY-3 |
| P8-04 | Pay cycle and method; record-only or also pay out | Q-PAY-4 |
| P8-05 | Expense categories, approval limits, receipt requirement, petty cash practice | Q-PAY-5, Q-ROLE-3 |

## Phase 9 — Complaints & reviews
(Review mechanism already decided: T-10.)
| ID | Decision needed | Old ID |
|---|---|---|
| P9-01 | Complaint SLA, escalation chain, compensation limits | Q-CX-3 |
| P9-02 | Written complaint/refund/redo policy for the CX agent to use | Q-CX-4 |
| P9-03 | Google review link per branch; when to ask customers for feedback | Q-CX-2 |

Resolved by the owner for Phase 9 (decisions D1-D12, `OWNER_DECISIONS.md` T-75..T-86): who assigns, prioritises, resolves and reopens, no automatic closure, no branch transfers, compensation/refund/redo outside this module, the same external review link for every customer (configurable, empty until chosen), staff visibility, customer edit/withdraw rules, staff-logged complaints for walk-ins, a stored but inactive `due_at`, no deletion, evidence uploads deferred.

| ID | Still open | Current behaviour |
|---|---|---|
| P9-01 | Complaint SLA, escalation chain, compensation limits | **Unresolved.** `due_at` is stored; no timers, escalation or breach alerts; compensation stays in the Phase 6 approval flow |
| P9-02 | Written complaint / refund / redo policy | **Unresolved.** No policy text exists in the system; resolution notes are free text |
| P9-03 | Where public reviews go (provider, per-branch links) and when to ask | **Unresolved.** The link settings exist and are empty; nothing is sent or requested automatically |
| P9-04 | Customer-visible wording of complaint statuses | English labels only |
| P9-05 | Evidence (photos) with consent | Deferred (D12): no upload |
| P9-06 | **Review moderation policy** (when to hide, flag or reject) | **Unresolved.** Mechanism only; reasons are mandatory and audited |

## Phase 10 — Reports
| ID | Decision needed | Old ID |
|---|---|---|
| P10-01 | KPI definitions/targets the owner actually uses in monthly review; statutory reports needed | Q-RPT-1..3 |
| P10-02 | ~~Goods-receipt `unit_cost` meaning~~ **Decided D1 (delegated, 2026-11-22):** the cost of ONE selected entered unit (2 kg at 400 per kg = 800 for the line). Implemented and labelled in the stock forms; no revaluation. Client confirmation recommended (`PHASE_10_DECISION_LOG.md`) | Q-RPT-4 |
| P10-03 | HR scope: may HR create and edit employee records and branch assignments (`staff.manage`) and manage salary structures (`salary.manage`)? Both are Owner-only today. Should HR approve or pay salary advances? (HR has advance.read only) | Q-HR-1 |
| P10-04 | Accountant scope: may the Accountant approve expenses (`expense.approve`, Owner and Manager today), see the audit log (`audit.read`, which the legacy Accountant had), or reconcile payroll (no such permission exists; `cash.reconcile` is held)? | Q-ACC-1 |
| P10-05 | Approve a per-person migration of the legacy Accountant to Staff + `addon_accountant`? Until then the legacy role stays exactly as it is | Q-ACC-2 |

## Phase 11 — Retail computer vision
| ID | Decision needed | Old ID |
|---|---|---|
| P11-01 | Camera plan (phone photos / fixed / existing CCTV), shelves per branch, check frequency | Q-CV-1 |
| P11-02 | Acceptable accuracy and false-alarm rate; who verifies | Q-CV-2 |
| P11-03 | **Licence route** for YOLO11 (AGPL-3.0): buy commercial licence, comply, or use a permissive detector — a cost decision | Q-CV-3 |
| P11-04 | Signage/consent for shelf cameras (no face recognition) | Q-CV-4 |

## Phase 12 — AI agents
| ID | Decision needed | Old ID |
|---|---|---|
| P12-01 | Definition of the **Quality Agent** ("service readiness", "quality issue") | Q-AI-2 |
| P12-02 | Consent/approval to send (redacted) customer text to an external LLM; AI usage budget | Q-AI-3, Q-AI-4 |
| P12-03 | Owner sign-off on "recommend-only" default (T-14), or any action allowed to auto-run | Q-AI-1 |

## Phase 13 — Churn & go-live
| ID | Decision needed | Old ID |
|---|---|---|
| P13-01 | Definition of a churned customer (days without visit, by service type) | Q-CHN-1 |
| P13-02 | Historical visit/invoice data available to import | Q-CHN-2 |
| P13-03 | Permitted channels/consent for win-back messages | Q-CHN-3 |
| P13-04 | Production hosting region, plan and budget; who administers production | Q-HOST-1/2 |

---

## Role rework: technical findings from stage S-1
Only items where a confirmed technical finding needs a business answer. Owner decisions D-01 to D-17 in `development/ROLE_REWORK_PROPOSAL.md` remain open and were not touched.

| ID | Question | Why it matters / current behaviour |
|---|---|---|
| RR-01 | **RESOLVED (technical, stage S-1 final review): a person who is both a Manager (or Owner, or Receptionist) and a stylist does NOT need a second `staff` membership.** Staff self-service is recognised through the **permissions** the person's active membership carries (`attendance.punch`, `leave.request` or `appointment.progress`), exactly what the API requires for the same actions. | The first S-1 version required the role key `staff`, which was stricter than the API, broke "roles are data" for custom roles, and would have locked a manager-stylist out of own-record rows. Final rule: staff record = linked login + active membership carrying one of those permissions; customer record = linked login + active membership carrying `appointment.request`. Consequences: revoking or suspending access ends own-record access in the database; an Accountant-only login linked to a staff record gets no staff self-service (it never could: the API refuses it); custom roles that carry a staff right work like `staff`. **Nothing for the owner to decide**; recorded so S-2 and S-3 plan on it. Read-only check for the hosted project (operator only): staff records linked to a login whose memberships carry none of those permissions, query in `ROLE_REWORK_S1_FINAL_REVIEW.md`. |

---

### Summary of blocking items
- **Blocks Phase 2 (foundation):** none.
- **First real blockers:** Phase 3 — P3-01, P3-02, P3-03..P3-07.
- **Highest-risk unknown:** P3-02 (franchise restrictions, especially mandated software) — can change product scope from Phase 6 onward.

## Role rework: decisions fixed by the owner's master assignment
D-01 to D-17 (`development/ROLE_REWORK_OWNER_DECISIONS.md`) were fixed in the owner's master assignment and implemented locally; they are **RESOLVED** (four roles; legacy retirement by flag with owner-confirmed migration; Manager key `branch_manager` labelled "Manager"; delegation = Staff administration only, Owner-granted, branch-scoped; branch-limited customers with minimal exact lookup; access history Owner-only; contact details for own-branch staff; branch settings and privacy Owner-only; report views logged; no customer invoice portal; no new approval workflows; Manager keeps financial permissions; suspension covers all organisation memberships).

Still open (need the owner or an external service):

| ID | Item | Current behaviour |
|---|---|---|
| RR-02 | Invitations: should the product create sign-in invitations? | Not built. Needs the identity provider's admin API; credentials must never reach the frontend. "Add person" finds accounts that have already signed in. |
| RR-03 | Ending an already issued session on suspension or revocation | Next API request is blocked; an existing token stays valid at the identity provider until it expires. Needs the identity provider. |
| RR-04 | Migrating real Receptionist/Accountant accounts | Tooling is ready (Legacy accounts screen, `legacy-report`, `legacy-apply`). Which person becomes a Manager, at which branches, is the owner's call. Nothing was applied anywhere. |
| RR-05 | D-04 follow-up: should Manager financial overrides ever be limited by amount? | Not limited (as decided); documented as a limitation. |

## Phase 8 — decisions from the Phase 8 brief and what remains open
Resolved by the owner's Phase 8 brief: P8-01 (monthly fixed salary, no mandatory commissions/incentives), P8-02 (no statutory deductions in this system), P8-03 (advance workflow; recovery only of paid amounts; no instalment plan), P8-04 (monthly cycle; Owner-configured processing day; payment recorded, not paid out by the system), P8-05 (eight default categories, Manager limit ₹5,000 configurable, Owner above it), D-A (a dedicated restricted Receptionist (front desk) role).

| ID | Still open | Current behaviour |
|---|---|---|
| P8-06 | ~~Half-day deduction policy~~ **Resolved by the owner (final policy reconciliation):** an unpaid half-day absence deducts half the daily salary; paid half-day leave deducts nothing | Implemented and shown on payslips |
| P8-07 | ~~Calendar or working days for unpaid leave?~~ **Resolved:** calendar days; divisor and rounding documented (`PHASE8_DESIGN.md` section 3) | Implemented (absences: scheduled working days) |
| P8-08 | ~~Default front-desk discount/refund limits~~ **Resolved:** separate Owner-configurable limits, no hard-coded value (₹1,000 is not used); until a limit is configured the Receptionist cannot independently approve that type of transaction (T-52 kept) | Implemented; **the Owner still has to enter the actual values** in Billing settings / Financial settings |
| P8-09 | ~~Front desk creates appointments/customers?~~ **Resolved:** yes, within the assigned branch only; no organization-wide access | Implemented and tested |
| P8-10 | Receipt file storage | **Decided for Phase 8:** text references only; secure file uploads are a documented future enhancement (nothing partial or insecure was built) |
| P8-11 | ~~Payroll payment per employee~~ **Resolved:** individual employee payments; a run is PARTIALLY_PAID until every employee is paid in full (migration 0011) | Implemented and tested |

## Phase 10 (reports) — status
All of D1–D27 and Q1–Q7 were answered by the owner (`OWNER_DECISIONS.md` T-87..T-92). Still open and **not** invented: **P10-01** targets (the catalogue has no targets; an owner KPI list can be added later); the stock-cost reading (a goods-receipt unit cost is read as the price **per entered unit**; confirm with the owner); per-unit costs of stock that was never received through the purchasing module (such stock stays uncosted and is listed as such); `expiry_alert_days` and reorder quantities (P7) stay unset, so no "expiring soon" window and no order quantity are shown.
