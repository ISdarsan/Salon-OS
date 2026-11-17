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
| ID | Decision needed | Old ID |
|---|---|---|
| P7-01 | **Who records product usage and when** stock decreases (staff entry vs service completion vs invoice) | Q-INV-2, Q-MAP-5 |
| P7-02 | **Opening stock:** trusted figures, cut-off date; meaning of the negative values and the "CHERYLS"/"ONAM" sections in the sheets | Q-INV-4, Q-INV-5 |
| P7-03 | Tolerance before over/under-use is flagged; what happens when a service uses more than standard | Q-INV-3 |
| P7-04 | Purchasing flow (suppliers, Naturals head-office orders, approvals) | Q-INV-6 |
| P7-05 | Branch-to-branch stock transfers and expiry handling (FEFO) | Q-INV-7, Q-INV-8 |
| P7-06 | Kits: always one kit per service, or partial use | Q-INV-9 |
| P7-07 | Whether per-bottle tracking is wanted for any items (team default is aggregate: T-13) | Q-INV-1 |
| P7-08 | Retail: number of SKUs, barcodes, current retail stock records | Q-RET-1 |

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

## Phase 10 — Reports
| ID | Decision needed | Old ID |
|---|---|---|
| P10-01 | KPI definitions/targets the owner actually uses in monthly review; statutory reports needed | Q-RPT-1..3 |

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

### Summary of blocking items
- **Blocks Phase 2 (foundation):** none.
- **First real blockers:** Phase 3 — P3-01, P3-02, P3-03..P3-07.
- **Highest-risk unknown:** P3-02 (franchise restrictions, especially mandated software) — can change product scope from Phase 6 onward.
