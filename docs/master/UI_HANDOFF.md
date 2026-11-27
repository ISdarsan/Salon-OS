# UI handoff

## Start

Run `.\scripts\dev.ps1 reset` and open `http://127.0.0.1:5199/dev-login.html`. The Admin menu is more compact now: legacy and add-on access entries are removed.

## Roles

- **Admin:** `/owner`, `/branches`, `/agents`, `/cases`, `/agents/proposals`, `/kpis`, `/shelf`, `/payroll`, `/inventory`. Done means the five scenario cases, real shelf photo and approved execution are visible.
- **Manager Branch One:** `/branch-manager`, `/cases`, `/shelf`, `/inventory`, `/bookings`. Own branch only.
- **HR:** `/hr` or `/branches` depending route, `/leave-approvals`, `/attendance`, `/payroll`, `/advances`. HR should not approve payroll or leave final.
- **Accountant:** `/accountant`, `/finance`, `/expenses`, `/payroll`, `/advances`. Payment and verify actions only.
- **Staff:** `/staff`, `/my/day`, `/my/leave`, `/my/advances`, `/my/payslips`.
- **Customer:** `/customer`, `/customer/appointments`, `/customer/reviews`, `/customer/complaints`.

## Known visible issues

- Large Owner navigation may still show too many inventory entries; demo priority is Cases, Approvals, Shelf, KPIs and Inventory.
- `/access/legacy` and `/access/addons` remain valid routes but are no longer menu entries.
- HR and Accountant utility pages should be tested before live presentation.
- Empty states and compact page widths need final D4 polish.

## New fields from this run

- Shelf photos expose `status`, `model_version`, `observations`, `processed_at`, `reject_reason` and `error_code`.
- Payroll conflict message names the branch period end.
- REVIEWED advances are counted in pending summaries and may be cancelled where permission allows.

