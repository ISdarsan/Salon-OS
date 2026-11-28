# Role-permission matrix (Owner, Manager, HR, Accountant, Staff)

Status: implemented locally (migrations 0014 and 0015, uncommitted), verified by `backend/tests/test_role_profiles.py` against the real
database function that row-level security uses. Decisions: `OWNER_DECISIONS.md` T-93..T-105. Customer is a separate portal account and is
not an internal profile.

**How the profiles are built.** Owner is organization-wide. Manager and Staff are base roles at a branch. **HR** and **Accountant** are technical
add-ons on a Staff membership at the same branch (`addon_hr`, `addon_accountant`): branch-scoped only, assigned by an Owner only, ended with
the Staff membership in the same transaction, every change in the immutable access audit. Reception duties are Staff plus `addon_billing_desk` /
`addon_booking_desk`; a Manager's financial reports are `addon_financial_reports` (staged rollout, not yet applied: until then every Manager still
holds them). The legacy Accountant, Receptionist and front desk roles are retired from new assignment and unchanged.

Y = allowed at the person's own branch. A blank cell is refused. Nobody but the Owner has any permission at another branch or organization-wide.

| Capability (permission) | Owner | Manager | HR | Accountant | Staff |
|---|---|---|---|---|---|
| View invoices (`invoice.read`) | Y | Y | | Y | |
| Create invoices, record payments, discount within the limit, approve refunds within the limit | Y | Y | | | |
| Override discount, refund limit, price (`*.override`) | Y | | | | |
| Cancel invoices (`invoice.cancel`) | Y | Y | | | |
| Financial reports and GST (`report.financial`) | Y | Y (until the rollout) | | Y | |
| Report export (`report.export`) | Y | Y (until the rollout) | | Y | |
| Cash reconciliation (`cash.reconcile`) | Y | Y (until the rollout) | | Y | |
| Inventory value reports (`inventory.report`) / inventory read | Y | Y | | Y | |
| Staff reports (`report.staff`) | Y | Y | Y | | |
| Operations and insights reports | Y | Y | | | |
| Own performance (`report.read_own`) | Y | Y | Y | Y | Y |
| Read expenses (`expense.read`) | Y | Y | | Y | |
| Create, approve, pay expenses | Y | Y | | | |
| Read payroll runs and lines (`payroll.read`) | Y | Y | Y | Y | |
| Generate and review payroll | Y | Y | Y | | |
| Approve, finalize, pay payroll | Y | | | | |
| Own payslips (`payroll.read_own`) | Y | Y | Y | Y | Y |
| Salary structures, employee records and assignments (`salary.manage`, `staff.manage`) | Y | | | | |
| Staff list (`staff.read`) / staff contact details | Y | Y | Y | Y (list only) | |
| Attendance read and correction, leave read and approval | Y | Y | Y | | |
| Punch in/out, request leave and advance (self-service) | | | Y | Y | Y |
| Read salary advances | Y | Y | Y | Y | |
| Approve and pay salary advances | Y | Y | | | |
| Complaints and reviews (read, manage) | Y | Y | | | |
| Inventory write (adjust, receive, purchase, transfer) | Y | Y | | | |
| Users and access, add-ons, permission administration | Y | | | | |
| Staff administration delegation (`user.manage_staff`) | Y | | | | |

## Not granted on purpose (open client decisions)

* **P10-03:** may HR manage employee records, branch assignments and salary structures (`staff.manage`, `salary.manage`)? Owner-only today, so HR has none; HR can prepare and review payroll but not finalize or pay it.
* **P10-04:** may the Accountant approve expenses, see the audit log (the legacy Accountant had `audit.read`) or reconcile payroll (no such permission exists)? None granted.
* **P10-05:** migrating the legacy Accountant to Staff + `addon_accountant` is not offered by the tool and nothing is converted until the owner approves it per person.
* If the client explicitly wants Admin-equivalent access for either profile, that must be a separately approved permission profile with the risk documented; it is not a default.
