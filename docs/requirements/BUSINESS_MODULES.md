# Business Modules Analysis

Legend: **[CONFIRMED]** stated by client/assets · **[PROPOSED]** recommendation · **[ASSUMPTION]** · **[OPEN]** (IDs refer to `OPEN_QUESTIONS.md`).
No business rule is invented here: where a rule is unknown it is listed under "Questions".

Module index: 1 Multi-branch · 2 Customers · 3 Staff · 4 Service catalogue · 5 Appointments · 6 Billing & payments · 7 Consumable inventory · 8 Retail inventory · 9 Service–product mapping · 10 Retail computer vision · 11 Expenses & payroll · 12 Attendance & leave · 13 Complaints & reviews · 14 Reports & analytics · 15 AI agents & orchestration · 16 Churn prediction

Dependency summary: `1 → everything`; `4 → 5, 6, 9`; `9 + 7 → consumption`; `5 → 6`; `6 → 14`; `3 → 5, 11, 12`; `8 ↔ 10`; `13 → 15, 16`; `7, 5, 13 → 15`.

---

## 1. Multi-branch management
- **Purpose:** One owner operating several salons from one platform with isolation between branches. **[CONFIRMED]**
- **Users:** Owner (all), Branch Manager (assigned), others scoped by membership.
- **Functionality:** branch profile (name, address, hours, contacts, tax/registration details), branch switcher, consolidated vs. per-branch reports, per-branch overrides (product mapping, staff, hours, possibly prices), branch activation/closure. **[PROPOSED]** except switcher/consolidated reports **[CONFIRMED]**.
- **Data:** branch master, opening hours/holidays, working chairs/stations, tax IDs, bank/cash accounts, timezone.
- **Dependencies:** foundation for all modules.
- **Questions:** Q-BR-1 (Adoor/Attingal/**Varkala vs. Trivandrum**), Q-BR-2 (are all branches one legal entity/GST registration?), Q-BR-3 (are prices/catalogue identical across branches or per-branch?), Q-BR-4 (will other salon owners ever use the platform — true multi-organisation SaaS now or later?), Q-BR-5 (franchise terms from Naturals that apply per branch).

## 2. Customer management
- **Purpose:** Know customers, their history and preferences; enable booking, loyalty, complaints and churn analytics.
- **Users:** Customer (self), Manager, Staff (limited), Owner.
- **Functionality:** registration/login (phone/OTP, email — **[OPEN]**), profile, visit/service/invoice history, preferred staff, notes (hair/skin type, allergies, patch tests — **sensitive**), consent records, membership status, communication preferences, merge duplicates, import of existing customer list. **[PROPOSED]** except registration/history **[CONFIRMED]**.
- **Data:** identity, contact, DOB (optional), gender (menus are gendered), consent flags, branch of first visit, membership, notes, tags.
- **Dependencies:** Appointments, Billing, Complaints, Churn.
- **Questions:** Q-CUS-1 (is one customer profile shared across branches?), Q-CUS-2 (login method), Q-CUS-3 (existing customer data/where?), Q-CUS-4 (walk-in customers without accounts?), Q-CUS-5 (what skin/hair/allergy info is recorded today?), Q-CUS-6 (consent/DPDP notices), Q-MEM-1 (what is "Member" pricing — see Billing).

## 3. Staff management
- **Purpose:** Manage employees, skills, schedules, performance, incentives.
- **Users:** Owner, Manager, Accountant (payroll view), Staff (self).
- **Functionality:** staff profile, role/designation (stylist, senior stylist, beautician, trainee, receptionist…), skills/services they can perform, branch assignment (single/multiple), working hours/roster, performance (daily/monthly), incentives. **[CONFIRMED]** performance/incentives/scheduling; designations **[ASSUMPTION]** (menu mentions "Senior Stylist" price tier).
- **Data:** HR basics, employment type, joining date, skills, commission/incentive plan, salary structure, documents (**sensitive**).
- **Dependencies:** Scheduling, Attendance, Payroll, Reports.
- **Questions:** Q-STF-1 (designations & whether price depends on stylist level), Q-STF-2 (incentive rules), Q-STF-3 (can staff move between branches), Q-STF-4 (do all staff have smartphones/logins?), Q-STF-5 (HR documents stored?).

## 4. Service catalogue
- **Purpose:** The sellable menu with pricing, durations and rules.
- **Users:** Owner/Manager manage; Customer/Staff consume.
- **Functionality:** categories (from menu: Cuts & Styling, Colour, Texture, Treatments, Scalp, Facials, De-tan, Body polish, Mani/Pedi, Men's grooming…), services with **Regular and Member prices**, **variants by hair length (Short/Medium/Long/Extra-long) and by area/streak/partial-full**, gender applicability, duration, buffer time, required skill, "best seller" flag, add-ons, seasonal offers. **[CONFIRMED]** structures seen in menus.
- **Data:** service, variant, price list (regular/member), tax category, duration, skill, active dates, per-branch availability.
- **Dependencies:** Scheduling, Billing, Service–product mapping.
- **Data observations (from menus):** duplicate entry ("Frizz Ease"), missing/open-ended prices, apparent typos, mapping/menu price mismatch (Keratin restore 3533 vs 3535).
- **Questions:** Q-SVC-1 (who owns price changes — Naturals head office or owner?), Q-SVC-2 (durations per service — **not in any asset**), Q-SVC-3 (how is hair length determined and who decides at billing time?), Q-SVC-4 ("onwards" prices — final price set at service time?), Q-SVC-5 (offers/packages/combos), Q-SVC-6 (remaining menu pages for skin, nails etc.), Q-SVC-7 (are prices tax-inclusive?).

## 5. Appointment and scheduling management
- **Purpose:** Fill the day efficiently with minimum waiting. **[CONFIRMED]** slot management, staff allocation, rescheduling, customer request acceptance, booking → approval → execution.
- **Users:** Customer (book/reschedule), Staff (confirm/update), Manager (approve/override), System/Scheduling Agent.
- **Functionality:** availability engine (staff skills × working hours × leave × existing bookings × service duration × resource such as chairs/wash basins), customer request vs. **approval** step (infographic: "Scheduling & Approval — System + Staff"), reschedule/cancel, walk-ins, status lifecycle (requested → confirmed → checked-in → in-service → completed / no-show / cancelled), multi-service bookings, reminders (SMS/WhatsApp/email). **[PROPOSED]** details.
- **Data:** booking, booking items, status history, staff, resource, source (online/phone/walk-in), reminders.
- **Dependencies:** Catalogue, Staff, Attendance/Leave, Customers; feeds Billing and Inventory.
- **Questions:** Q-APT-1 (auto-confirm or human approval?), Q-APT-2 (cancellation/no-show policy, deposits?), Q-APT-3 (can customers pick staff?), Q-APT-4 (are chairs/stations limiting?), Q-APT-5 (booking window/lead time), Q-APT-6 (do customers book multiple services in sequence/parallel?), Q-APT-7 (reminder channel & cost).

## 6. Billing and payments
- **Purpose:** Correct, auditable invoices and payment records.
- **Users:** Manager, Accountant, (Staff?), Customer (pay/view).
- **Functionality:** invoice from completed services + retail items, Regular vs. **Member** pricing, discounts, taxes ("Taxes are applicable"), split/mixed payments (cash/UPI/card), advances/deposits, refunds/credit notes, daily cash-up, invoice numbering per branch, PDF/WhatsApp invoice, customer-visible history. **[CONFIRMED]** billing & invoices, payment history; **[PROPOSED]** the rest.
- **Data:** invoice, line items, tax lines, payments, refunds, cash sessions, membership entitlements.
- **Dependencies:** Appointments, Catalogue, Customers, Inventory (retail sale decrements), Reports.
- **Rules to treat carefully:** invoices are immutable once issued (corrections via credit/debit notes) **[PROPOSED]**; money stored as exact decimals.
- **Questions:** Q-BILL-1 (GST rate/registration, inclusive vs. exclusive), Q-BILL-2 (payment methods & gateway; online payment needed or pay at salon?), Q-BILL-3 (invoice format/legal requirements), Q-BILL-4 (discount authority), Q-BILL-5 (tips, service charge), Q-BILL-6 (e-invoicing/e-way not expected?), Q-MEM-1 (membership: price, validity, benefits, purchase/renewal, branch-transferable?), Q-MEM-2 (packages/prepaid wallet).

## 7. Consumable inventory
- **Purpose:** Track products consumed in services (colour, developer, spa cream, facial kits, wax/de-tan, etc.).
- **Users:** Staff (record usage), Manager (stock-take, receive), Accountant (valuation/reconcile), Inventory Agent.
- **Functionality:** product master (brand, line, shade code, pack size, unit), stock per branch, **receipts (purchases)**, **consumption from services**, transfers between branches, wastage/expiry, stock-take with variance, low-stock alerts, replenishment suggestions. **[CONFIRMED]** product DB, usage, tracking & alerts, replenishment suggestions.
- **Core business logic (confirmed example):** bottle 600 ml − 150 ml used = **450 ml remaining**. **[PROPOSED]** model: stock changes only through append-only movements (receipt, consumption, adjustment, transfer, wastage); balance = sum of movements; each movement links to its cause (booking/service line, stock-take, purchase).
- **Data:** product, unit & conversion (ml/g/piece/kit), pack size, opening stock, movements, batches/expiry, supplier, cost.
- **Dependencies:** Mapping, Appointments/Billing (cause), Branches, Reports, Inventory Agent.
- **Observations from `NATURALS.xlsx`:** mixed units (g/ml vs. kit counts); shade codes (`6--88`); "EMPTY" (finished containers) column; negative balances in current books; products with "EXPIRED"/"exp" notes; branch-specific sheets with changing layouts; daily usage grids.
- **Questions:** Q-INV-1 (track per **opened bottle/tube** or aggregate quantity per SKU?), Q-INV-2 (what happens when a service needs more than the standard quantity?), Q-INV-3 (who records usage — stylist, receptionist, accountant? after each service?), Q-INV-4 (are weighing scales used, or estimates?), Q-INV-5 (kit = one unit per service? partial kits?), Q-INV-6 (opening-stock date & whether to import history), Q-INV-7 (supplier/PO workflow — how are products purchased; from Naturals only?), Q-INV-8 (inter-branch transfers), Q-INV-9 (expiry handling/FEFO), Q-INV-10 (allowed negative stock?), Q-INV-11 (stock-take frequency), Q-INV-12 (what do the negative "COUNT" values in the sheets mean?).

## 8. Retail inventory
- **Purpose:** Products sold to customers (e.g. L'Oréal ABS Repair shampoo/mask/oil, Liss retail items).
- **Users:** Manager, Staff/front desk, Accountant, Inventory Agent, CV system.
- **Functionality:** retail SKU master (barcode, MRP, selling price, tax), shelf stock, sales at billing, stock-take, shrinkage, reorder, shelf-capture via CV (Module 10). **[CONFIRMED]** retail management and CV reconciliation.
- **Data:** SKU, barcode, price, stock movements, location (shelf), sales.
- **Dependencies:** Billing, Branches, CV, Agents.
- **Questions:** Q-RET-1 (how many retail SKUs per branch? the current sheets show "RETAIL" rows mostly zero), Q-RET-2 (barcodes available?), Q-RET-3 (is retail separate from consumables or can a product be both?), Q-RET-4 (retail margins/commission to staff), Q-RET-5 (suppliers).

## 9. Service–product consumption mapping
- **Purpose:** Convert a completed service into expected consumable usage, so stock updates automatically and variance is detectable. **[CONFIRMED]** need.
- **Users:** Owner/Manager (maintain), Staff (confirm actual), Inventory Agent (variance).
- **Functionality (proposed to reflect the workbook):**
  - fixed quantity (e.g. shampoo 20 g, conditioner 20–30 g, mask 20–25 g, de-tan 3–5 g face);
  - **length-dependent** quantity (hair spa 30 g short … 50–60 g extra long);
  - **kit** per service (facial kits, mani/pedi kits);
  - **brand-line choice** ("L'Oréal, Schwarzkopf, Matrix, Raaga") with actual product recorded;
  - "DEPENDS" services → staff must enter actual usage;
  - **ranges** (15–20 g) → expected min/max, tolerance;
  - **per-branch overrides** (Adoor/Attingal/Varkala sheets differ).
- **Data:** service/variant → product/brand/kit, quantity (min/max/default), unit, branch scope, effective dates.
- **Dependencies:** Catalogue, Consumable inventory, Appointments, Billing (trigger).
- **Questions:** Q-MAP-1 (is the workbook the authoritative standard? who approves changes?), Q-MAP-2 (which "Suggested by Naturals" vs. actual "PRODUCT" column wins?), Q-MAP-3 (default quantity when a range is given), Q-MAP-4 (when exactly does stock decrement: booking completion, staff entry, or invoice?), Q-MAP-5 (tolerance before variance is flagged), Q-MAP-6 (shade/colour services: quantities are ad hoc — record per service?), Q-MAP-7 (multiple products per service — all required?), Q-MAP-8 (the `VARKALA` sheet has no quantities — to be supplied?).

## 10. Retail computer vision
- **Purpose:** Verify retail shelf stock using camera images against records. **[CONFIRMED]** YOLO detection → count → compare to inventory → discrepancy → human verification.
- **Users:** Staff/Manager (capture & verify), Inventory Agent, Owner (view accuracy).
- **Functionality:** image capture (phone upload first; fixed camera later **[PROPOSED]**), product detection/counting, shelf/slot mapping, expected vs. detected comparison with confidence, **discrepancy queue with human verification before any stock adjustment**, model feedback loop (verified labels improve training).
- **Data:** product reference images, shelf layout, captures, detections (bbox/class/confidence), reconciliation results, verification decisions.
- **Dependencies:** Retail inventory, Storage, Agents. 
- **Limits stated by the capstone PDF and technically true:** CV only sees *visible* items (stacked/occluded/back-row stock is missed); similar packaging confuses models; lighting/angle matter; it cannot measure consumables used inside services. **[CONFIRMED guidance]**
- **Privacy:** images may include customers/staff — avoid faces/identification; no facial recognition. **[PROPOSED]**
- **Questions:** Q-CV-1 (camera hardware/existing CCTV? fixed or phone-based?), Q-CV-2 (how many retail products/SKUs/shelves?), Q-CV-3 (accuracy target & acceptable false-alarm rate), Q-CV-4 (frequency of checks), Q-CV-5 (who verifies), Q-CV-6 (permission to photograph; signage), Q-CV-7 (product images available? new packaging cycles?), Q-CV-8 (**licence**: Ultralytics YOLO11 is AGPL-3.0 — acceptable for a commercial closed-source product? See tech stack doc).

## 11. Expenses and payroll
- **Purpose:** Track branch costs and pay staff correctly with a full audit trail. **[CONFIRMED]** daily expenses; salary, advances & deductions; payroll generation; payment history; traceability.
- **Users:** Accountant (primary), Manager (propose/approve small), Owner (approve), Staff (view own).
- **Functionality:** expense categories & vouchers (with receipt attachment), petty cash, vendor payments, salary structure, **advances** (issue, repayment schedule, recovery via payroll), **deductions** (late/absence/damage?), monthly payroll run (attendance-driven), incentives/commission, payslip, approval & lock, payment records. **[PROPOSED]** structure.
- **Data:** expense, category, payee, payment mode, attachment, salary component, advance ledger, deduction, payroll run, payslip, payment.
- **Dependencies:** Staff, Attendance & leave, Billing (incentives), Branches, Reports.
- **Rules:** payroll runs and advances are **append-only with reversals**; finalised payroll is locked. **[PROPOSED]**
- **Questions:** Q-PAY-1 (salary structure: fixed/commission/hybrid; per-service incentive?), Q-PAY-2 (PF/ESI/PT/TDS applicability), Q-PAY-3 (advance rules: limit, interest, instalments), Q-PAY-4 (deduction types & who authorises), Q-PAY-5 (pay cycle & method — bank/cash/UPI), Q-PAY-6 (does the platform pay out, or only calculate/record?), Q-PAY-7 (expense categories & approval thresholds), Q-PAY-8 (rent/utilities/supplier bills recorded?), Q-PAY-9 (tips distribution).

## 12. Attendance and leave
- **Purpose:** Track presence and approved absence; feed scheduling and payroll. **[CONFIRMED]** attendance marking, leave requests & approval, work schedule.
- **Users:** Staff (mark/request), Manager (approve/correct), Accountant (payroll), Owner.
- **Functionality:** check-in/out (method **[OPEN]**), shifts/rosters, leave types & balances, approval workflow, holidays, late/early/overtime, correction with reason & audit. **[PROPOSED]**
- **Data:** shift, attendance record, leave type/balance/request, holidays.
- **Dependencies:** Staff, Scheduling, Payroll.
- **Questions:** Q-ATT-1 (how is attendance captured today: register, biometric, app? **GPS/selfie raises privacy issues — to be decided**), Q-ATT-2 (leave types/allowances/carry-over), Q-ATT-3 (shift patterns, weekly off), Q-ATT-4 (late-mark rules & pay impact), Q-ATT-5 (overtime/compensatory off), Q-ATT-6 (festival/holiday calendar — "Onam" appears in stock sheets).

## 13. Complaints and reviews
- **Purpose:** Resolve problems and gather feedback fairly. **[CONFIRMED]**
- **Users:** Customer (submit), Manager (resolve), Owner (oversee/approve compensation), Customer Experience Agent.
- **Functionality:** complaint lifecycle (new → acknowledged → investigating → resolved → closed/reopened), category, link to booking/staff/service, evidence (photos with consent), resolution actions (redo service, discount, refund — **approval required**), SLA timers, trend analysis; reviews (rating + text) collected from **all** customers; public-review link policy per §4 of `CLIENT_REQUIREMENTS.md`. **[PROPOSED]**
- **Data:** complaint, status history, resolution, compensation, review, rating, request log.
- **Dependencies:** Appointments, Staff, Billing (refunds), Customers, CX Agent, Churn.
- **Questions:** Q-CX-1 (**review routing rule — confirm fair approach vs. ≤3/≥4 gating**), Q-CX-2 (Google Business profile per branch — links), Q-CX-3 (complaint SLAs, escalation, compensation limits), Q-CX-4 (salon policy documents for resolution guidance), Q-CX-5 (when to request a review — after payment? delay?), Q-CX-6 (can staff see ratings about them?), Q-CX-7 (are complaints from non-registered/walk-in customers captured?).

## 14. Reports and analytics
- **Purpose:** Decisions for owner and managers. **[CONFIRMED]** consolidated & branch reports, staff performance.
- **Users:** Owner, Manager, Accountant.
- **Functionality (proposed KPI set):** revenue (daily/month, by branch/service/category/staff), bookings & utilisation, avg bill value, new vs. repeat customers, retention, no-show/cancel rate, waiting time, service duration vs. plan, consumable cost per service & usage variance vs. mapping, stock value/low stock/expiry, retail sales & shrinkage (CV accuracy), expenses vs. revenue, payroll cost %, attendance/leave, complaints (volume, time-to-resolve), rating trend, churn risk list. Export (CSV/PDF), scheduled reports.
- **Data:** read models/aggregates over all modules.
- **Dependencies:** all.
- **Questions:** Q-RPT-1 (which reports exist today — owner's real monthly review?), Q-RPT-2 (KPI definitions and targets), Q-RPT-3 (statutory/accountant reports needed: GST summary, payroll registers?), Q-RPT-4 (report delivery: in-app, email, WhatsApp?).

## 15. AI agents and orchestration
- **Purpose:** Proactive recommendations across modules. **[CONFIRMED]** Inventory, Scheduling, Quality, Customer Experience Agents + Orchestrator (monitors, optimises, checks readiness/quality, analyses reviews/complaints; Orchestrator coordinates, resolves conflicts, produces unified recommendations).
- **Users:** Owner/Manager (consume/approve); system.
- **Proposed responsibilities:**
  | Agent | Inputs | Outputs (recommend/draft only) |
  |---|---|---|
  | Inventory | stock ledger, mapping, sales velocity, lead times, CV discrepancies | low-stock alerts, draft purchase list, variance explanations |
  | Scheduling | bookings, availability, durations, queue | slot suggestions, staff reallocation, delay alerts |
  | Quality | service completion data, usage variance, complaints, readiness checks | quality issues flagged (e.g. under/over-use of product, repeated redo) — **definition of "service readiness" is unclear → Q-AI-2** |
  | Customer Experience | reviews, complaints, policy docs | classified feedback, response drafts, escalation |
  | Orchestrator | all agent outputs | deduplicated, prioritised, conflict-resolved recommendations; routes to approver |
- **Principles:** tool-using agents with **explicit tool allow-lists**; every recommendation logged with inputs, reasoning summary, outcome (approved/rejected); no autonomous financial, payroll, refund or stock-adjustment actions; per-branch authorisation applies to agents too. **[PROPOSED]**
- **Dependencies:** Modules 5, 7–10, 13, data quality (garbage in → garbage out).
- **Questions:** Q-AI-1 (which actions may ever be auto-executed?), Q-AI-2 (define "Quality Agent: service readiness"), Q-AI-3 (language: English only or Malayalam customer feedback?), Q-AI-4 (consent to use customer data with external LLMs), Q-AI-5 (budget for LLM/API usage), Q-AI-6 (how is agent success measured?).

## 16. Customer churn prediction
- **Purpose:** Identify customers likely to stop visiting so the salon can intervene. **[CONFIRMED]** need (infographic M12).
- **Users:** Owner/Manager; Customer Experience Agent.
- **Functionality:** churn definition, per-customer risk score and reasons (visit gap vs. personal cadence, spend trend, complaints, rating, service mix, member status), segments, suggested win-back action (human-approved), measurement of intervention effect. **[PROPOSED]** start with transparent rules (e.g. recency vs. expected interval) before ML.
- **Data:** ≥ 12–24 months of visit/invoice history ideally; labelled churn.
- **Dependencies:** Customers, Billing, Appointments, Complaints/Reviews; needs history that **does not yet exist in any asset**.
- **Questions:** Q-CHN-1 (what is "churn" for this salon: no visit in N days? service-dependent), Q-CHN-2 (is there historic customer/visit data to import?), Q-CHN-3 (permission for marketing contact; channels), Q-CHN-4 (budget for win-back offers). **Cold-start note:** a predictive model is not meaningful until months of SalonOS data accumulate; ship rules-based first.
