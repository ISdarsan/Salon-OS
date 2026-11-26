# 04 - Features, pages and API routes

Labels: **VERIFIED** (read in code or tests) or **INFERRED**. Status words: Done / Partial / UI only / Mock data / Missing.
Frontend is React 19 + Vite with react-router; there are **no Next.js server actions** (none exist; section 4).
No mock or placeholder data is shipped in the frontend: a search of `frontend/src` finds `mock` only in `src/test/setup.ts` and `src/test/utils.tsx` (VERIFIED).

## 1. Requirement status (target requirements from the audit brief)
| # | Requirement | Status | Evidence (file) |
|---|---|---|---|
| R1 | Multi-salon with strict separation | **Done** | forced RLS on all 95 `salonos` tables (`02-database.md`); `backend/app/db/session.py:70-75`; `tests/test_workflow_j_tenant_isolation.py`; hosted check 2026-11-26, made before the rotation postponement D-017; Stage 1 did not connect to any database (`docs/master/DECISIONS.md` D-014) |
| R1b | Admin switcher between salons/branches | **Partial** | branch switcher via `GET /context` and `/branches` (`frontend/src/pages/BranchesPage.tsx`); no separate organization switcher for one person in several organizations was found (INFERRED: `/me` lists memberships) |
| R2 | Roles Admin / Manager / HR+Accountant / Staff | **Partial** | `owner`, `branch_manager`, `accountant`, `staff`, plus `receptionist`, `customer` and add-on bundles (`backend/app/core/permissions.py:133-147`); HR only as `addon_hr`; no one-per-role limits (F5) |
| R3a | NO client accounts | **Missing (conflict)** | customers have accounts: `backend/app/services/portal_service.py:73` (`enroll`), `frontend/src/pages/portal/*`, role `customer` |
| R3b | Public booking without login | **Missing** | the only unauthenticated routes are `GET /health` and `GET /ready`; `portal_service.create_booking` calls `_require(ctx, org)` (`portal_service.py:333`) |
| R3c | Phone verification (OTP) | **Missing** | no OTP/verification code anywhere in `backend/app` or `frontend/src` (grep) |
| R3d | Booking pending until accepted | **Done** | `appointment_service.create_booking_request` always `PENDING`, `staff_id=None` (`appointment_service.py:634-660`); confirm needs staff action (`:725`) |
| R3e | No double booking | **Partial** | stylist conflict check at confirm (`check_stylist`, `appointment_service.py:227`) under an advisory lock (`repositories/scheduling.py:194`); no database exclusion constraint (`alembic/versions/..0003..py:18`); `confirm` skips the check when no stylist is set; PENDING holds no slot; unknown end times compare only an instant (`availability.py:43-53`) |
| R4 | Inventory in ml/units with movement history | **Done** | base units `g, ml, piece, kit` (`services/inventory_units.py:13`); append-only stock ledger (migration 0006) |
| R4b | Low-stock alerts | **Partial** | thresholds exist (`models/inventory.py`, `services/inventory_service.py`) and the Inventory agent reads them (`services/agents/business/inventory.py`); in-app notification only (`notification_service.py`); no email/SMS |
| R5 | Retail sales reduce stock | **Partial** | implemented, but only when the owner sets `retail_stock_posting` or someone posts manually (`consumption_service.py:862-872`); default is off (VERIFIED) |
| R6 | Camera shelf detection (Apache-2.0, not AGPL) | **Missing in the product** | research prototype only, outside the repo (`datasets/phase11/*`, git-ignored); torchvision Faster R-CNN; no backend or frontend code; weights licence open (P11-03). See `06` |
| R7a | Billing | **Done (GST/discount limits unset by default)** | `services/billing_service.py`, `billing_math.py`; invoices, payments, refunds, memberships, PDF; limits null until Admin sets them |
| R7b | Expenses | **Partial** | `services/expense_service.py`; Accountant cannot verify (F13); `allow_self_approval` setting exists (`expense_service.py:181`) |
| R7c | Reports | **Done** | `services/reporting/*` (financial, appointments, customers, inventory, staff, experience, insights); pages under `/reports` |
| R7d | Advances and payroll (15000-5000=10000) | **Partial** | `payroll_calc.py` proration and advance recovery in Decimal; limit per request only (F12); scheduled day with no record is absence (F10); approve/finalize/pay owner-only (F11) |
| R7e | Leave | **Partial** | single decision step PENDING -> APPROVED/REJECTED (`leave_service.py:169-171`), not manager-then-HR |
| R7f | Attendance | **Partial** | punch in/out, manual create, correction (`attendance_service.py:72-199`); geo columns exist, nothing collected |
| R7g | Performance | **Done** | `services/reporting/staff.py`, `/reports/me` |
| R7h | Churn | **Missing** | only a note that cards have no churn (`reporting/customers.py:332`); no at-risk detection |
| R8a | Reviews with shared Google link | **Partial** | review links and ratings exist (`review_service.py`); reviews need a customer account; link is not single-use/expiring |
| R8b | Rating <= 3 also opens a complaint | **Missing** | flagged only (`review_service.py:56,237`); a person must call `open_complaint` (`:538`) |
| R9 | Agents: Inventory, Scheduling, Quality, Customer Experience, Orchestrator, approvals, logs | **Done as a framework; partly shallow** | `services/agents/*`; see `06` |
| R10 | Geo attendance (later phase) | **Missing (as planned)** | columns only |
| R11 | Preferred stack Next.js, Supabase, FastAPI, LangGraph, Groq/Ollama | **Partial** | Supabase, FastAPI, Ollama yes; Next.js no (Vite); LangGraph no; Groq no (Gemini optional) |
| R12 | No facial recognition | **Done** | no face code anywhere (grep); vision prototype detects `product_unit` only |

## 2. Frontend pages: 76 rows = 68 routed staff/auth pages + 8 customer-portal routes (generated from `frontend/src/routes/routeObjects.tsx` and `paths.ts`)
Every page calls the real API through `frontend/src/services/*` (13 service files). Guards shown are UI-only; the API and RLS decide.

| Path | Component | File | Guard (UI permission) |
|---|---|---|---|
| `/login` | LoginPage | `pages/auth/LoginPage.tsx` | - |
| `/register` | RegisterPage | `pages/auth/RegisterPage.tsx` | - |
| `/no-access` | NoAccessPage | `pages/NoAccessPage.tsx` | - |
| `/branches` | BranchesPage | `pages/BranchesPage.tsx` | BRANCH_READ |
| `/catalogue` | CataloguePage | `pages/catalogue/CataloguePage.tsx` | CATALOGUE_READ |
| `/team` | TeamPage | `pages/team/TeamPage.tsx` | STAFF_READ |
| `/products` | ProductsPage | `pages/products/ProductsPage.tsx` | PRODUCT_READ |
| `/schedule` | SchedulePage | `pages/schedule/SchedulePage.tsx` | APPOINTMENT_READ |
| `/bookings` | BookingRequestsPage | `pages/schedule/BookingRequestsPage.tsx` | APPOINTMENT_CONFIRM |
| `/walk-ins` | WalkInsPage | `pages/schedule/WalkInsPage.tsx` | APPOINTMENT_CREATE |
| `/staff-schedules` | StaffSchedulesPage | `pages/workforce/StaffSchedulesPage.tsx` | SCHEDULE_READ |
| `/attendance` | AttendanceOverviewPage | `pages/workforce/AttendanceOverviewPage.tsx` | ATTENDANCE_READ |
| `/leave-approvals` | LeaveApprovalsPage | `pages/workforce/LeaveApprovalsPage.tsx` | LEAVE_READ |
| `/my/day` | MyDayPage | `pages/me/MyDayPage.tsx` | APPOINTMENT_PROGRESS |
| `/my/attendance` | MyAttendancePage | `pages/me/MyAttendancePage.tsx` | ATTENDANCE_PUNCH |
| `/my/leave` | MyLeavePage | `pages/me/MyLeavePage.tsx` | LEAVE_REQUEST |
| `/customer-portal` | PortalAdminPage | `pages/portal/PortalAdminPage.tsx` | CUSTOMER_LINK |
| `/access` | UsersAccessPage | `pages/access/UsersAccessPage.tsx` | USER_MANAGE_STAFF |
| `/access/legacy` | LegacyAccountsPage | `pages/access/LegacyAccountsPage.tsx` | USER_MANAGE |
| `/access/addons` | AddonsPage | `pages/access/AddonsPage.tsx` | USER_MANAGE |
| `/finance` | FinanceDashboardPage | `pages/finance/FinanceDashboardPage.tsx` | EXPENSE_READ |
| `/finance/settings` | FinanceSettingsPage | `pages/finance/FinanceAdminPages.tsx` | FINANCE_CONFIGURE |
| `/payroll` | PayrollPage | `pages/finance/PayrollPage.tsx` | PAYROLL_READ |
| `/payroll/runs/:runId` | PayrollRunPage | `pages/finance/PayrollRunPage.tsx` | PAYROLL_READ |
| `/payroll/salaries` | SalariesPage | `pages/finance/SalariesPage.tsx` | PAYROLL_READ |
| `/advances` | AdvancesPage | `pages/finance/AdvancesPage.tsx` | ADVANCE_READ |
| `/my/advances` | MyAdvancesPage | `pages/finance/MyFinancePages.tsx` | ADVANCE_REQUEST |
| `/my/payslips` | MyPayslipsPage | `pages/finance/MyFinancePages.tsx` | PAYROLL_READ_OWN |
| `/expenses` | ExpensesPage | `pages/finance/ExpensesPage.tsx` | EXPENSE_READ |
| `/expenses/categories` | ExpenseCategoriesPage | `pages/finance/FinanceAdminPages.tsx` | EXPENSE_CATEGORY_MANAGE |
| `/complaints` | ComplaintsPage | `pages/feedback/ComplaintsPage.tsx` | COMPLAINT_READ |
| `/reviews` | ReviewsPage | `pages/feedback/ReviewsPage.tsx` | REVIEW_READ |
| `/feedback/settings` | FeedbackSettingsPage | `pages/feedback/FeedbackSettingsPage.tsx` | FEEDBACK_CONFIGURE |
| `/reports` | ReportsOverviewRoute | `pages/reports/FamilyPages.tsx` / `ReportsOverviewPage.tsx` (route wrappers in `routes/routeObjects.tsx`) | REPORT_FINANCIAL |
| `/reports/financial` | FinancialReportRoute | `pages/reports/FamilyPages.tsx` / `ReportsOverviewPage.tsx` (route wrappers in `routes/routeObjects.tsx`) | REPORT_FINANCIAL |
| `/reports/appointments` | AppointmentsReportRoute | `pages/reports/FamilyPages.tsx` / `ReportsOverviewPage.tsx` (route wrappers in `routes/routeObjects.tsx`) | REPORT_OPERATIONS |
| `/reports/customers` | CustomersReportRoute | `pages/reports/FamilyPages.tsx` / `ReportsOverviewPage.tsx` (route wrappers in `routes/routeObjects.tsx`) | REPORT_OPERATIONS |
| `/reports/inventory` | InventoryReportRoute | `pages/reports/FamilyPages.tsx` / `ReportsOverviewPage.tsx` (route wrappers in `routes/routeObjects.tsx`) | INVENTORY_REPORT |
| `/reports/staff` | StaffReportRoute | `pages/reports/FamilyPages.tsx` / `ReportsOverviewPage.tsx` (route wrappers in `routes/routeObjects.tsx`) | REPORT_STAFF |
| `/reports/experience` | ExperienceReportRoute | `pages/reports/FamilyPages.tsx` / `ReportsOverviewPage.tsx` (route wrappers in `routes/routeObjects.tsx`) | REVIEW_READ |
| `/reports/me` | AgentsPage | `pages/agents/AgentsPage.tsx` | REPORT_READ_OWN |
| `/reports/insights` | AgentsPage | `pages/agents/AgentsPage.tsx` | REPORT_INSIGHTS |
| `/agents` | AgentsPage | `pages/agents/AgentsPage.tsx` | AGENT_READ |
| `/agents/proposals` | AgentProposalsPage | `pages/agents/AgentProposalsPage.tsx` | AGENT_APPROVE |
| `/agents/runs/:runId` | AgentRunPage | `pages/agents/AgentRunPage.tsx` | AGENT_READ |
| `/billing/new` | PosPage | `pages/billing/PosPage.tsx` | INVOICE_CREATE |
| `/billing/invoices` | InvoicesPage | `pages/billing/InvoicesPage.tsx` | INVOICE_READ |
| `/billing/memberships` | MembershipPage | `pages/billing/MembershipPage.tsx` | MEMBERSHIP_ISSUE |
| `/billing/collections` | CollectionsPage | `pages/billing/CollectionsPage.tsx` | REPORT_FINANCIAL |
| `/billing/settings` | BillingSettingsPage | `pages/billing/BillingSettingsPage.tsx` | BILLING_CONFIGURE |
| `/inventory` | OverviewPage | `pages/inventory/OverviewPage.tsx` | INVENTORY_READ |
| `/inventory/products` | InventoryProductsPage | `pages/inventory/ProductsPage.tsx` | INVENTORY_READ |
| `/inventory/products/:productId` | ProductDetailPage | `pages/inventory/ProductDetailPage.tsx` | INVENTORY_READ |
| `/inventory/stock` | InventoryProductsPage | `pages/inventory/ProductsPage.tsx` | INVENTORY_READ |
| `/inventory/inward` | InwardPage | `pages/inventory/InwardPage.tsx` | INVENTORY_RECEIVE |
| `/inventory/outward` | OutwardPage | `see routeObjects.tsx` | INVENTORY_ADJUST |
| `/inventory/adjustments` | AdjustmentsPage | `see routeObjects.tsx` | INVENTORY_ADJUST |
| `/inventory/consumption` | ConsumptionPage | `pages/inventory/ConsumptionPage.tsx` | INVENTORY_CONSUME |
| `/inventory/suppliers` | SuppliersPage | `pages/inventory/SuppliersPage.tsx` | INVENTORY_READ |
| `/inventory/purchasing` | PurchasingPage | `pages/inventory/PurchasingPage.tsx` | INVENTORY_PURCHASE_CREATE |
| `/inventory/transfers` | TransfersPage | `pages/inventory/TransfersPage.tsx` | INVENTORY_TRANSFER |
| `/inventory/expiry` | ExpiryPage | `pages/inventory/ExpiryPage.tsx` | INVENTORY_READ |
| `/inventory/import` | ImportPage | `pages/inventory/ImportPage.tsx` | INVENTORY_IMPORT_PREVIEW |
| `/inventory/reports` | ReportsPage | `pages/inventory/ReportsPage.tsx` | INVENTORY_REPORT |
| `/inventory/settings` | InventorySettingsPage | `pages/inventory/InventorySettingsPage.tsx` | INVENTORY_CONFIGURE |
| `/book` | NotificationsPage | `pages/NotificationsPage.tsx` | NOTIFICATION_READ |
| `/notifications` | NotificationsPage | `pages/NotificationsPage.tsx` | NOTIFICATION_READ |
| `/unauthorized` | UnauthorizedPage | `pages/UnauthorizedPage.tsx` | - |
| `/customer-portal` | CustomerLayout child (Home, Services, Book, Appointments, History, Profile, Privacy, Feedback) | `src/pages/portal/` | role `customer` |
| `/customer-portal/services` | CustomerLayout child (Home, Services, Book, Appointments, History, Profile, Privacy, Feedback) | `src/pages/portal/` | role `customer` |
| `/customer-portal/book` | CustomerLayout child (Home, Services, Book, Appointments, History, Profile, Privacy, Feedback) | `src/pages/portal/` | role `customer` |
| `/customer-portal/appointments` | CustomerLayout child (Home, Services, Book, Appointments, History, Profile, Privacy, Feedback) | `src/pages/portal/` | role `customer` |
| `/customer-portal/history` | CustomerLayout child (Home, Services, Book, Appointments, History, Profile, Privacy, Feedback) | `src/pages/portal/` | role `customer` |
| `/customer-portal/profile` | CustomerLayout child (Home, Services, Book, Appointments, History, Profile, Privacy, Feedback) | `src/pages/portal/` | role `customer` |
| `/customer-portal/privacy` | CustomerLayout child (Home, Services, Book, Appointments, History, Profile, Privacy, Feedback) | `src/pages/portal/` | role `customer` |
| `/customer-portal/feedback` | CustomerLayout child (Home, Services, Book, Appointments, History, Profile, Privacy, Feedback) | `src/pages/portal/` | role `customer` |

## 3. API routes (all 317, from `backend/tests/authz/route_registry.json` and `role_matrix.json`)
Columns Owner to Cust. show what the code actually allows (Y) or denies (-). Source of truth: the registry test fails when a route is added without an entry.
Groups (route count): access 20, advances 9, agents 2 + agent-runs 5 + agent-proposals 5 + agent-llm 2, appointments 14, attendance 7, audit-logs 1, billing 2, booking-requests 1, branches 29, complaint-categories 3, complaints 8, consumption 4, context 1, customers 7, expense-categories 3, expenses 10, feedback-settings 3, finance 4, goods-receipts 1, health 1 + ready 1, inventory 13, invoices 8, leave-requests 4, leave-types 3, me 2, memberships 1, notifications 2, payroll 12, portal 31, portal-admin 10, product-groups 4, products 3, purchase-orders 4, reports 29, reviews 5, salaries 3, schedule-overrides 1, service-categories 3, service-mappings 5, services 7, staff 8, staff-designations 3, stock 3, suppliers 4, transfers 5, walk-ins 1.

| # | Method | Path (under `/api/v1`) | Action | Enforcement | Permission(s) | Level | Owner | Branch mgr | Recept. | Acct. | Staff | Cust. |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | GET | `/context` | View | authenticated | - | - | - | - | - | - | - | - |
| 2 | GET | `/health` | View | public | - | - | - | - | - | - | - | - |
| 3 | GET | `/me` | View | authenticated | - | - | - | - | - | - | - | - |
| 4 | POST | `/organizations/{organization_id}/access/delegations` | Create | route | user.manage | org | Y | - | - | - | - | - |
| 5 | POST | `/organizations/{organization_id}/access/delegations/revoke` | Cancel/Delete | route | user.manage | org | Y | - | - | - | - | - |
| 6 | GET | `/organizations/{organization_id}/access/legacy` | View | route | user.manage | org | Y | - | - | - | - | - |
| 7 | POST | `/organizations/{organization_id}/access/legacy/apply` | Approve/Execute | route | user.manage | org | Y | - | - | - | - | - |
| 8 | POST | `/organizations/{organization_id}/access/lookup` | View | route | user.manage, user.manage_staff | any | Y | - | - | - | - | - |
| 9 | POST | `/organizations/{organization_id}/access/memberships` | Create | route | user.manage, user.manage_staff | any | Y | - | - | - | - | - |
| 10 | POST | `/organizations/{organization_id}/access/memberships/{membership_id}/reactivate` | Edit | route | user.manage, user.manage_staff | any | Y | - | - | - | - | - |
| 11 | POST | `/organizations/{organization_id}/access/memberships/{membership_id}/revoke` | Cancel/Delete | route | user.manage, user.manage_staff | any | Y | - | - | - | - | - |
| 12 | POST | `/organizations/{organization_id}/access/memberships/{membership_id}/suspend` | Cancel/Delete | route | user.manage, user.manage_staff | any | Y | - | - | - | - | - |
| 13 | GET | `/organizations/{organization_id}/access/roles` | View | route | user.manage, user.manage_staff | any | Y | - | - | - | - | - |
| 14 | GET | `/organizations/{organization_id}/access/users` | View | route | user.manage, user.manage_staff | any | Y | - | - | - | - | - |
| 15 | GET | `/organizations/{organization_id}/access/users/{user_id}` | View | route | user.manage, user.manage_staff | any | Y | - | - | - | - | - |
| 16 | GET | `/organizations/{organization_id}/access/users/{user_id}/history` | View | route | user.manage | org | Y | - | - | - | - | - |
| 17 | POST | `/organizations/{organization_id}/access/users/{user_id}/reactivate` | Edit | route | user.manage, user.manage_staff | any | Y | - | - | - | - | - |
| 18 | POST | `/organizations/{organization_id}/access/users/{user_id}/revoke` | Cancel/Delete | route | user.manage, user.manage_staff | any | Y | - | - | - | - | - |
| 19 | POST | `/organizations/{organization_id}/access/users/{user_id}/suspend` | Cancel/Delete | route | user.manage, user.manage_staff | any | Y | - | - | - | - | - |
| 20 | GET | `/organizations/{organization_id}/access/addons` | View | route | user.manage | org | Y | - | - | - | - | - |
| 21 | GET | `/organizations/{organization_id}/access/addons/manager-reports` | View | route | user.manage | org | Y | - | - | - | - | - |
| 22 | POST | `/organizations/{organization_id}/access/addons` | Create | route | user.manage | org | Y | - | - | - | - | - |
| 23 | POST | `/organizations/{organization_id}/access/addons/revoke` | Cancel/Delete | route | user.manage | org | Y | - | - | - | - | - |
| 24 | GET | `/organizations/{organization_id}/advances` | View | route | advance.read | any | Y | Y | - | Y | - | - |
| 25 | POST | `/organizations/{organization_id}/advances` | Create | route | advance.request | any | Y | Y | - | - | Y | - |
| 26 | GET | `/organizations/{organization_id}/advances/export.csv` | Export/Report | route | advance.read | any | Y | Y | - | Y | - | - |
| 27 | GET | `/organizations/{organization_id}/advances/my` | View | route | advance.request | any | Y | Y | - | - | Y | - |
| 28 | GET | `/organizations/{organization_id}/advances/summary` | Export/Report | route | advance.read | any | Y | Y | - | Y | - | - |
| 29 | POST | `/organizations/{organization_id}/advances/{advance_id}/approve` | Approve/Execute | route | advance.approve | any | Y | Y | - | - | - | - |
| 30 | POST | `/organizations/{organization_id}/advances/{advance_id}/cancel` | Cancel/Delete | route | advance.approve, advance.request | any | Y | Y | - | - | Y | - |
| 31 | POST | `/organizations/{organization_id}/advances/{advance_id}/pay` | Approve/Execute | route | advance.pay | any | Y | Y | - | - | - | - |
| 32 | POST | `/organizations/{organization_id}/advances/{advance_id}/reject` | Approve/Execute | route | advance.approve | any | Y | Y | - | - | - | - |
| 33 | GET | `/organizations/{organization_id}/appointments` | View | route | appointment.progress, appointment.read, appointment.request | any | Y | Y | Y | - | Y | Y |
| 34 | POST | `/organizations/{organization_id}/appointments` | Create | route | appointment.confirm, appointment.create, appointment.request, appointment.update | any | Y | Y | Y | - | - | Y |
| 35 | GET | `/organizations/{organization_id}/appointments/{appointment_id}` | View | route | appointment.progress, appointment.read, appointment.request | any | Y | Y | Y | - | Y | Y |
| 36 | PATCH | `/organizations/{organization_id}/appointments/{appointment_id}` | Edit | route | appointment.progress, appointment.read, appointment.request | any | Y | Y | Y | - | Y | Y |
| 37 | POST | `/organizations/{organization_id}/appointments/{appointment_id}/assign` | Create | route | appointment.progress, appointment.read, appointment.request | any | Y | Y | Y | - | Y | Y |
| 38 | POST | `/organizations/{organization_id}/appointments/{appointment_id}/cancel` | Cancel/Delete | route | appointment.progress, appointment.read, appointment.request | any | Y | Y | Y | - | Y | Y |
| 39 | POST | `/organizations/{organization_id}/appointments/{appointment_id}/change-request` | Create | route | appointment.progress, appointment.read, appointment.request | any | Y | Y | Y | - | Y | Y |
| 40 | POST | `/organizations/{organization_id}/appointments/{appointment_id}/confirm` | Approve/Execute | route | appointment.progress, appointment.read, appointment.request | any | Y | Y | Y | - | Y | Y |
| 41 | GET | `/organizations/{organization_id}/appointments/{appointment_id}/history` | View | route | appointment.progress, appointment.read, appointment.request | any | Y | Y | Y | - | Y | Y |
| 42 | GET | `/organizations/{organization_id}/appointments/{appointment_id}/notes` | View | route | appointment.progress, appointment.read, appointment.request | any | Y | Y | Y | - | Y | Y |
| 43 | POST | `/organizations/{organization_id}/appointments/{appointment_id}/notes` | Create | route | appointment.progress, appointment.read, appointment.request | any | Y | Y | Y | - | Y | Y |
| 44 | POST | `/organizations/{organization_id}/appointments/{appointment_id}/reject` | Create | route | appointment.progress, appointment.read, appointment.request | any | Y | Y | Y | - | Y | Y |
| 45 | POST | `/organizations/{organization_id}/appointments/{appointment_id}/reschedule` | Create | route | appointment.progress, appointment.read, appointment.request | any | Y | Y | Y | - | Y | Y |
| 46 | POST | `/organizations/{organization_id}/appointments/{appointment_id}/status` | Create | route | appointment.progress, appointment.read, appointment.request | any | Y | Y | Y | - | Y | Y |
| 47 | GET | `/organizations/{organization_id}/attendance` | View | route | attendance.correct, attendance.punch, attendance.read | any | Y | Y | - | - | Y | - |
| 48 | POST | `/organizations/{organization_id}/attendance` | Create | route | attendance.correct, attendance.punch, attendance.read | any | Y | Y | - | - | Y | - |
| 49 | GET | `/organizations/{organization_id}/attendance/open` | View | route | attendance.correct, attendance.punch, attendance.read | any | Y | Y | - | - | Y | - |
| 50 | POST | `/organizations/{organization_id}/attendance/punch-in` | Create | route | attendance.correct, attendance.punch, attendance.read | any | Y | Y | - | - | Y | - |
| 51 | POST | `/organizations/{organization_id}/attendance/punch-out` | Create | route | attendance.correct, attendance.punch, attendance.read | any | Y | Y | - | - | Y | - |
| 52 | PATCH | `/organizations/{organization_id}/attendance/{record_id}` | Edit | route | attendance.correct, attendance.punch, attendance.read | any | Y | Y | - | - | Y | - |
| 53 | GET | `/organizations/{organization_id}/attendance/{record_id}/corrections` | View | route | attendance.correct, attendance.punch, attendance.read | any | Y | Y | - | - | Y | - |
| 54 | GET | `/organizations/{organization_id}/audit-logs` | View | route | audit.read | any | Y | Y | - | Y | - | - |
| 55 | GET | `/organizations/{organization_id}/billing/settings` | View | handler | invoice.create, invoice.read, membership.issue | any | Y | Y | Y | Y | - | - |
| 56 | PUT | `/organizations/{organization_id}/billing/settings` | Configure | service | billing.configure | org | Y | - | - | - | - | - |
| 57 | POST | `/organizations/{organization_id}/booking-requests` | Create | route | appointment.progress, appointment.read, appointment.request | any | Y | Y | Y | - | Y | Y |
| 58 | GET | `/organizations/{organization_id}/branches` | View | route | branch.read | any | Y | Y | Y | Y | Y | Y |
| 59 | POST | `/organizations/{organization_id}/branches` | Create | route | branch.manage | org | Y | - | - | - | - | - |
| 60 | GET | `/organizations/{organization_id}/branches/{branch_id}/availability` | View | route | appointment.confirm, appointment.create, appointment.request, appointment.update | any | Y | Y | Y | - | - | Y |
| 61 | GET | `/organizations/{organization_id}/branches/{branch_id}/billing/catalogue` | View | route | invoice.create | branch | Y | Y | Y | - | - | - |
| 62 | POST | `/organizations/{organization_id}/branches/{branch_id}/billing/reconciliations` | Create | route | cash.reconcile | branch | Y | Y | - | Y | - | - |
| 63 | GET | `/organizations/{organization_id}/branches/{branch_id}/billing/summary` | Export/Report | route | report.financial | branch | Y | Y | - | Y | - | - |
| 64 | GET | `/organizations/{organization_id}/branches/{branch_id}/billing/tax-settings` | View | route | invoice.create | branch | Y | Y | Y | - | - | - |
| 65 | PUT | `/organizations/{organization_id}/branches/{branch_id}/billing/tax-settings` | Configure | route | billing.configure | branch | Y | - | - | - | - | - |
| 66 | GET | `/organizations/{organization_id}/branches/{branch_id}/catalogue` | View | route | catalogue.read | branch | Y | Y | Y | Y | Y | Y |
| 67 | GET | `/organizations/{organization_id}/branches/{branch_id}/consumption/pending` | View | route | inventory.consume | branch | Y | Y | - | - | - | - |
| 68 | POST | `/organizations/{organization_id}/branches/{branch_id}/goods-receipts` | Create | route | inventory.receive | branch | Y | Y | - | - | - | - |
| 69 | POST | `/organizations/{organization_id}/branches/{branch_id}/inventory/imports/inspect` | Create | route | inventory.import.preview | branch | Y | Y | - | - | - | - |
| 70 | POST | `/organizations/{organization_id}/branches/{branch_id}/inventory/imports/preview` | Create | route | inventory.import.preview | branch | Y | Y | - | - | - | - |
| 71 | PUT | `/organizations/{organization_id}/branches/{branch_id}/inventory/products/{product_id}/settings` | Configure | route | inventory.product.manage | branch | Y | Y | - | - | - | - |
| 72 | POST | `/organizations/{organization_id}/branches/{branch_id}/invoices` | Create | route | invoice.create | branch | Y | Y | Y | - | - | - |
| 73 | POST | `/organizations/{organization_id}/branches/{branch_id}/invoices/preview` | Create | route | invoice.create | branch | Y | Y | Y | - | - | - |
| 74 | POST | `/organizations/{organization_id}/branches/{branch_id}/memberships` | Create | route | membership.issue | branch | Y | Y | Y | - | - | - |
| 75 | POST | `/organizations/{organization_id}/branches/{branch_id}/payroll/runs` | Create | route | payroll.generate | any | Y | Y | - | - | - | - |
| 76 | POST | `/organizations/{organization_id}/branches/{branch_id}/purchase-orders` | Create | route | inventory.purchase.create | branch | Y | Y | - | - | - | - |
| 77 | GET | `/organizations/{organization_id}/branches/{branch_id}/retail-products` | View | route | invoice.create | branch | Y | Y | Y | - | - | - |
| 78 | GET | `/organizations/{organization_id}/branches/{branch_id}/schedules` | View | handler | schedule.read | branch | Y | Y | Y | - | - | - |
| 79 | PATCH | `/organizations/{organization_id}/branches/{branch_id}/settings` | Configure | service | branch.manage | org | Y | - | - | - | - | - |
| 80 | POST | `/organizations/{organization_id}/branches/{branch_id}/stock/entries` | Create | service | inventory.adjust | branch | Y | Y | - | - | - | - |
| 81 | GET | `/organizations/{organization_id}/branches/{branch_id}/stylists` | View | route | appointment.confirm, appointment.create, appointment.request, appointment.update | any | Y | Y | Y | - | - | Y |
| 82 | POST | `/organizations/{organization_id}/branches/{branch_id}/transfers` | Create | route | inventory.transfer | branch | Y | Y | - | - | - | - |
| 83 | PUT | `/organizations/{organization_id}/branches/{branch_id}/variants/{variant_id}/override` | Edit | route | catalogue.manage | branch | Y | - | - | - | - | - |
| 84 | GET | `/organizations/{organization_id}/consumption` | View | route | inventory.consume, inventory.read, inventory.report | any | Y | Y | - | Y | - | - |
| 85 | POST | `/organizations/{organization_id}/consumption` | Approve/Execute | route | inventory.consume | any | Y | Y | - | - | - | - |
| 86 | GET | `/organizations/{organization_id}/consumption/preview` | View | route | inventory.consume | any | Y | Y | - | - | - | - |
| 87 | POST | `/organizations/{organization_id}/consumption/{consumption_id}/reverse` | Reverse | route | inventory.consume | any | Y | Y | - | - | - | - |
| 88 | GET | `/organizations/{organization_id}/customers` | View | route | appointment.read | any | Y | Y | Y | - | - | - |
| 89 | POST | `/organizations/{organization_id}/customers` | Create | route | appointment.confirm, appointment.create, appointment.request, appointment.update | any | Y | Y | Y | - | - | Y |
| 90 | POST | `/organizations/{organization_id}/customers/lookup` | View | route | appointment.create | any | Y | Y | Y | - | - | - |
| 91 | PATCH | `/organizations/{organization_id}/customers/{customer_id}` | Edit | route | appointment.confirm, appointment.create, appointment.request, appointment.update | any | Y | Y | Y | - | - | Y |
| 92 | POST | `/organizations/{organization_id}/customers/{customer_id}/associate` | Create | route | appointment.create | any | Y | Y | Y | - | - | - |
| 93 | GET | `/organizations/{organization_id}/customers/{customer_id}/invoices` | View | route | invoice.read | any | Y | Y | Y | Y | - | - |
| 94 | GET | `/organizations/{organization_id}/customers/{customer_id}/membership` | View | handler | invoice.create, membership.issue, membership.read | any | Y | Y | Y | - | - | - |
| 95 | GET | `/organizations/{organization_id}/expense-categories` | View | member | - | - | - | - | - | - | - | - |
| 96 | POST | `/organizations/{organization_id}/expense-categories` | Configure | route | expense.category.manage | org | Y | - | - | - | - | - |
| 97 | PUT | `/organizations/{organization_id}/expense-categories/{category_id}` | Configure | route | expense.category.manage | org | Y | - | - | - | - | - |
| 98 | GET | `/organizations/{organization_id}/expenses` | View | route | expense.approve, expense.approve_any, expense.create, expense.pay, expense.read | any | Y | Y | - | Y | - | - |
| 99 | POST | `/organizations/{organization_id}/expenses` | Create | route | expense.create | any | Y | Y | - | - | - | - |
| 100 | GET | `/organizations/{organization_id}/expenses/export.csv` | Export/Report | route | expense.approve, expense.approve_any, expense.create, expense.pay, expense.read | any | Y | Y | - | Y | - | - |
| 101 | GET | `/organizations/{organization_id}/expenses/{expense_id}` | View | route | expense.approve, expense.approve_any, expense.create, expense.pay, expense.read | any | Y | Y | - | Y | - | - |
| 102 | PUT | `/organizations/{organization_id}/expenses/{expense_id}` | Edit | route | expense.create | any | Y | Y | - | - | - | - |
| 103 | POST | `/organizations/{organization_id}/expenses/{expense_id}/approve` | Approve/Execute | route | expense.approve, expense.approve_any | any | Y | Y | - | - | - | - |
| 104 | POST | `/organizations/{organization_id}/expenses/{expense_id}/cancel` | Cancel/Delete | route | expense.approve, expense.approve_any, expense.create | any | Y | Y | - | - | - | - |
| 105 | POST | `/organizations/{organization_id}/expenses/{expense_id}/pay` | Approve/Execute | route | expense.pay | any | Y | Y | - | - | - | - |
| 106 | POST | `/organizations/{organization_id}/expenses/{expense_id}/reject` | Approve/Execute | route | expense.approve, expense.approve_any | any | Y | Y | - | - | - | - |
| 107 | POST | `/organizations/{organization_id}/expenses/{expense_id}/submit` | Edit | route | expense.create | any | Y | Y | - | - | - | - |
| 108 | GET | `/organizations/{organization_id}/finance/settings` | View | member | - | - | - | - | - | - | - | - |
| 109 | PUT | `/organizations/{organization_id}/finance/settings` | Configure | route | finance.configure | org | Y | - | - | - | - | - |
| 110 | PUT | `/organizations/{organization_id}/finance/settings/branches/{branch_id}` | Configure | route | finance.configure | org | Y | - | - | - | - | - |
| 111 | GET | `/organizations/{organization_id}/finance/summary` | Export/Report | route | advance.read, expense.read, payroll.read | any | Y | Y | - | Y | - | - |
| 112 | GET | `/organizations/{organization_id}/goods-receipts` | View | route | inventory.purchase.create, inventory.read, inventory.receive, inventory.report | any | Y | Y | - | Y | - | - |
| 113 | GET | `/organizations/{organization_id}/inventory/branches` | View | route | inventory.read, inventory.report, inventory.transfer | any | Y | Y | - | Y | - | - |
| 114 | GET | `/organizations/{organization_id}/inventory/imports` | View | route | inventory.import.approve, inventory.import.preview | any | Y | Y | - | - | - | - |
| 115 | GET | `/organizations/{organization_id}/inventory/imports/{batch_id}` | View | route | inventory.import.approve, inventory.import.preview | any | Y | Y | - | - | - | - |
| 116 | POST | `/organizations/{organization_id}/inventory/imports/{batch_id}/approve` | Approve/Execute | route | inventory.import.approve | any | Y | - | - | - | - | - |
| 117 | POST | `/organizations/{organization_id}/inventory/imports/{batch_id}/reject` | Create | route | inventory.import.approve | any | Y | - | - | - | - | - |
| 118 | GET | `/organizations/{organization_id}/inventory/overview` | View | route | inventory.product.manage, inventory.read, inventory.report | any | Y | Y | - | Y | - | - |
| 119 | GET | `/organizations/{organization_id}/inventory/products` | View | route | inventory.product.manage, inventory.read, inventory.report | any | Y | Y | - | Y | - | - |
| 120 | GET | `/organizations/{organization_id}/inventory/products/{product_id}` | View | route | inventory.product.manage, inventory.read, inventory.report | any | Y | Y | - | Y | - | - |
| 121 | GET | `/organizations/{organization_id}/inventory/products/{product_id}/profile` | View | route | inventory.product.manage, inventory.read, inventory.report | any | Y | Y | - | Y | - | - |
| 122 | PUT | `/organizations/{organization_id}/inventory/products/{product_id}/profile` | Edit | service | inventory.product.manage | branch | Y | Y | - | - | - | - |
| 123 | GET | `/organizations/{organization_id}/inventory/reports/movements` | Export/Report | route | inventory.report | any | Y | Y | - | Y | - | - |
| 124 | GET | `/organizations/{organization_id}/inventory/settings` | View | route | inventory.adjust, inventory.configure, inventory.consume, inventory.read, inventory.report, invoice.create | any | Y | Y | Y | Y | - | - |
| 125 | PUT | `/organizations/{organization_id}/inventory/settings` | Configure | service | inventory.configure | org | Y | - | - | - | - | - |
| 126 | GET | `/organizations/{organization_id}/invoices` | View | route | invoice.read | any | Y | Y | Y | Y | - | - |
| 127 | GET | `/organizations/{organization_id}/invoices/{invoice_id}` | View | route | invoice.read | any | Y | Y | Y | Y | - | - |
| 128 | POST | `/organizations/{organization_id}/invoices/{invoice_id}/cancel` | Cancel/Delete | route | invoice.read | any | Y | Y | Y | Y | - | - |
| 129 | POST | `/organizations/{organization_id}/invoices/{invoice_id}/payments` | Create | route | invoice.read | any | Y | Y | Y | Y | - | - |
| 130 | GET | `/organizations/{organization_id}/invoices/{invoice_id}/pdf` | Export/Report | route | invoice.read | any | Y | Y | Y | Y | - | - |
| 131 | POST | `/organizations/{organization_id}/invoices/{invoice_id}/refunds` | Create | route | invoice.read | any | Y | Y | Y | Y | - | - |
| 132 | GET | `/organizations/{organization_id}/invoices/{invoice_id}/stock` | View | route | inventory.adjust, inventory.read, invoice.read | any | Y | Y | Y | Y | - | - |
| 133 | POST | `/organizations/{organization_id}/invoices/{invoice_id}/stock-posting` | Approve/Execute | service | inventory.adjust | branch | Y | Y | - | - | - | - |
| 134 | GET | `/organizations/{organization_id}/leave-requests` | View | route | leave.approve, leave.read, leave.request | any | Y | Y | - | - | Y | - |
| 135 | POST | `/organizations/{organization_id}/leave-requests` | Create | route | leave.approve, leave.read, leave.request | any | Y | Y | - | - | Y | - |
| 136 | POST | `/organizations/{organization_id}/leave-requests/{request_id}/cancel` | Cancel/Delete | route | leave.approve, leave.read, leave.request | any | Y | Y | - | - | Y | - |
| 137 | POST | `/organizations/{organization_id}/leave-requests/{request_id}/decision` | Approve/Execute | route | leave.approve, leave.read, leave.request | any | Y | Y | - | - | Y | - |
| 138 | GET | `/organizations/{organization_id}/leave-types` | View | member | - | - | - | - | - | - | - | - |
| 139 | POST | `/organizations/{organization_id}/leave-types` | Create | handler | leave.manage | org | Y | - | - | - | - | - |
| 140 | PATCH | `/organizations/{organization_id}/leave-types/{type_id}` | Edit | handler | leave.manage | org | Y | - | - | - | - | - |
| 141 | GET | `/organizations/{organization_id}/me/staff` | View | self | - | - | - | - | - | - | - | - |
| 142 | POST | `/organizations/{organization_id}/memberships/{card_id}/revoke` | Cancel/Delete | service | membership.manage | branch | Y | Y | - | - | - | - |
| 143 | GET | `/organizations/{organization_id}/notifications` | View | route | notification.read | any | Y | Y | Y | Y | Y | Y |
| 144 | POST | `/organizations/{organization_id}/notifications/{notification_id}/read` | Create | route | notification.read | any | Y | Y | Y | Y | Y | Y |
| 145 | POST | `/organizations/{organization_id}/payroll/lines/{line_id}/adjustments` | Reverse | route | payroll.finalize | any | Y | - | - | - | - | - |
| 146 | GET | `/organizations/{organization_id}/payroll/my` | View | route | payroll.read_own | any | Y | Y | - | - | Y | - |
| 147 | GET | `/organizations/{organization_id}/payroll/runs` | View | route | payroll.read | any | Y | Y | - | Y | - | - |
| 148 | GET | `/organizations/{organization_id}/payroll/runs/{run_id}` | View | route | payroll.read | any | Y | Y | - | Y | - | - |
| 149 | POST | `/organizations/{organization_id}/payroll/runs/{run_id}/approve` | Approve/Execute | route | payroll.approve | any | Y | - | - | - | - | - |
| 150 | GET | `/organizations/{organization_id}/payroll/runs/{run_id}/export.csv` | Export/Report | route | payroll.read | any | Y | Y | - | Y | - | - |
| 151 | POST | `/organizations/{organization_id}/payroll/runs/{run_id}/finalize` | Approve/Execute | route | payroll.finalize | any | Y | - | - | - | - | - |
| 152 | POST | `/organizations/{organization_id}/payroll/runs/{run_id}/pay` | Approve/Execute | route | payroll.pay | any | Y | - | - | - | - | - |
| 153 | GET | `/organizations/{organization_id}/payroll/runs/{run_id}/payments` | View | route | payroll.read | any | Y | Y | - | Y | - | - |
| 154 | POST | `/organizations/{organization_id}/payroll/lines/{line_id}/payments` | Approve/Execute | route | payroll.pay | any | Y | - | - | - | - | - |
| 155 | POST | `/organizations/{organization_id}/payroll/runs/{run_id}/reject` | Approve/Execute | route | payroll.approve | any | Y | - | - | - | - | - |
| 156 | POST | `/organizations/{organization_id}/payroll/runs/{run_id}/submit` | Approve/Execute | route | payroll.review | any | Y | Y | - | - | - | - |
| 157 | GET | `/organizations/{organization_id}/portal-admin/consent-versions` | View | service | privacy.manage | org | Y | - | - | - | - | - |
| 158 | POST | `/organizations/{organization_id}/portal-admin/consent-versions` | Create | service | privacy.manage | org | Y | - | - | - | - | - |
| 159 | POST | `/organizations/{organization_id}/portal-admin/consent-versions/{version_id}/publish` | Approve/Execute | service | privacy.manage | org | Y | - | - | - | - | - |
| 160 | POST | `/organizations/{organization_id}/portal-admin/consent-versions/{version_id}/retire` | Cancel/Delete | service | privacy.manage | org | Y | - | - | - | - | - |
| 161 | GET | `/organizations/{organization_id}/portal-admin/link-requests` | View | service | customer.link | any | Y | Y | Y | - | - | - |
| 162 | POST | `/organizations/{organization_id}/portal-admin/link-requests/{request_id}/decision` | Approve/Execute | service | customer.link | any | Y | Y | Y | - | - | - |
| 163 | GET | `/organizations/{organization_id}/portal-admin/privacy-requests` | View | service | privacy.read | org | Y | - | - | - | - | - |
| 164 | POST | `/organizations/{organization_id}/portal-admin/privacy-requests/{request_id}/decision` | Approve/Execute | service | privacy.manage | org | Y | - | - | - | - | - |
| 165 | GET | `/organizations/{organization_id}/portal-admin/settings` | View | service | customer.link, organization.manage | any | Y | Y | Y | - | - | - |
| 166 | PUT | `/organizations/{organization_id}/portal-admin/settings` | Configure | service | organization.manage | org | Y | - | - | - | - | - |
| 167 | GET | `/organizations/{organization_id}/portal/appointments` | View | route | appointment.request | any | - | - | - | - | - | Y |
| 168 | GET | `/organizations/{organization_id}/portal/appointments/{appointment_id}` | View | route | appointment.request | any | - | - | - | - | - | Y |
| 169 | POST | `/organizations/{organization_id}/portal/appointments/{appointment_id}/change-requests` | Create | route | appointment.request | any | - | - | - | - | - | Y |
| 170 | POST | `/organizations/{organization_id}/portal/appointments/{appointment_id}/withdraw` | Cancel/Delete | route | appointment.request | any | - | - | - | - | - | Y |
| 171 | GET | `/organizations/{organization_id}/portal/availability` | View | route | appointment.request | any | - | - | - | - | - | Y |
| 172 | POST | `/organizations/{organization_id}/portal/bookings` | Create | route | appointment.request | any | - | - | - | - | - | Y |
| 173 | GET | `/organizations/{organization_id}/portal/branches` | View | route | appointment.request | any | - | - | - | - | - | Y |
| 174 | GET | `/organizations/{organization_id}/portal/branches/{branch_id}/stylists` | View | route | appointment.request | any | - | - | - | - | - | Y |
| 175 | GET | `/organizations/{organization_id}/portal/catalogue` | View | route | appointment.request | any | - | - | - | - | - | Y |
| 176 | GET | `/organizations/{organization_id}/portal/consents` | View | route | privacy.request | any | - | - | - | - | - | Y |
| 177 | POST | `/organizations/{organization_id}/portal/consents` | Create | route | privacy.request | any | - | - | - | - | - | Y |
| 178 | GET | `/organizations/{organization_id}/portal/me` | View | route | appointment.request | any | - | - | - | - | - | Y |
| 179 | GET | `/organizations/{organization_id}/portal/my-data` | View | route | privacy.request | any | - | - | - | - | - | Y |
| 180 | GET | `/organizations/{organization_id}/portal/privacy-requests` | View | route | privacy.request | any | - | - | - | - | - | Y |
| 181 | POST | `/organizations/{organization_id}/portal/privacy-requests` | Create | route | privacy.request | any | - | - | - | - | - | Y |
| 182 | POST | `/organizations/{organization_id}/portal/privacy-requests/{request_id}/cancel` | Cancel/Delete | route | privacy.request | any | - | - | - | - | - | Y |
| 183 | GET | `/organizations/{organization_id}/portal/profile` | View | route | appointment.request | any | - | - | - | - | - | Y |
| 184 | PATCH | `/organizations/{organization_id}/portal/profile` | Edit | route | appointment.request | any | - | - | - | - | - | Y |
| 185 | GET | `/organizations/{organization_id}/product-groups` | View | route | product.read | any | Y | Y | - | Y | Y | - |
| 186 | POST | `/organizations/{organization_id}/product-groups` | Create | route | product.manage | org | Y | - | - | - | - | - |
| 187 | PATCH | `/organizations/{organization_id}/product-groups/{group_id}` | Edit | route | product.manage | org | Y | - | - | - | - | - |
| 188 | PUT | `/organizations/{organization_id}/product-groups/{group_id}/members` | Edit | route | product.manage | org | Y | - | - | - | - | - |
| 189 | GET | `/organizations/{organization_id}/products` | View | route | product.read | any | Y | Y | - | Y | Y | - |
| 190 | POST | `/organizations/{organization_id}/products` | Create | route | product.manage | org | Y | - | - | - | - | - |
| 191 | PATCH | `/organizations/{organization_id}/products/{product_id}` | Edit | route | product.manage | org | Y | - | - | - | - | - |
| 192 | GET | `/organizations/{organization_id}/purchase-orders` | View | route | inventory.purchase.create, inventory.read, inventory.receive, inventory.report | any | Y | Y | - | Y | - | - |
| 193 | GET | `/organizations/{organization_id}/purchase-orders/{po_id}` | View | route | inventory.purchase.create, inventory.read, inventory.receive, inventory.report | any | Y | Y | - | Y | - | - |
| 194 | POST | `/organizations/{organization_id}/purchase-orders/{po_id}/cancel` | Cancel/Delete | service | inventory.purchase.create | branch | Y | Y | - | - | - | - |
| 195 | POST | `/organizations/{organization_id}/purchase-orders/{po_id}/place` | Approve/Execute | service | inventory.purchase.create | branch | Y | Y | - | - | - | - |
| 196 | GET | `/organizations/{organization_id}/salaries` | View | route | payroll.read, salary.manage | any | Y | Y | - | Y | - | - |
| 197 | POST | `/organizations/{organization_id}/salaries` | Create | route | salary.manage | any | Y | - | - | - | - | - |
| 198 | POST | `/organizations/{organization_id}/salaries/{salary_id}/end` | Edit | route | salary.manage | any | Y | - | - | - | - | - |
| 199 | POST | `/organizations/{organization_id}/schedule-overrides/{override_id}/cancel` | Cancel/Delete | service | schedule.manage | branch | Y | Y | - | - | - | - |
| 200 | GET | `/organizations/{organization_id}/service-categories` | View | route | catalogue.read | any | Y | Y | Y | Y | Y | Y |
| 201 | POST | `/organizations/{organization_id}/service-categories` | Create | route | catalogue.manage | org | Y | - | - | - | - | - |
| 202 | PATCH | `/organizations/{organization_id}/service-categories/{category_id}` | Edit | route | catalogue.manage | org | Y | - | - | - | - | - |
| 203 | GET | `/organizations/{organization_id}/service-mappings` | View | route | mapping.read | any | Y | Y | - | Y | Y | - |
| 204 | POST | `/organizations/{organization_id}/service-mappings` | Create | route | mapping.manage | any | Y | - | - | - | - | - |
| 205 | PATCH | `/organizations/{organization_id}/service-mappings/{mapping_id}` | Edit | route | mapping.manage | any | Y | - | - | - | - | - |
| 206 | POST | `/organizations/{organization_id}/service-mappings/{mapping_id}/approve` | Approve/Execute | route | mapping.manage | any | Y | - | - | - | - | - |
| 207 | POST | `/organizations/{organization_id}/service-mappings/{mapping_id}/archive` | Cancel/Delete | route | mapping.manage | any | Y | - | - | - | - | - |
| 208 | GET | `/organizations/{organization_id}/services` | View | route | catalogue.read | any | Y | Y | Y | Y | Y | Y |
| 209 | POST | `/organizations/{organization_id}/services` | Create | route | catalogue.manage | org | Y | - | - | - | - | - |
| 210 | GET | `/organizations/{organization_id}/services/{service_id}` | View | route | catalogue.read | any | Y | Y | Y | Y | Y | Y |
| 211 | PATCH | `/organizations/{organization_id}/services/{service_id}` | Edit | route | catalogue.manage | org | Y | - | - | - | - | - |
| 212 | GET | `/organizations/{organization_id}/services/{service_id}/effective-mapping` | View | route | mapping.read | any | Y | Y | - | Y | Y | - |
| 213 | POST | `/organizations/{organization_id}/services/{service_id}/variants` | Create | route | catalogue.manage | org | Y | - | - | - | - | - |
| 214 | PATCH | `/organizations/{organization_id}/services/{service_id}/variants/{variant_id}` | Edit | route | catalogue.manage | org | Y | - | - | - | - | - |
| 215 | GET | `/organizations/{organization_id}/staff` | View | route | staff.read | any | Y | Y | Y | Y | - | - |
| 216 | POST | `/organizations/{organization_id}/staff` | Create | route | staff.manage, user.manage_staff | any | Y | - | - | - | - | - |
| 217 | GET | `/organizations/{organization_id}/staff-designations` | View | route | staff.read | any | Y | Y | Y | Y | - | - |
| 218 | POST | `/organizations/{organization_id}/staff-designations` | Create | route | staff.manage | org | Y | - | - | - | - | - |
| 219 | PATCH | `/organizations/{organization_id}/staff-designations/{designation_id}` | Edit | route | staff.manage | org | Y | - | - | - | - | - |
| 220 | GET | `/organizations/{organization_id}/staff/{staff_id}` | View | route | staff.read | any | Y | Y | Y | Y | - | - |
| 221 | PATCH | `/organizations/{organization_id}/staff/{staff_id}` | Edit | route | staff.manage, user.manage_staff | any | Y | - | - | - | - | - |
| 222 | PUT | `/organizations/{organization_id}/staff/{staff_id}/branches` | Edit | route | staff.manage, user.manage_staff | any | Y | - | - | - | - | - |
| 223 | PUT | `/organizations/{organization_id}/staff/{staff_id}/schedule` | Edit | service | schedule.manage | branch | Y | Y | - | - | - | - |
| 224 | POST | `/organizations/{organization_id}/staff/{staff_id}/schedule-overrides` | Create | service | schedule.manage | branch | Y | Y | - | - | - | - |
| 225 | PUT | `/organizations/{organization_id}/staff/{staff_id}/skills` | Edit | route | staff.manage, user.manage_staff | any | Y | - | - | - | - | - |
| 226 | GET | `/organizations/{organization_id}/stock/batches` | View | route | inventory.product.manage, inventory.read, inventory.report | any | Y | Y | - | Y | - | - |
| 227 | GET | `/organizations/{organization_id}/stock/movements` | View | route | inventory.product.manage, inventory.read, inventory.report | any | Y | Y | - | Y | - | - |
| 228 | POST | `/organizations/{organization_id}/stock/movements/{movement_id}/reverse` | Reverse | service | inventory.adjust | branch | Y | Y | - | - | - | - |
| 229 | GET | `/organizations/{organization_id}/suppliers` | View | route | inventory.purchase.create, inventory.read, inventory.receive, inventory.supplier.manage | any | Y | Y | - | Y | - | - |
| 230 | POST | `/organizations/{organization_id}/suppliers` | Create | service | inventory.supplier.manage | branch | Y | - | - | - | - | - |
| 231 | GET | `/organizations/{organization_id}/suppliers/{supplier_id}` | View | route | inventory.purchase.create, inventory.read, inventory.receive, inventory.supplier.manage | any | Y | Y | - | Y | - | - |
| 232 | PATCH | `/organizations/{organization_id}/suppliers/{supplier_id}` | Edit | service | inventory.supplier.manage | branch | Y | - | - | - | - | - |
| 233 | GET | `/organizations/{organization_id}/transfers` | View | route | inventory.read, inventory.report, inventory.transfer | any | Y | Y | - | Y | - | - |
| 234 | GET | `/organizations/{organization_id}/transfers/{transfer_id}` | View | route | inventory.transfer | any | Y | Y | - | - | - | - |
| 235 | POST | `/organizations/{organization_id}/transfers/{transfer_id}/cancel` | Cancel/Delete | service | inventory.transfer | branch | Y | Y | - | - | - | - |
| 236 | POST | `/organizations/{organization_id}/transfers/{transfer_id}/dispatch` | Approve/Execute | service | inventory.transfer | branch | Y | Y | - | - | - | - |
| 237 | POST | `/organizations/{organization_id}/transfers/{transfer_id}/receive` | Approve/Execute | service | inventory.transfer | branch | Y | Y | - | - | - | - |
| 238 | POST | `/organizations/{organization_id}/walk-ins` | Create | route | appointment.confirm, appointment.create, appointment.request, appointment.update | any | Y | Y | Y | - | - | Y |
| 239 | POST | `/portal/enroll` | Create | authenticated | - | - | - | - | - | - | - | - |
| 240 | GET | `/ready` | View | public | - | - | - | - | - | - | - | - |
| 241 | GET | `/organizations/{organization_id}/complaint-categories` | View | route | complaint.category.manage, complaint.log, complaint.read | any | Y | Y | - | - | - | - |
| 242 | POST | `/organizations/{organization_id}/complaint-categories` | Create | route | complaint.category.manage | any | Y | - | - | - | - | - |
| 243 | PATCH | `/organizations/{organization_id}/complaint-categories/{category_id}` | Edit | route | complaint.category.manage | any | Y | - | - | - | - | - |
| 244 | GET | `/organizations/{organization_id}/complaints` | View | route | complaint.read, complaint.read_involved | any | Y | Y | - | - | Y | - |
| 245 | POST | `/organizations/{organization_id}/complaints` | Create | route | complaint.log | any | Y | Y | - | - | - | - |
| 246 | GET | `/organizations/{organization_id}/complaints/summary` | View | route | complaint.read | any | Y | Y | - | - | - | - |
| 247 | GET | `/organizations/{organization_id}/complaints/{complaint_id}` | View | route | complaint.read, complaint.read_involved | any | Y | Y | - | - | Y | - |
| 248 | PATCH | `/organizations/{organization_id}/complaints/{complaint_id}` | Edit | route | complaint.manage | any | Y | Y | - | - | - | - |
| 249 | POST | `/organizations/{organization_id}/complaints/{complaint_id}/assign` | Edit | route | complaint.manage | any | Y | Y | - | - | - | - |
| 250 | POST | `/organizations/{organization_id}/complaints/{complaint_id}/messages` | Create | route | complaint.manage, complaint.note | any | Y | Y | - | - | Y | - |
| 251 | POST | `/organizations/{organization_id}/complaints/{complaint_id}/status` | Edit | route | complaint.manage, complaint.resolve | any | Y | Y | - | - | - | - |
| 252 | GET | `/organizations/{organization_id}/feedback-settings` | View | route | feedback.configure | any | Y | - | - | - | - | - |
| 253 | PUT | `/organizations/{organization_id}/feedback-settings` | Edit | route | feedback.configure | any | Y | - | - | - | - | - |
| 254 | PUT | `/organizations/{organization_id}/feedback-settings/branches/{branch_id}` | Edit | route | feedback.configure | any | Y | - | - | - | - | - |
| 255 | GET | `/organizations/{organization_id}/portal/complaint-categories` | View | route | complaint.submit | any | Y | - | - | - | - | Y |
| 256 | GET | `/organizations/{organization_id}/portal/complaints` | View | route | complaint.read_own | any | Y | - | - | - | - | Y |
| 257 | POST | `/organizations/{organization_id}/portal/complaints` | Create | route | complaint.submit | any | Y | - | - | - | - | Y |
| 258 | GET | `/organizations/{organization_id}/portal/complaints/{complaint_id}` | View | route | complaint.read_own | any | Y | - | - | - | - | Y |
| 259 | POST | `/organizations/{organization_id}/portal/complaints/{complaint_id}/messages` | Create | route | complaint.read_own | any | Y | - | - | - | - | Y |
| 260 | POST | `/organizations/{organization_id}/portal/complaints/{complaint_id}/reopen` | Edit | route | complaint.read_own | any | Y | - | - | - | - | Y |
| 261 | GET | `/organizations/{organization_id}/portal/review-link` | View | route | review.submit | any | Y | - | - | - | - | Y |
| 262 | GET | `/organizations/{organization_id}/portal/reviews` | View | route | review.read_own | any | Y | - | - | - | - | Y |
| 263 | POST | `/organizations/{organization_id}/portal/reviews` | Create | route | review.submit | any | Y | - | - | - | - | Y |
| 264 | GET | `/organizations/{organization_id}/portal/reviews/eligible` | View | route | review.submit | any | Y | - | - | - | - | Y |
| 265 | PATCH | `/organizations/{organization_id}/portal/reviews/{review_id}` | Edit | route | review.submit | any | Y | - | - | - | - | Y |
| 266 | POST | `/organizations/{organization_id}/portal/reviews/{review_id}/withdraw` | Edit | route | review.submit | any | Y | - | - | - | - | Y |
| 267 | GET | `/organizations/{organization_id}/reviews` | View | route | review.read, review.read_about_me | any | Y | Y | - | - | Y | - |
| 268 | GET | `/organizations/{organization_id}/reviews/{review_id}` | View | route | review.read, review.read_about_me | any | Y | Y | - | - | Y | - |
| 269 | POST | `/organizations/{organization_id}/reviews/{review_id}/complaint` | Create | route | complaint.log | any | Y | Y | - | - | - | - |
| 270 | POST | `/organizations/{organization_id}/reviews/{review_id}/moderate` | Edit | route | review.moderate | any | Y | Y | - | - | - | - |
| 271 | POST | `/organizations/{organization_id}/reviews/{review_id}/responses` | Create | route | review.respond | any | Y | Y | - | - | - | - |
| 272 | GET | `/organizations/{organization_id}/reports/appointments/exceptions` | View | route | report.operations | any | Y | Y | - | - | - | - |
| 273 | GET | `/organizations/{organization_id}/reports/appointments/peak-times` | View | route | report.operations | any | Y | Y | - | - | - | - |
| 274 | GET | `/organizations/{organization_id}/reports/appointments/summary` | View | route | report.operations | any | Y | Y | - | - | - | - |
| 275 | GET | `/organizations/{organization_id}/reports/customers/membership` | View | route | report.operations | any | Y | Y | - | - | - | - |
| 276 | GET | `/organizations/{organization_id}/reports/customers/retention` | View | route | report.operations | any | Y | Y | - | - | - | - |
| 277 | GET | `/organizations/{organization_id}/reports/customers/summary` | View | route | report.operations | any | Y | Y | - | - | - | - |
| 278 | GET | `/organizations/{organization_id}/reports/experience/complaints` | View | route | complaint.read, review.read | any | Y | Y | - | - | - | - |
| 279 | GET | `/organizations/{organization_id}/reports/experience/summary` | View | route | complaint.read, review.read | any | Y | Y | - | - | - | - |
| 280 | GET | `/organizations/{organization_id}/reports/experience/trends` | View | route | complaint.read, review.read | any | Y | Y | - | - | - | - |
| 281 | GET | `/organizations/{organization_id}/reports/financial/cancellations` | View | route | report.financial | any | Y | Y | - | Y | - | - |
| 282 | GET | `/organizations/{organization_id}/reports/financial/payments` | View | route | report.financial | any | Y | Y | - | Y | - | - |
| 283 | GET | `/organizations/{organization_id}/reports/financial/profitability` | View | route | report.financial | any | Y | Y | - | Y | - | - |
| 284 | GET | `/organizations/{organization_id}/reports/financial/receivables` | View | route | report.financial | any | Y | Y | - | Y | - | - |
| 285 | GET | `/organizations/{organization_id}/reports/financial/revenue-by-service` | View | route | report.financial | any | Y | Y | - | Y | - | - |
| 286 | GET | `/organizations/{organization_id}/reports/financial/summary` | View | route | report.financial | any | Y | Y | - | Y | - | - |
| 287 | GET | `/organizations/{organization_id}/reports/financial/tax` | View | route | report.financial | any | Y | Y | - | Y | - | - |
| 288 | GET | `/organizations/{organization_id}/reports/insights` | View | route | report.insights | any | Y | Y | - | - | - | - |
| 289 | GET | `/organizations/{organization_id}/reports/insights/settings` | View | route | report.insights | any | Y | Y | - | - | - | - |
| 290 | PUT | `/organizations/{organization_id}/reports/insights/settings/{rule_key}` | Configure | route | report.configure | org | Y | - | - | - | - | - |
| 291 | GET | `/organizations/{organization_id}/reports/inventory/consumption` | View | route | inventory.report | any | Y | Y | - | Y | - | - |
| 292 | GET | `/organizations/{organization_id}/reports/inventory/reorder` | View | route | inventory.report | any | Y | Y | - | Y | - | - |
| 293 | GET | `/organizations/{organization_id}/reports/inventory/summary` | View | route | inventory.report | any | Y | Y | - | Y | - | - |
| 294 | GET | `/organizations/{organization_id}/reports/inventory/wastage` | View | route | inventory.report | any | Y | Y | - | Y | - | - |
| 295 | GET | `/organizations/{organization_id}/reports/me/performance` | View | route | report.read_own | any | Y | Y | - | - | Y | - |
| 296 | GET | `/organizations/{organization_id}/reports/scope/{report_key}` | View | route | inventory.report, report.financial, report.insights, report.operations, report.read_own, report.staff, review.read | any | Y | Y | - | Y | Y | - |
| 297 | GET | `/organizations/{organization_id}/reports/staff/performance` | View | route | report.staff | any | Y | Y | - | - | - | - |
| 298 | GET | `/organizations/{organization_id}/reports/staff/trends` | View | route | report.staff | any | Y | Y | - | - | - | - |
| 299 | GET | `/organizations/{organization_id}/reports/{report_key}/export.csv` | Export/Report | route | report.export | any | Y | Y | - | Y | - | - |
| 300 | GET | `/organizations/{organization_id}/reports/{report_key}/export.pdf` | Export/Report | route | report.export | any | Y | Y | - | Y | - | - |
| 301 | GET | `/organizations/{organization_id}/agents` | View | route | agent.read, agent.run | any | Y | Y | - | - | - | - |
| 302 | GET | `/organizations/{organization_id}/agent-runs` | View | route | agent.read, agent.run | any | Y | Y | - | - | - | - |
| 303 | GET | `/organizations/{organization_id}/agent-runs/{run_id}` | View | route | agent.read, agent.run | any | Y | Y | - | - | - | - |
| 304 | POST | `/organizations/{organization_id}/agent-runs/{run_id}/execute` | Create | route | agent.read, agent.run | any | Y | Y | - | - | - | - |
| 305 | POST | `/organizations/{organization_id}/agent-runs/{run_id}/cancel` | Create | route | agent.read, agent.run | any | Y | Y | - | - | - | - |
| 306 | POST | `/organizations/{organization_id}/agent-runs/{run_id}/retry` | Create | route | agent.read, agent.run | any | Y | Y | - | - | - | - |
| 307 | POST | `/organizations/{organization_id}/branches/{branch_id}/agent-runs` | Create | route | agent.run | branch | Y | Y | - | - | - | - |
| 308 | GET | `/organizations/{organization_id}/agent-proposals` | View | route | agent.read, agent.run | any | Y | Y | - | - | - | - |
| 309 | POST | `/organizations/{organization_id}/agent-proposals/{proposal_id}/approve` | Approve/Execute | route | agent.approve | any | Y | Y | - | - | - | - |
| 310 | POST | `/organizations/{organization_id}/agent-proposals/{proposal_id}/reject` | Approve/Execute | route | agent.approve | any | Y | Y | - | - | - | - |
| 311 | PUT | `/organizations/{organization_id}/agents/{agent_key}/enablement` | Configure | route | agent.configure | org | Y | - | - | - | - | - |
| 312 | GET | `/organizations/{organization_id}/agent-llm` | View | route | agent.configure | org | Y | - | - | - | - | - |
| 313 | POST | `/organizations/{organization_id}/agent-llm/warmup` | Create | route | agent.configure | org | Y | - | - | - | - | - |
| 314 | GET | `/organizations/{organization_id}/agent-proposals/{proposal_id}/executions` | View | route | agent.read, agent.run | any | Y | Y | - | - | - | - |
| 315 | POST | `/organizations/{organization_id}/agent-proposals/{proposal_id}/execute` | Approve/Execute | route | agent.approve | any | Y | Y | - | - | - | - |
| 316 | GET | `/organizations/{organization_id}/branches/{branch_id}/business-hours` | View | service | branch.read | branch | Y | Y | Y | Y | Y | Y |
| 317 | PUT | `/organizations/{organization_id}/branches/{branch_id}/business-hours` | Configure | service | branch.manage | org | Y | - | - | - | - | - |


## 4. Server actions
None. The project has no Next.js server actions; all server logic is the FastAPI routes above.

## 5. Not implemented routes or pages implied by the requirements (Missing)
Public booking page and its API; phone OTP request/verify; signed booking-management link; churn list; review-link generation per visit; notification outbox worker; shelf upload and detection; business-hours management UI (the API stores hours, see `07-issues.md` HRS-01).
