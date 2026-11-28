# SalonOS slides

## 1. Title
SalonOS: Multi-Agent Salon Operations Command Centre.

**Speaker notes:** Demo runs locally with synthetic data.

## 2. Industry problem
Manual stock, leave, scheduling and customer follow-up are slow and disconnected.

## 3. Users and roles
Admin, Manager, HR, Accountant, Staff and Customer.

## 4. System architecture
React -> FastAPI -> PostgreSQL RLS -> worker -> LangGraph/classic orchestrator -> specialist agents -> human approval.

## 5. Real vision flow
Photo -> quality -> torchvision detector -> zone count -> observation -> S1 -> proposal -> approval -> stock adjustment.

## 6. Vision evidence
13 photos, 504 ground-truth boxes, precision 0.792, recall 0.875, AP50 0.858, 73.1% within +/-1. Target 90% not met.

## 7. Agent safety
Agents may use allowlisted tools and propose; deterministic code decides facts and a person approves consequential actions.

## 8. Payroll integrity
Draft preview differs from month-end controls: submit, approve and finalize require the period to end; stale records are refused.

## 9. Approval and audit
Every decision and execution has IDs and audit evidence. Stock never changes on detection alone.

## 10. Demo status
Real Playwright scenario test passed S1-S5 in 2.1 minutes; proposals remained pending.

## 11. Limitations
Full suites, independent vision set, real message provider and owner licences are not complete.

## 12. Next measured steps
Run a larger test set, measure correction rate and real time, then obtain owner values and credential rotation.

