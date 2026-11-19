# Role Rework: Endpoint and Action Inventory (current state)

> **Status: audit appendix, generated on 2026-11-18 from the real route table and a freshly migrated database. Nothing in the application was changed.** It supports [ROLE_REWORK_PROPOSAL.md](ROLE_REWORK_PROPOSAL.md).

> **After stage S-1:** this file is the audit-time snapshot. Exactly one route's protection changed: `GET /portal-admin/settings` (F-05) now needs `organization.manage` or `customer.link`, so Accountant, Staff and Customer no longer pass it. The machine-checked, maintained version of this inventory is `backend/tests/authz/route_registry.json`; every route is verified against the code by `backend/tests/test_authz_registry.py`.

**How to read it.** *Permission* is the key the route (or the service behind it) enforces. *Level*: **org** = needs an organisation-wide grant (a branch-only role fails it); **branch** = the permission at that branch or organisation-wide; **any** = the permission in any scope, after which the database narrows the rows to the caller's branches. *Class* is the kind of action (View, Create, Edit, Cancel/Delete, Approve/Execute, Reverse, Export/Report, Configure). The six role columns show which **current** roles pass the check: **O**wner, branch **M**anager, **R**eceptionist, **A**ccountant, **S**taff, **C**ustomer (`✓` passes, `–` refused, `·` no permission check applies). A passing role must also hold the right scope, and a database row-level policy then applies as a second, independent check. Classes are inferred from the HTTP method and handler name; permissions come from the route guards and from reading the service code.

**Totals:** 176 routes · 168 guarded by a named permission (32 of them only inside the service layer) · 8 with no named permission (public, self-only, or open to any member; see finding F-05 in the proposal).


## Health (2 routes)

| Method | Path | Class | Permission (any of) | Level | O | M | R | A | S | C | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|
| GET | `/health` | View | — | — | · | · | · | · | · | · | public |
| GET | `/ready` | View | — | — | · | · | · | · | · | · | public |

## Session (2 routes)

| Method | Path | Class | Permission (any of) | Level | O | M | R | A | S | C | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|
| GET | `/me` | View | — | — | · | · | · | · | · | · | any signed-in user (own identity only) |
| GET | `/context` | View | — | — | · | · | · | · | · | · | any signed-in user (own identity only) |

## Organisation and branches (3 routes)

| Method | Path | Class | Permission (any of) | Level | O | M | R | A | S | C | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|
| GET | `/branches` | View | `branch.read` | any | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | any scope; database row-level security narrows the rows |
| POST | `/branches` | Create | `branch.manage` | org | ✓ | – | – | – | – | – | organisation-wide grant required |
| GET | `/audit-logs` | View | `audit.read` | any | ✓ | ✓ | – | ✓ | – | – | any scope; database row-level security narrows the rows |

## Phase 3 · Service catalogue (11 routes)

| Method | Path | Class | Permission (any of) | Level | O | M | R | A | S | C | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|
| GET | `/service-categories` | View | `catalogue.read` | any | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | any scope; database row-level security narrows the rows |
| POST | `/service-categories` | Create | `catalogue.manage` | org | ✓ | – | – | – | – | – | organisation-wide grant required |
| PATCH | `/service-categories/{category_id}` | Edit | `catalogue.manage` | org | ✓ | – | – | – | – | – | organisation-wide grant required |
| GET | `/services` | View | `catalogue.read` | any | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | any scope; database row-level security narrows the rows |
| POST | `/services` | Create | `catalogue.manage` | org | ✓ | – | – | – | – | – | organisation-wide grant required |
| GET | `/services/{service_id}` | View | `catalogue.read` | any | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | any scope; database row-level security narrows the rows |
| PATCH | `/services/{service_id}` | Edit | `catalogue.manage` | org | ✓ | – | – | – | – | – | organisation-wide grant required |
| POST | `/services/{service_id}/variants` | Create | `catalogue.manage` | org | ✓ | – | – | – | – | – | organisation-wide grant required |
| PATCH | `/services/{service_id}/variants/{variant_id}` | Edit | `catalogue.manage` | org | ✓ | – | – | – | – | – | organisation-wide grant required |
| GET | `/branches/{branch_id}/catalogue` | View | `catalogue.read` | branch | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | at that branch, or organisation-wide |
| PUT | `/branches/{branch_id}/variants/{variant_id}/override` | Edit | `catalogue.manage` | branch | ✓ | – | – | – | – | – | at that branch, or organisation-wide |

## Phase 3 · Staff (9 routes)

| Method | Path | Class | Permission (any of) | Level | O | M | R | A | S | C | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|
| GET | `/staff-designations` | View | `staff.read` | any | ✓ | ✓ | ✓ | ✓ | – | – | any scope; database row-level security narrows the rows |
| POST | `/staff-designations` | Create | `staff.manage` | org | ✓ | – | – | – | – | – | organisation-wide grant required |
| PATCH | `/staff-designations/{designation_id}` | Edit | `staff.manage` | org | ✓ | – | – | – | – | – | organisation-wide grant required |
| GET | `/staff` | View | `staff.read` | any | ✓ | ✓ | ✓ | ✓ | – | – | any scope; database row-level security narrows the rows |
| POST | `/staff` | Create | `staff.manage` | org | ✓ | – | – | – | – | – | organisation-wide grant required |
| GET | `/staff/{staff_id}` | View | `staff.read` | any | ✓ | ✓ | ✓ | ✓ | – | – | any scope; database row-level security narrows the rows |
| PATCH | `/staff/{staff_id}` | Edit | `staff.manage` | org | ✓ | – | – | – | – | – | organisation-wide grant required |
| PUT | `/staff/{staff_id}/branches` | Edit | `staff.manage` | org | ✓ | – | – | – | – | – | organisation-wide grant required |
| PUT | `/staff/{staff_id}/skills` | Edit | `staff.manage` | org | ✓ | – | – | – | – | – | organisation-wide grant required |

## Phase 3 · Products and mappings (13 routes)

| Method | Path | Class | Permission (any of) | Level | O | M | R | A | S | C | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|
| GET | `/products` | View | `product.read` | any | ✓ | ✓ | – | ✓ | ✓ | – | any scope; database row-level security narrows the rows |
| POST | `/products` | Create | `product.manage` | org | ✓ | – | – | – | – | – | organisation-wide grant required |
| PATCH | `/products/{product_id}` | Edit | `product.manage` | org | ✓ | – | – | – | – | – | organisation-wide grant required |
| GET | `/product-groups` | View | `product.read` | any | ✓ | ✓ | – | ✓ | ✓ | – | any scope; database row-level security narrows the rows |
| POST | `/product-groups` | Create | `product.manage` | org | ✓ | – | – | – | – | – | organisation-wide grant required |
| PATCH | `/product-groups/{group_id}` | Edit | `product.manage` | org | ✓ | – | – | – | – | – | organisation-wide grant required |
| PUT | `/product-groups/{group_id}/members` | Edit | `product.manage` | org | ✓ | – | – | – | – | – | organisation-wide grant required |
| GET | `/service-mappings` | View | `mapping.read` | any | ✓ | ✓ | – | ✓ | ✓ | – | any scope; database row-level security narrows the rows |
| POST | `/service-mappings` | Create | `mapping.manage` | any | ✓ | – | – | – | – | – | any scope; database row-level security narrows the rows |
| PATCH | `/service-mappings/{mapping_id}` | Edit | `mapping.manage` | any | ✓ | – | – | – | – | – | any scope; database row-level security narrows the rows |
| POST | `/service-mappings/{mapping_id}/approve` | Approve/Execute | `mapping.manage` | any | ✓ | – | – | – | – | – | any scope; database row-level security narrows the rows |
| POST | `/service-mappings/{mapping_id}/archive` | Cancel/Delete | `mapping.manage` | any | ✓ | – | – | – | – | – | any scope; database row-level security narrows the rows |
| GET | `/services/{service_id}/effective-mapping` | View | `mapping.read` | any | ✓ | ✓ | – | ✓ | ✓ | – | any scope; database row-level security narrows the rows |

## Phase 4 · Appointments and customers (21 routes)

| Method | Path | Class | Permission (any of) | Level | O | M | R | A | S | C | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|
| GET | `/customers` | View | `appointment.read` | any | ✓ | ✓ | ✓ | – | – | – | any scope; database row-level security narrows the rows |
| POST | `/customers` | Create | `appointment.create`, `appointment.update`, `appointment.confirm`, `appointment.request` | any | ✓ | ✓ | ✓ | – | – | ✓ | any scope; database row-level security narrows the rows |
| PATCH | `/customers/{customer_id}` | Edit | `appointment.create`, `appointment.update`, `appointment.confirm`, `appointment.request` | any | ✓ | ✓ | ✓ | – | – | ✓ | any scope; database row-level security narrows the rows |
| GET | `/appointments` | View | `appointment.read`, `appointment.progress`, `appointment.request` | any | ✓ | ✓ | ✓ | – | ✓ | ✓ | any scope; database row-level security narrows the rows |
| GET | `/appointments/{appointment_id}` | View | `appointment.read`, `appointment.progress`, `appointment.request` | any | ✓ | ✓ | ✓ | – | ✓ | ✓ | any scope; database row-level security narrows the rows |
| GET | `/appointments/{appointment_id}/history` | View | `appointment.read`, `appointment.progress`, `appointment.request` | any | ✓ | ✓ | ✓ | – | ✓ | ✓ | any scope; database row-level security narrows the rows |
| GET | `/appointments/{appointment_id}/notes` | View | `appointment.read`, `appointment.progress`, `appointment.request` | any | ✓ | ✓ | ✓ | – | ✓ | ✓ | any scope; database row-level security narrows the rows |
| POST | `/appointments` | Create | `appointment.create`, `appointment.update`, `appointment.confirm`, `appointment.request` | any | ✓ | ✓ | ✓ | – | – | ✓ | any scope; database row-level security narrows the rows |
| POST | `/walk-ins` | Create | `appointment.create`, `appointment.update`, `appointment.confirm`, `appointment.request` | any | ✓ | ✓ | ✓ | – | – | ✓ | any scope; database row-level security narrows the rows |
| POST | `/booking-requests` | Create | `appointment.read`, `appointment.progress`, `appointment.request` | any | ✓ | ✓ | ✓ | – | ✓ | ✓ | any scope; database row-level security narrows the rows |
| PATCH | `/appointments/{appointment_id}` | Edit | `appointment.read`, `appointment.progress`, `appointment.request` | any | ✓ | ✓ | ✓ | – | ✓ | ✓ | any scope; database row-level security narrows the rows |
| POST | `/appointments/{appointment_id}/confirm` | Approve/Execute | `appointment.read`, `appointment.progress`, `appointment.request` | any | ✓ | ✓ | ✓ | – | ✓ | ✓ | any scope; database row-level security narrows the rows |
| POST | `/appointments/{appointment_id}/reject` | Create | `appointment.read`, `appointment.progress`, `appointment.request` | any | ✓ | ✓ | ✓ | – | ✓ | ✓ | any scope; database row-level security narrows the rows |
| POST | `/appointments/{appointment_id}/cancel` | Cancel/Delete | `appointment.read`, `appointment.progress`, `appointment.request` | any | ✓ | ✓ | ✓ | – | ✓ | ✓ | any scope; database row-level security narrows the rows |
| POST | `/appointments/{appointment_id}/status` | Create | `appointment.read`, `appointment.progress`, `appointment.request` | any | ✓ | ✓ | ✓ | – | ✓ | ✓ | any scope; database row-level security narrows the rows |
| POST | `/appointments/{appointment_id}/reschedule` | Create | `appointment.read`, `appointment.progress`, `appointment.request` | any | ✓ | ✓ | ✓ | – | ✓ | ✓ | any scope; database row-level security narrows the rows |
| POST | `/appointments/{appointment_id}/assign` | Create | `appointment.read`, `appointment.progress`, `appointment.request` | any | ✓ | ✓ | ✓ | – | ✓ | ✓ | any scope; database row-level security narrows the rows |
| POST | `/appointments/{appointment_id}/notes` | Create | `appointment.read`, `appointment.progress`, `appointment.request` | any | ✓ | ✓ | ✓ | – | ✓ | ✓ | any scope; database row-level security narrows the rows |
| POST | `/appointments/{appointment_id}/change-request` | Create | `appointment.read`, `appointment.progress`, `appointment.request` | any | ✓ | ✓ | ✓ | – | ✓ | ✓ | any scope; database row-level security narrows the rows |
| GET | `/branches/{branch_id}/availability` | View | `appointment.create`, `appointment.update`, `appointment.confirm`, `appointment.request` | any | ✓ | ✓ | ✓ | – | – | ✓ | any scope; database row-level security narrows the rows |
| GET | `/branches/{branch_id}/stylists` | View | `appointment.create`, `appointment.update`, `appointment.confirm`, `appointment.request` | any | ✓ | ✓ | ✓ | – | – | ✓ | any scope; database row-level security narrows the rows |

## Phase 4 · Schedules, attendance, leave (22 routes)

| Method | Path | Class | Permission (any of) | Level | O | M | R | A | S | C | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|
| GET | `/me/staff` | View | — | — | · | · | · | · | · | · | own staff record only |
| GET | `/branches/{branch_id}/schedules` | View | `schedule.read` | branch | ✓ | ✓ | ✓ | – | – | – | checked in the service layer (the route itself only requires membership) |
| PUT | `/staff/{staff_id}/schedule` | Edit | `schedule.manage` | branch | ✓ | ✓ | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| POST | `/staff/{staff_id}/schedule-overrides` | Create | `schedule.manage` | branch | ✓ | ✓ | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| POST | `/schedule-overrides/{override_id}/cancel` | Cancel/Delete | `schedule.manage` | branch | ✓ | ✓ | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| PATCH | `/branches/{branch_id}/settings` | Configure | `branch.manage` | org | ✓ | – | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| POST | `/attendance/punch-in` | Create | `attendance.read`, `attendance.punch`, `attendance.correct` | any | ✓ | ✓ | – | – | ✓ | – | any scope; database row-level security narrows the rows |
| POST | `/attendance/punch-out` | Create | `attendance.read`, `attendance.punch`, `attendance.correct` | any | ✓ | ✓ | – | – | ✓ | – | any scope; database row-level security narrows the rows |
| GET | `/attendance` | View | `attendance.read`, `attendance.punch`, `attendance.correct` | any | ✓ | ✓ | – | – | ✓ | – | any scope; database row-level security narrows the rows |
| GET | `/attendance/open` | View | `attendance.read`, `attendance.punch`, `attendance.correct` | any | ✓ | ✓ | – | – | ✓ | – | any scope; database row-level security narrows the rows |
| POST | `/attendance` | Create | `attendance.read`, `attendance.punch`, `attendance.correct` | any | ✓ | ✓ | – | – | ✓ | – | any scope; database row-level security narrows the rows |
| PATCH | `/attendance/{record_id}` | Edit | `attendance.read`, `attendance.punch`, `attendance.correct` | any | ✓ | ✓ | – | – | ✓ | – | any scope; database row-level security narrows the rows |
| GET | `/attendance/{record_id}/corrections` | View | `attendance.read`, `attendance.punch`, `attendance.correct` | any | ✓ | ✓ | – | – | ✓ | – | any scope; database row-level security narrows the rows |
| GET | `/leave-types` | View | — | — | · | · | · | · | · | · | any member may read the list of leave types (needed to request leave); the handler also checks `leave.manage` |
| POST | `/leave-types` | Create | `leave.manage` | org | ✓ | – | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| PATCH | `/leave-types/{type_id}` | Edit | `leave.manage` | org | ✓ | – | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| GET | `/leave-requests` | View | `leave.read`, `leave.request`, `leave.approve` | any | ✓ | ✓ | – | – | ✓ | – | any scope; database row-level security narrows the rows |
| POST | `/leave-requests` | Create | `leave.read`, `leave.request`, `leave.approve` | any | ✓ | ✓ | – | – | ✓ | – | any scope; database row-level security narrows the rows |
| POST | `/leave-requests/{request_id}/decision` | Approve/Execute | `leave.read`, `leave.request`, `leave.approve` | any | ✓ | ✓ | – | – | ✓ | – | any scope; database row-level security narrows the rows |
| POST | `/leave-requests/{request_id}/cancel` | Cancel/Delete | `leave.read`, `leave.request`, `leave.approve` | any | ✓ | ✓ | – | – | ✓ | – | any scope; database row-level security narrows the rows |
| GET | `/notifications` | View | `notification.read` | any | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | any scope; database row-level security narrows the rows |
| POST | `/notifications/{notification_id}/read` | Create | `notification.read` | any | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | any scope; database row-level security narrows the rows |

## Phase 5 · Customer portal and its administration (29 routes)

| Method | Path | Class | Permission (any of) | Level | O | M | R | A | S | C | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|
| GET | `/portal/me` | View | `appointment.request` | any | – | – | – | – | – | ✓ | any scope; database row-level security narrows the rows |
| GET | `/portal/profile` | View | `appointment.request` | any | – | – | – | – | – | ✓ | any scope; database row-level security narrows the rows |
| PATCH | `/portal/profile` | Edit | `appointment.request` | any | – | – | – | – | – | ✓ | any scope; database row-level security narrows the rows |
| GET | `/portal/branches` | View | `appointment.request` | any | – | – | – | – | – | ✓ | any scope; database row-level security narrows the rows |
| GET | `/portal/branches/{branch_id}/stylists` | View | `appointment.request` | any | – | – | – | – | – | ✓ | any scope; database row-level security narrows the rows |
| GET | `/portal/catalogue` | View | `appointment.request` | any | – | – | – | – | – | ✓ | any scope; database row-level security narrows the rows |
| GET | `/portal/availability` | View | `appointment.request` | any | – | – | – | – | – | ✓ | any scope; database row-level security narrows the rows |
| POST | `/portal/bookings` | Create | `appointment.request` | any | – | – | – | – | – | ✓ | any scope; database row-level security narrows the rows |
| GET | `/portal/appointments` | View | `appointment.request` | any | – | – | – | – | – | ✓ | any scope; database row-level security narrows the rows |
| GET | `/portal/appointments/{appointment_id}` | View | `appointment.request` | any | – | – | – | – | – | ✓ | any scope; database row-level security narrows the rows |
| POST | `/portal/appointments/{appointment_id}/withdraw` | Create | `appointment.request` | any | – | – | – | – | – | ✓ | any scope; database row-level security narrows the rows |
| POST | `/portal/appointments/{appointment_id}/change-requests` | Create | `appointment.request` | any | – | – | – | – | – | ✓ | any scope; database row-level security narrows the rows |
| GET | `/portal/consents` | View | `privacy.request` | any | – | – | – | – | – | ✓ | any scope; database row-level security narrows the rows |
| POST | `/portal/consents` | Create | `privacy.request` | any | – | – | – | – | – | ✓ | any scope; database row-level security narrows the rows |
| GET | `/portal/privacy-requests` | View | `privacy.request` | any | – | – | – | – | – | ✓ | any scope; database row-level security narrows the rows |
| POST | `/portal/privacy-requests` | Create | `privacy.request` | any | – | – | – | – | – | ✓ | any scope; database row-level security narrows the rows |
| POST | `/portal/privacy-requests/{request_id}/cancel` | Cancel/Delete | `privacy.request` | any | – | – | – | – | – | ✓ | any scope; database row-level security narrows the rows |
| GET | `/portal/my-data` | View | `privacy.request` | any | – | – | – | – | – | ✓ | any scope; database row-level security narrows the rows |
| GET | `/portal-admin/settings` | View | — | — | · | · | · | · | · | · | NO permission check: any member of the organisation can read it |
| PUT | `/portal-admin/settings` | Configure | `organization.manage` | org | ✓ | – | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| GET | `/portal-admin/link-requests` | View | `customer.link` | branch | ✓ | ✓ | ✓ | – | – | – | checked in the service layer (the route itself only requires membership) |
| POST | `/portal-admin/link-requests/{request_id}/decision` | Approve/Execute | `customer.link` | branch | ✓ | ✓ | ✓ | – | – | – | checked in the service layer (the route itself only requires membership) |
| GET | `/portal-admin/consent-versions` | View | `privacy.manage` | org | ✓ | – | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| POST | `/portal-admin/consent-versions` | Create | `privacy.manage` | org | ✓ | – | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| POST | `/portal-admin/consent-versions/{version_id}/publish` | Approve/Execute | `privacy.manage` | org | ✓ | – | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| POST | `/portal-admin/consent-versions/{version_id}/retire` | Cancel/Delete | `privacy.manage` | org | ✓ | – | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| GET | `/portal-admin/privacy-requests` | View | `privacy.read` | org | ✓ | – | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| POST | `/portal-admin/privacy-requests/{request_id}/decision` | Approve/Execute | `privacy.manage` | org | ✓ | – | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| POST | `/portal/enroll` | Create | — | — | · | · | · | · | · | · | any signed-in user: self-enrolment as a customer, only when the owner has enabled it |

## Phase 6 · Billing (19 routes)

| Method | Path | Class | Permission (any of) | Level | O | M | R | A | S | C | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|
| GET | `/billing/settings` | View | `invoice.create`, `invoice.read`, `membership.issue` | any | ✓ | ✓ | ✓ | ✓ | – | – | checked in the service layer (the route itself only requires membership); the handler also checks `billing.configure` |
| PUT | `/billing/settings` | Configure | `billing.configure` | org | ✓ | – | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| GET | `/branches/{branch_id}/billing/tax-settings` | View | `invoice.create` | branch | ✓ | ✓ | ✓ | – | – | – | at that branch, or organisation-wide |
| PUT | `/branches/{branch_id}/billing/tax-settings` | Configure | `billing.configure` | branch | ✓ | – | – | – | – | – | at that branch, or organisation-wide |
| GET | `/branches/{branch_id}/billing/catalogue` | View | `invoice.create` | branch | ✓ | ✓ | ✓ | – | – | – | at that branch, or organisation-wide |
| POST | `/branches/{branch_id}/invoices/preview` | Create | `invoice.create` | branch | ✓ | ✓ | ✓ | – | – | – | at that branch, or organisation-wide |
| POST | `/branches/{branch_id}/invoices` | Create | `invoice.create` | branch | ✓ | ✓ | ✓ | – | – | – | at that branch, or organisation-wide |
| GET | `/invoices` | View | `invoice.read` | any | ✓ | ✓ | ✓ | ✓ | – | – | any scope; database row-level security narrows the rows |
| GET | `/customers/{customer_id}/invoices` | View | `invoice.read` | any | ✓ | ✓ | ✓ | ✓ | – | – | any scope; database row-level security narrows the rows |
| GET | `/invoices/{invoice_id}` | View | `invoice.read` | any | ✓ | ✓ | ✓ | ✓ | – | – | any scope; database row-level security narrows the rows |
| GET | `/invoices/{invoice_id}/pdf` | Export/Report | `invoice.read` | any | ✓ | ✓ | ✓ | ✓ | – | – | any scope; database row-level security narrows the rows |
| POST | `/invoices/{invoice_id}/payments` | Create | `invoice.read` | any | ✓ | ✓ | ✓ | ✓ | – | – | any scope; database row-level security narrows the rows |
| POST | `/invoices/{invoice_id}/refunds` | Create | `invoice.read` | any | ✓ | ✓ | ✓ | ✓ | – | – | any scope; database row-level security narrows the rows |
| POST | `/invoices/{invoice_id}/cancel` | Cancel/Delete | `invoice.read` | any | ✓ | ✓ | ✓ | ✓ | – | – | any scope; database row-level security narrows the rows |
| GET | `/customers/{customer_id}/membership` | View | `membership.read`, `invoice.create`, `membership.issue` | any | ✓ | ✓ | ✓ | – | – | – | checked in the service layer (the route itself only requires membership) |
| POST | `/branches/{branch_id}/memberships` | Create | `membership.issue` | branch | ✓ | ✓ | ✓ | – | – | – | at that branch, or organisation-wide |
| POST | `/memberships/{card_id}/revoke` | Cancel/Delete | `membership.manage` | branch | ✓ | ✓ | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| GET | `/branches/{branch_id}/billing/summary` | Export/Report | `report.financial` | branch | ✓ | ✓ | – | ✓ | – | – | at that branch, or organisation-wide |
| POST | `/branches/{branch_id}/billing/reconciliations` | Create | `cash.reconcile` | branch | ✓ | ✓ | – | ✓ | – | – | at that branch, or organisation-wide |

## Phase 7 · Inventory (45 routes)

| Method | Path | Class | Permission (any of) | Level | O | M | R | A | S | C | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|
| GET | `/inventory/settings` | View | `inventory.read`, `inventory.report`, `inventory.configure`, `inventory.consume`, `inventory.adjust`, `invoice.create` | any | ✓ | ✓ | ✓ | ✓ | – | – | any scope; database row-level security narrows the rows |
| PUT | `/inventory/settings` | Configure | `inventory.configure` | org | ✓ | – | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| GET | `/suppliers` | View | `inventory.read`, `inventory.supplier.manage`, `inventory.purchase.create`, `inventory.receive` | any | ✓ | ✓ | – | ✓ | – | – | any scope; database row-level security narrows the rows |
| POST | `/suppliers` | Create | `inventory.supplier.manage` | branch | ✓ | – | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| GET | `/suppliers/{supplier_id}` | View | `inventory.read`, `inventory.supplier.manage`, `inventory.purchase.create`, `inventory.receive` | any | ✓ | ✓ | – | ✓ | – | – | any scope; database row-level security narrows the rows |
| PATCH | `/suppliers/{supplier_id}` | Edit | `inventory.supplier.manage` | branch | ✓ | – | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| GET | `/inventory/products` | View | `inventory.read`, `inventory.report`, `inventory.product.manage` | any | ✓ | ✓ | – | ✓ | – | – | any scope; database row-level security narrows the rows |
| GET | `/inventory/products/{product_id}` | View | `inventory.read`, `inventory.report`, `inventory.product.manage` | any | ✓ | ✓ | – | ✓ | – | – | any scope; database row-level security narrows the rows |
| GET | `/inventory/products/{product_id}/profile` | View | `inventory.read`, `inventory.report`, `inventory.product.manage` | any | ✓ | ✓ | – | ✓ | – | – | any scope; database row-level security narrows the rows |
| PUT | `/inventory/products/{product_id}/profile` | Edit | `inventory.product.manage` | branch | ✓ | ✓ | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| PUT | `/branches/{branch_id}/inventory/products/{product_id}/settings` | Configure | `inventory.product.manage` | branch | ✓ | ✓ | – | – | – | – | at that branch, or organisation-wide |
| GET | `/inventory/overview` | View | `inventory.read`, `inventory.report`, `inventory.product.manage` | any | ✓ | ✓ | – | ✓ | – | – | any scope; database row-level security narrows the rows |
| GET | `/inventory/reports/movements` | Export/Report | `inventory.report` | any | ✓ | ✓ | – | ✓ | – | – | any scope; database row-level security narrows the rows |
| POST | `/branches/{branch_id}/stock/entries` | Create | `inventory.adjust` | branch | ✓ | ✓ | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| GET | `/stock/movements` | View | `inventory.read`, `inventory.report`, `inventory.product.manage` | any | ✓ | ✓ | – | ✓ | – | – | any scope; database row-level security narrows the rows |
| POST | `/stock/movements/{movement_id}/reverse` | Reverse | `inventory.adjust` | branch | ✓ | ✓ | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| GET | `/stock/batches` | View | `inventory.read`, `inventory.report`, `inventory.product.manage` | any | ✓ | ✓ | – | ✓ | – | – | any scope; database row-level security narrows the rows |
| POST | `/branches/{branch_id}/purchase-orders` | Create | `inventory.purchase.create` | branch | ✓ | ✓ | – | – | – | – | at that branch, or organisation-wide |
| GET | `/purchase-orders` | View | `inventory.read`, `inventory.purchase.create`, `inventory.receive`, `inventory.report` | any | ✓ | ✓ | – | ✓ | – | – | any scope; database row-level security narrows the rows |
| GET | `/purchase-orders/{po_id}` | View | `inventory.read`, `inventory.purchase.create`, `inventory.receive`, `inventory.report` | any | ✓ | ✓ | – | ✓ | – | – | any scope; database row-level security narrows the rows |
| POST | `/purchase-orders/{po_id}/place` | Approve/Execute | `inventory.purchase.create` | branch | ✓ | ✓ | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| POST | `/purchase-orders/{po_id}/cancel` | Cancel/Delete | `inventory.purchase.create` | branch | ✓ | ✓ | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| POST | `/branches/{branch_id}/goods-receipts` | Create | `inventory.receive` | branch | ✓ | ✓ | – | – | – | – | at that branch, or organisation-wide |
| GET | `/goods-receipts` | View | `inventory.read`, `inventory.purchase.create`, `inventory.receive`, `inventory.report` | any | ✓ | ✓ | – | ✓ | – | – | any scope; database row-level security narrows the rows |
| POST | `/branches/{branch_id}/transfers` | Create | `inventory.transfer` | branch | ✓ | ✓ | – | – | – | – | at that branch, or organisation-wide |
| GET | `/inventory/branches` | View | `inventory.transfer`, `inventory.read`, `inventory.report` | any | ✓ | ✓ | – | ✓ | – | – | any scope; database row-level security narrows the rows |
| GET | `/transfers` | View | `inventory.transfer`, `inventory.read`, `inventory.report` | any | ✓ | ✓ | – | ✓ | – | – | any scope; database row-level security narrows the rows |
| GET | `/transfers/{transfer_id}` | View | `inventory.transfer` | any | ✓ | ✓ | – | – | – | – | any scope; database row-level security narrows the rows |
| POST | `/transfers/{transfer_id}/dispatch` | Approve/Execute | `inventory.transfer` | branch | ✓ | ✓ | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| POST | `/transfers/{transfer_id}/receive` | Approve/Execute | `inventory.transfer` | branch | ✓ | ✓ | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| POST | `/transfers/{transfer_id}/cancel` | Cancel/Delete | `inventory.transfer` | branch | ✓ | ✓ | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| GET | `/branches/{branch_id}/consumption/pending` | View | `inventory.consume` | branch | ✓ | ✓ | – | – | – | – | at that branch, or organisation-wide |
| GET | `/consumption/preview` | View | `inventory.consume` | any | ✓ | ✓ | – | – | – | – | any scope; database row-level security narrows the rows |
| POST | `/consumption` | Approve/Execute | `inventory.consume` | any | ✓ | ✓ | – | – | – | – | any scope; database row-level security narrows the rows |
| GET | `/consumption` | View | `inventory.consume`, `inventory.read`, `inventory.report` | any | ✓ | ✓ | – | ✓ | – | – | any scope; database row-level security narrows the rows |
| POST | `/consumption/{consumption_id}/reverse` | Reverse | `inventory.consume` | any | ✓ | ✓ | – | – | – | – | any scope; database row-level security narrows the rows |
| GET | `/branches/{branch_id}/retail-products` | View | `invoice.create` | branch | ✓ | ✓ | ✓ | – | – | – | at that branch, or organisation-wide |
| GET | `/invoices/{invoice_id}/stock` | View | `invoice.read`, `inventory.read`, `inventory.adjust` | any | ✓ | ✓ | ✓ | ✓ | – | – | any scope; database row-level security narrows the rows |
| POST | `/invoices/{invoice_id}/stock-posting` | Approve/Execute | `inventory.adjust` | branch | ✓ | ✓ | – | – | – | – | checked in the service layer (the route itself only requires membership) |
| POST | `/branches/{branch_id}/inventory/imports/inspect` | Create | `inventory.import.preview` | branch | ✓ | ✓ | – | – | – | – | at that branch, or organisation-wide |
| POST | `/branches/{branch_id}/inventory/imports/preview` | Create | `inventory.import.preview` | branch | ✓ | ✓ | – | – | – | – | at that branch, or organisation-wide |
| GET | `/inventory/imports` | View | `inventory.import.preview`, `inventory.import.approve` | any | ✓ | ✓ | – | – | – | – | any scope; database row-level security narrows the rows |
| GET | `/inventory/imports/{batch_id}` | View | `inventory.import.preview`, `inventory.import.approve` | any | ✓ | ✓ | – | – | – | – | any scope; database row-level security narrows the rows |
| POST | `/inventory/imports/{batch_id}/approve` | Approve/Execute | `inventory.import.approve` | any | ✓ | – | – | – | – | – | any scope; database row-level security narrows the rows |
| POST | `/inventory/imports/{batch_id}/reject` | Create | `inventory.import.approve` | any | ✓ | – | – | – | – | – | any scope; database row-level security narrows the rows |

> **After the role & access management work (migration `0008`):** the route table now has **194 routes** (18 added): `/access/roles`, `/access/users` (list, get, suspend, reactivate, revoke), `/access/lookup`, `/access/memberships` (assign, suspend, reactivate, revoke), `/access/delegations` (grant, revoke), `/access/users/{id}/history`, `/access/legacy` (dry run), `/access/legacy/apply`, `/customers/lookup`, `/customers/{id}/associate`. Owner-only: delegations, history, legacy. User administration (list, get, roles, lookup, assign, status) is open to Owners and to Staff-administration delegates (branch-limited). The maintained source of truth is `backend/tests/authz/route_registry.json` and `role_matrix.json`; this file stays the audit-time snapshot.