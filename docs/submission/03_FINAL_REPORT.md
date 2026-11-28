# SalonOS final report

## Problem

Salon operations join scheduling, retail stock, payroll, leave and customer feedback. Without a shared system, records diverge and consequential actions lack a clear approval trail.

## Data

The demo is synthetic. The vision validation uses the existing local 13-photo data set. No real names or client values are used.

## Architecture

The frontend calls FastAPI. PostgreSQL enforces forced row-level security and permissions. A guarded worker processes photos and business events, opens scenario cases and runs the orchestrator and specialist agents. LangGraph is available alongside the classic engine.

## Vision

A separate CPU/GPU subprocess runs torchvision Faster R-CNN and counts detections inside shelf zones. A count is evidence only. The last measured run: 504 ground-truth boxes, precision 0.792, recall 0.875, AP50 0.858 and 73.1% of zones within +/-1 on 13 photos. The 90% target was not met.

## Real demonstrated flow

One real validation photo was uploaded and processed. It yielded 4 units; the ledger said 40. S1 case `315a8bd3` and proposal `470bbe5f` were created. The proposal was approved and execution `e8032400` changed stock through movement `2d92f18d` only after a person's verified count.

## Agents and approvals

The orchestrator routes visible specialist steps. Tools are allowlisted and receive the starter's verified branch permissions. Agents do not execute consequential actions; a person approves and an audited deterministic executor performs the action once.

## Integrity

Payroll leaves draft at month end and stale figures are refused or recalculated. Own attendance and pay-day edits are blocked; an Admin override requires a written reason and audit. Approved future leave may be cancelled by its owner; past approved leave may not.

## Testing

Real scenario Playwright test: S1-S5 passed in 2.1 minutes with proposals pending. Targeted Ruff, payroll/workforce tests and the real vision evaluation passed. The full backend suite and full browser suite were not run in this final pass.

## Limitations

The accuracy target is missed. Model/data licences are not confirmed. The local LLM may be unavailable or slow. Real message delivery is not configured. Business values and credentials remain owner decisions.
