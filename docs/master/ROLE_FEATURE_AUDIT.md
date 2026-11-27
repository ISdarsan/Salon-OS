# Role Feature Audit

Date: 2026-11-27

This audit comes from the frontend navigation, route guards, FastAPI routes, permission bundles and the role matrix in `backend/tests/authz/role_bundles.json` and `backend/tests/authz/role_matrix.json`. It does not claim that every screen was opened in a browser. Browser and live-stack checks are marked accordingly.

## Owner (Admin)

| Feature | Screen | API route | Permission | Branch scope | Status | How checked |
|---|---|---|---|---|---|---|
| Today | `/owner` dashboard | `/today`, appointments, attendance | appointment.read, attendance.read | All branches; branch filter | Partly built | Code review; focused API test |
| Branch list/create/edit/hours/closures | `/branches` | `/branches`, `/branches/{id}`, `/branches/{id}/business-hours`, `/branches/{id}/closures` | branch.read/manage | All branches | Works | Unit/typecheck and focused API test |
| Users and access | `/access` | `/access/*` | user.manage/user.manage_staff | Organization-wide | Works | Frontend/unit and backend auth tests |
| Catalogue and prices | `/catalogue` | `/catalogue/*`, `/services/*` | catalogue.manage | All branches | Works | Route registry and unit tests |
| Bookings and walk-ins | `/bookings`, `/walk-ins` | `/appointments`, `/booking-requests` | appointment.* | All branches; filter | Works | Unit and real-stack specs; full run not repeated |
| Payroll and salaries | `/payroll` | `/payroll/*`, `/salaries` | payroll/salary permissions | All branches | Works | Existing unit specs |
| Leave/advance approvals | `/leave-approvals`, `/advances` | `/leave-requests`, `/advances/*` | leave.final, advance.approve | All branches | Works | Unit and backend workflow tests |
| Expenses and finance | `/expenses`, `/finance` | `/expenses/*`, `/finance/*` | expense.*, finance.configure | All branches | Works | Unit and backend workflow tests |
| Inventory and purchasing | `/inventory/*` | `/inventory/*`, `/stock/*`, `/purchase-orders/*` | inventory.* | All branches or selected branch | Works | Unit and backend tests |
| Reports and agents | `/reports`, `/agents`, `/cases` | `/reports/*`, `/agents/*`, `/scenario-cases/*` | report.*, agent.* | All branches or selected branch | Works | Unit tests |

Owner does not need My work personal pages. The menu and typed routes now exclude `/my/day`, `/my/leave`, `/my/advances`, `/my/payslips` and `/reports/me` because those routes require an employee role.

Suggested missing: a dedicated cross-branch management home; better branch readiness warnings inside the list. It already has more personal/self-service data than needed; remove any remaining role-independent personal links from future screens.

## Manager

| Feature | Screen | API route | Permission | Branch scope | Status | How checked |
|---|---|---|---|---|---|---|
| Today | `/branch` | `/today`, `/appointments`, `/attendance` | appointment.read, attendance.read | Own branch | Works | Dashboard unit test and Today API test |
| Reception, bookings and walk-ins | `/bookings`, `/walk-ins`, `/billing/new` | `/appointments/*`, `/invoices/*` | appointment.*, invoice.create | Own branch | Works | Unit and real-stack specs |
| Staff schedule | `/staff-schedules` | `/branches/{id}/schedules` | schedule.read/manage | Own branch | Works | Route/permission and unit tests |
| Leave first-level approval | `/leave-approvals` | `/leave-requests/{id}/decision` | leave.approve | Own branch | Works | Backend workflow tests |
| Expenses | `/expenses` | `/expenses/*` | expense.create/read | Own branch | Works | Unit/backend tests |
| Inventory usage/purchasing | `/inventory/*` | `/consumption/*`, `/stock/*`, `/purchase-orders/*` | inventory.consume/purchase/receive | Own branch | Works | Unit/backend tests |
| Complaints/reviews | `/complaints`, `/reviews` | `/complaints/*`, `/reviews/*` | complaint.*, review.* | Own branch | Works | Unit tests |
| Reports and margin | `/reports`, `/kpis` | `/reports/*` | report.* | Own branch | Works | Unit tests |
| Personal employee pages | `/my/day`, `/my/leave`, `/my/advances`, `/my/payslips`, `/reports/me` | matching self routes | self/employee permissions | Own records | Works | Employee-role route guard and unit tests |

Suggested missing: Manager payroll access is correctly absent; statutory or self-service employee functions should remain separate. Suggested to remove: broad audit access if no menu action relies on it.

## HR

| Feature | Screen | API route | Permission | Branch scope | Status | How checked |
|---|---|---|---|---|---|---|
| Home/Today | `/today` | `/today`, appointments, attendance | schedule/attendance/leave read | All branches | Partly built | Role unit test and focused Today API test |
| Staff and leave | `/team`, `/leave-approvals` | `/staff/*`, `/leave-requests/*` | staff/leave.* | All branches | Works | Authz registry and unit tests |
| Payroll preparation | `/payroll` | `/payroll/*`, `/salaries` | payroll.generate/review/read | All branches | Works | Unit/backend tests |
| Salary advances | `/advances` | `/advances/*` | advance.read/review | All branches | Works | Unit/backend tests |
| Attendance | `/attendance` | `/attendance/*` | attendance.correct/read | All branches | Works | Unit/backend tests |
| Staff reports | `/reports/staff` | `/reports/staff/*` | report.staff | All branches | Works | Unit tests |
| Personal employee pages | `/my/*`, `/reports/me` | matching self routes | employee permissions | Own records | Works | Employee-role guard |

HR is still included in the role-key and portal implementation. `/branches` remains available through branch permission, and `/today` is the proposed HR home. HR may review but not final approve where separation-of-duties permissions are enforced.

Suggested missing: a dedicated HR landing card for leave awaiting final decision and open payroll exceptions; a no-data state for pending items.

## Accountant

| Feature | Screen | API route | Permission | Branch scope | Status | How checked |
|---|---|---|---|---|---|---|
| Finance/collections | `/branches`, `/finance`, `/collections` | `/finance/*`, `/billing/summary`, `/reconciliations/*` | finance/cash/report permissions | All branches | Works | Unit/backend tests |
| Verify/pay expenses | `/expenses` | `/expenses/{id}/verify`, `/expenses/{id}/pay` | expense.verify/pay | All branches | Works | Unit/backend tests |
| Advance payment | `/advances` | `/advances/{id}/pay` | advance.pay/read | All branches | Works | Unit/backend tests |
| Payroll check/finalize/pay | `/payroll` | `/payroll/runs/*` | payroll.approve/finalize/pay/read | All branches | Works | Unit/backend tests |
| Operational read | branches, team, attendance, bookings, stock | matching read routes | read permissions | All branches | Works | Permission bundles and route matrix |
| Personal employee pages | `/my/*`, `/reports/me` | matching self routes | employee permissions | Own records | Works | Employee-role guard |

Accountant is no longer marked retired in the frontend role labels. It currently has `/branches` as landing. Suggested missing: a dedicated `/accountant` finance landing instead of branch-first navigation. It has no legal/tax values added.

## Staff

| Feature | Screen | API route | Permission | Branch scope | Status | How checked |
|---|---|---|---|---|---|---|
| My day/attendance/leave | `/my/day`, `/my/attendance`, `/my/leave` | `/me/staff`, `/attendance/*`, `/leave-requests/*` | appointment.progress, attendance.punch, leave.request | Own branch/records | Works | Unit route tests |
| My advances/payslip/performance | `/my/advances`, `/my/payslips`, `/reports/me` | `/advances/my`, `/payroll/my`, `/reports/me/performance` | advance.request, payroll.read_own, report.read_own | Own records | Works | Unit route tests |
| Own appointments/usage | `/schedule` or personal dashboard | `/appointments`, `/consumption/*` | appointment.progress, inventory.consume.own | Own appointments | Partly built | Existing unit tests; full browser not run |
| Personal notifications | `/notifications` | `/notifications/*` | notification.read | Own records | Works | Unit tests |

Staff is fixed to one branch in the role model. Reception and billing are not offered as a separate front-desk role.

## Customer

| Feature | Screen | API route | Permission/identity | Branch scope | Status | How checked |
|---|---|---|---|---|---|---|
| Customer home/services/book/history/profile/privacy | `/customer/*` | `/portal/*` | signed-in customer own identity | Own customer record | Partly built | Existing customer unit/browser specs |
| Public booking | `/b/:slug` | `/public/{slug}/*`, booking OTP routes | public narrow functions | Selected branch | Works | Public unit/browser specs |
| Manage booking | `/booking/:token` | `/booking-links/*`, public narrow functions | signed manage token | Booking itself | Works | Public unit/browser specs |
| Review | `/review/:token` | `/review-links/*` | single-use review token | Review itself | Works | Public unit/browser and review-link test |

Customer audit needs a full mobile/desktop pass with a new and returning customer. The public and portal screens exist and should reject staff/other-customer data. This pass is not complete yet.

## Public visitor

| Feature | Screen | API route | Permission | Branch scope | Status | How checked |
|---|---|---|---|---|---|---|
| Branch/service/stylist/slot catalogue | `/b/:slug` | `/public/{slug}/*` | public role/narrow SQL functions | Selected branch | Works | Public unit/browser specs |
| OTP request/check | `/b/:slug` | `/otp/*` | public, fake provider in development | Phone/address limited | Works | Backend public tests |
| Booking request | `/b/:slug` | `/public/*/booking-requests` | public narrow function | Selected branch | Works | Public tests |
| Manage signed link | `/booking/:token` | `/booking-links/*` | expiring HMAC link | Booking itself | Works | Public unit/browser specs |
| Public review | `/review/:token` | `/review-links/*` | expiring single-use link | Review itself | Works | Unit/browser specs |

Public visitor has no signed-in customer shell access.

## Prioritised missing and unclear items

1. **Customer portal defect pass not complete.** Open every customer and public screen at mobile and desktop widths, with a new and returning customer, and record broken/confusing states.
2. **Today view should be verified in a real browser** for Owner, Manager and HR, including branch filter and no-marked-yet/leave/present counts.
3. **HR dedicated items**: pending leave decisions and payroll exceptions.
4. **Accountant dedicated finance home**: a branch-first landing is usable but not focused.
5. **Front-desk role wording** remains in legacy migration/history screens and older tests; it is not offered to new accounts, but the legacy wording and migration tools need a final product-facing pass.
6. **Customer own-data isolation** needs a full cross-account browser attempt.

## Questions for the owner

1. Should HR use `/today` as its permanent home, or should it open a dedicated leave/payroll dashboard?
2. Should Accountant have a dedicated `/accountant` finance landing, or keep `/branches`?
3. Should the Owner have a dedicated all-branch morning view or keep the existing dashboard with the branch filter?
4. Which customer pages are highest priority for a mobile-first rework if defects are found?
5. Are Manager, HR and Accountant personal pages needed for every employee account, or should those pages remain Staff-only?
