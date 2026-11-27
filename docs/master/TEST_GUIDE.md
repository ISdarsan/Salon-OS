# Test guide (local, synthetic data only)

## Start, reset, stop
From `D:\SalonOS` in PowerShell:

| What | Command |
|---|---|
| Fresh data and start (use this first) | `.\scripts\dev.ps1 reset` |
| Start again, keep data | `.\scripts\dev.ps1 start` |
| Stop | `.\scripts\dev.ps1 stop` (or Ctrl+C) |

Wait for `READY`. Ollama must be running (`gemma3:4b`; `llama3.1:8b` optional).

| Page | Address |
|---|---|
| Test sign-in (pick a person) | http://127.0.0.1:5199/dev-login.html |
| Public booking | http://127.0.0.1:5199/b/demo-salon |
| One-time codes (no real SMS) | http://127.0.0.1:54408/ |

The account list is in `.devdata/test-accounts.md` (git-ignored). There are no passwords. To switch person, open the sign-in page again.

## By role
| Sign in as | Do | Expect |
|---|---|---|
| Admin | 1. Open Branches, Users & access. 2. Open Finance, Payroll, Reports. | All open; both branches visible. |
| Manager, Branch One | 1. Bookings: open the day's list. 2. Expenses: **Record expense** > **Save and submit**. 3. Type `/payroll` in the address bar. | Own branch only. Expense shows Submitted. Payroll: "You do not have access to this page". |
| Accountant | 1. Expenses: **Verify** that expense. 2. **Record payment**. 3. Advances: pay an approved advance. | Verified, then Paid. An expense above the Admin limit (if you set one) waits for the Admin. |
| HR | 1. Leave approvals. 2. Payroll: pick a branch, month, **Calculate payroll**. 3. Resolve any open days, add missing salary or schedule, **Recalculate**, **Submit for approval**. 4. Advances: **Review** with a note. | Submit is refused, with the reason, until nothing is open. HR has no Approve button. |
| Admin (again) | 1. Open that payroll: **Approve payroll**, then finalize. 2. **Record payment** per employee. 3. Advances: filter Reviewed, **Approve**. | Part paid shows Partially paid; all paid shows Paid. |
| Staff (plain) | 1. My day, My leave, My advances, My payslips. 2. Type `/finance`, `/expenses`, `/access`, `/inventory`. | Own records only. The typed addresses show no access. |
| Customer | Own visits, reviews, complaints; type `/payroll`. | Own data only; no access to staff pages. |

## Public pages
1. Booking: open the booking page, choose branch, service, time; enter any made-up Indian mobile number.
2. Read the code on the one-time codes page and enter it. Expect a confirmation with a **manage booking** link.
3. Manage booking: open the link, ask for a change, then cancel (it asks you to confirm).
4. Review: as Admin or Manager One open Invoices, open **D1-000006** (the billed visit), press **Get review link**, open the link in a private window, send a rating. A second use of the link is refused.

## The five scenarios (Admin or Manager > Cases)
The worker opens and runs them by itself. Allow a few minutes for the local model (measured: all five ready within about 3 minutes on this computer). Open each case, read **What the code found**, the agents' steps and the proposal. Nothing is executed until a person approves (Agents > Proposals).

| Case | Facts in the sample data | Proposal | Who may approve |
|---|---|---|---|
| S1 shelf count below ledger | counted 31, ledger 40 | shelf recount | not the Manager the case ran as: use Admin. To verify, enter your own shelf count. |
| S2 stylist away with a booking | approved leave over a confirmed booking | reassign booking | that Branch One Manager or Admin |
| S3 low rating | 2-star review and complaint | complaint follow-up | that Manager or Admin. Without a phone number, sending is refused with a reason. |
| S4 product shortfall | colour bookings against low stock | reorder review (the reorder limit is not set, on purpose) | Admin |
| S5 customers at risk | lapsed customers with consent | win-back offer | Admin |

The local 4B model often leaves message drafts empty. This is a model limit (`draft-diagnosis.md`); facts and proposals come from code.

## Things that must be refused
| Try | Expect |
|---|---|
| Staff or customer opening `/payroll`, `/finance`, `/expenses`, `/access` | no access |
| A Manager opening `/payroll` | no access |
| Manager Two asking the server for Branch One billing | refused (403) |
| HR approving a payroll; HR approving an advance | no button, and the server refuses |
| The person who ran an S1, S4 or S5 case approving its own proposal | refused |
| Starting the stack against a database that is not this computer | the script refuses |

## Run the automatic checks (optional, slow)
| Check | Command |
|---|---|
| Demo stack walkthrough (stack running) | `cd frontend; npx playwright test -c playwright.dev.config.ts` (run `reset` first) |
| Backend tests (about 42 minutes) | `cd backend; .venv\Scripts\python.exe -m pytest -q` |
| Frontend unit tests | `cd frontend; npx vitest run` |

## Vision and S1 check

After reset, Vision should print `ON` when the local weights exist. Upload `D:\SalonOS\datasets\shelf_v1\detector_v1\images\val\photo_IMG_20261114_130031.jpg` through Shelf Photos. It should create an observation and a pending S1 proposal. Stock does not change until a person approves and executes a verified count. The existing 13-photo evaluation measured 73.1% of grid zones within +/-1, below the 90% target.
