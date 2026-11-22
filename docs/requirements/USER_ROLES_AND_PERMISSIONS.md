# User Roles and Permissions

Legend: **[CONFIRMED]** · **[PROPOSED]** · **[ASSUMPTION]** · **[OPEN]**.
Everything in the permission matrix below is **[PROPOSED]** unless marked; the client has confirmed the roles and their broad scope, not the detailed matrix.

---

> **Current model (owner decision T-93..T-100, migration 0014):** exactly three internal roles, **Owner, Manager and Staff**, plus the separate Customer portal account.
> Front desk and accounting duties are **technical permission add-ons** (`addon_billing_desk`, `addon_booking_desk` on Staff; `addon_financial_reports` on Manager), branch-scoped and granted by an Owner only. Accountant, Receptionist and front desk below are **retired legacy roles**: existing memberships keep working, nothing is converted automatically, and the Accountant is never converted. Only the Owner holds the discount, refund and price overrides. The sections below describe the earlier model and are kept for history.

## 1. Roles

| Role | Scope | Confirmed description |
|---|---|---|
| **Owner / Super Admin** (Central Admin) | Entire organisation, all branches | Manages multiple salons, switches branches, consolidated reports, approves key actions, configures system & users **[CONFIRMED]** |
| **Branch Admin / Manager** | Only assigned branch(es) | Daily operations, inventory & retail, billing & expenses, staff & payroll, branch-level reports **[CONFIRMED]** |
| **Accountant** | **[OPEN]** org-wide vs. branch-level | Named in the brief; infographic gives the Accountant a role in product-usage entry and finance. Responsibilities not described → Q-ROLE-1 |
| **Staff** | Own bookings/schedule/attendance in assigned branch(es) | View assigned bookings, confirm/update status, enter product usage, attendance & leave, work schedule **[CONFIRMED]** |
| **Customer** | Own data only | Register/login, browse services & staff, book/reschedule, reviews & complaints, history & invoices **[CONFIRMED]** |

**Receptionist (implemented in Phase 4 as a configurable role, not a fixed one):** the owner confirmed that a receptionist or an authorized manager confirms bookings. The role is data (branch or organization scope): bookings, walk-ins, confirmation, cancellation, availability and the branch calendar; no attendance, leave or payroll rights. **From Phase 6** the receptionist also bills and collects payment (confirmed): `invoice.read`, `invoice.create`, `payment.record`, `discount.apply`, `refund.approve`, `membership.read`, `membership.issue`. Not granted (unconfirmed, one data change away): invoice cancellation, price override, limit overrides, GST configuration, the daily collection report and cash count. The **accountant** reads invoices and collections of the branches they are assigned to (`invoice.read`, `report.financial`, `cash.reconcile`) and cannot create, pay or refund.

Additional system identity (non-human, **[PROPOSED]**): **AI Agent service identity** — least-privilege, read-mostly, writes only *recommendations/drafts*; consequential actions require a human approver.

### Role design principles **[PROPOSED]**
1. **Roles are assigned per branch via memberships**, not stored as a single global attribute. A person can be Manager at Adoor and Staff at Varkala.
2. **Deny by default.** No membership → no access.
3. **Owner-level actions require owner role** and are logged (branch creation, role changes, payroll finalisation, large stock write-offs).
4. **Separation of duties:** the person who records a stock adjustment, payroll entry or refund should not be the sole approver above a threshold (thresholds **[OPEN]**).
5. **Customers are not staff:** customer identities are separate from employee identities; an employee who is also a customer has two memberships.
6. **PII minimisation:** staff see only the customer data needed for the booking (e.g. name, phone, service history, allergy/skin notes), not financial or contact exports.

## 2. Permission matrix (proposed)

Legend: ✅ full · 🔶 limited (see note) · 👁 read only · ❌ none · ✔A = requires approval

| Capability | Owner | Branch Mgr | Accountant | Staff | Customer |
|---|---|---|---|---|---|
| Create/edit organisation, branches | ✅ | ❌ | ❌ | ❌ | ❌ |
| Create users / assign roles | ✅ | 🔶 staff in own branch | ❌ | ❌ | self-register |
| Switch branch context | ✅ all | 🔶 assigned only | 🔶 **[OPEN]** | ❌ | ❌ |
| Consolidated multi-branch reports | ✅ | ❌ | 🔶 **[OPEN]** | ❌ | ❌ |
| Branch reports | ✅ | ✅ own | ✅ **[OPEN]** | ❌ | ❌ |
| Service catalogue & base pricing | ✅ | 🔶 branch overrides if allowed | 👁 | 👁 | 👁 (public) |
| Service–product mapping | ✅ | 🔶 branch override | 👁 | 👁 | ❌ |
| Customer records | ✅ | ✅ own branch | 👁 minimal | 🔶 assigned customers | own only |
| Create/reschedule bookings | ✅ | ✅ | ❌ | 🔶 own bookings/status | ✅ own |
| Staff schedule/roster | ✅ | ✅ | 👁 | 👁 own | ❌ |
| Attendance entry/correction | ✅ | ✅ approve | 👁 | 🔶 mark own | ❌ |
| Leave request / approval | ✅ | ✅ approve | 👁 | request own | ❌ |
| Record product usage for a service | ✅ | ✅ | 🔶 **[OPEN]** | ✅ own services | ❌ |
| Consumable stock: receive/adjust/write-off | ✅ | ✅ (adjust ✔A over threshold) | 🔶 view/reconcile | ❌ (use only) | ❌ |
| Retail stock & CV verification | ✅ | ✅ verify discrepancies | 👁 | 🔶 capture shelf image | ❌ |
| Billing: create invoice, take payment | ✅ | ✅ | ✅ | 🔶 **[OPEN]** (front desk?) | pays own |
| Refund / discount override | ✅ | ✔A (limit) | ❌ | ❌ | request |
| Expenses: enter | ✅ | ✅ | ✅ | ❌ | ❌ |
| Expenses: approve | ✅ | 🔶 threshold | ✅ | ❌ | ❌ |
| Salary, advances, deductions: enter | ✅ | 🔶 propose | ✅ | ❌ | ❌ |
| Payroll: finalise/approve | ✅ | ❌ | ✔A (prepare) | ❌ | ❌ |
| See own payslip/advances | ✅ | ✅ | ✅ | ✅ own | ❌ |
| Complaints: view/resolve | ✅ | ✅ | 👁 | 🔶 involved only | create/view own |
| Compensation/refund for complaint | ✅ | ✔A | ❌ | ❌ | ❌ |
| Reviews: view/respond | ✅ | ✅ | 👁 | 👁 own | write own |
| AI agent recommendations: view | ✅ | ✅ own branch | 🔶 finance-relevant | ❌ | ❌ |
| AI recommendations: approve/execute | ✅ | ✅ within thresholds | ❌ | ❌ | ❌ |
| Audit log | ✅ | 🔶 own branch | 👁 financial | ❌ | ❌ |
| Export data | ✅ | 🔶 own branch, logged | 🔶 financial, logged | ❌ | own data |

## 3. Screens and information needs per role

Proposed screens only (no UI built in Phase 1). **[PROPOSED]**

### Owner
- **Group overview:** branch comparison (revenue, bookings, utilisation, stock alerts, complaints open), approvals queue (payroll, big adjustments, refunds, AI recommendations).
- **Branch switcher** (always visible) with an explicit "All branches" mode.
- Reports: revenue by branch/service/staff, expenses, payroll cost, inventory consumption vs. expected, churn risk, review trends.
- Admin: branches, users & roles, catalogue/pricing, mapping, membership rules, audit log, integrations.

### Branch Manager
- **Today board:** bookings by stylist/time, walk-ins, delays, no-shows, who's present/on leave.
- Inventory: low stock, expiring, usage variance, pending verifications, reorder drafts.
- Billing & cash-up, expenses, staff attendance/leave approvals, payroll inputs, complaints queue, branch reports.

### Accountant
- Invoices & payments, daily collections reconciliation, expense register, payroll preparation, advances/deductions ledger, tax summaries, month-end close, exports.

### Staff (mobile-first)
- My day (assigned bookings, customer notes, service steps), update status, **record product usage** (quick: pick service → default quantities prefilled → adjust), mark attendance, request leave, view roster/incentives/payslip.

### Customer (mobile-first)
- Browse services & prices (member vs. regular), pick staff/time, book/reschedule/cancel, history & invoices, complaints/feedback, membership status, notifications.

## 4. Branch switching requirements **[PROPOSED]**
- Branch context is explicit and always displayed; owner has **"All branches"** plus per-branch views.
- Branch context is **server-validated** per request; the UI selection is never trusted as authorisation.
- Users with one branch never see the switcher. Switching is logged for owner-level roles.
- Cross-branch staff (works at two branches) see a combined schedule but branch-labelled.

## 5. Open points on roles
Q-ROLE-1 accountant scope · Q-ROLE-2 can staff create invoices/collect payment (front desk) or is there a separate receptionist role? · Q-ROLE-3 do trainees/receptionists exist? · Q-ROLE-4 can managers set price overrides/discounts and up to what limit? · Q-ROLE-5 can one customer be linked across branches (single profile)? · Q-ROLE-6 approval thresholds (₹ amount) for adjustments/refunds/expenses.

## Phase 7 — inventory permissions (team decision T-65, revisable: roles are data)
`inventory.read`, `inventory.product.manage`, `inventory.supplier.manage`, `inventory.purchase.create`, `inventory.receive`, `inventory.adjust`, `inventory.consume`, `inventory.transfer`, `inventory.import.preview`, `inventory.import.approve`, `inventory.report`, `inventory.configure`. **Owner:** all. **Branch manager:** all except `configure`, `supplier.manage` and `import.approve`, for their branch. **Accountant:** `read` and `report` for assigned branches. **Receptionist, staff, customer:** none (a receptionist's retail sale still reaches stock through the configured posting rule, using billing rights only). Whether stylists may confirm usage is open (P7-01/P7-15).
