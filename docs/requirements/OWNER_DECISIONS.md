# Owner Decisions & Decision Register

**Purpose:** one place that separates what is *settled* from what is *ours to decide* from what is *genuinely open*.
**Rule:** nothing is marked ESTABLISHED unless it is traceable to the project brief, the infographic, or another provided asset. Owner conversations held outside this repository are **not visible to the documentation**; where the team says a topic was discussed but no answer is recorded here, it is marked **UNRECORDED** and the team should paste the answer into §C (no new questionnaire is needed).

| Status | Meaning |
|---|---|
| **ESTABLISHED** | Stated in the project brief, infographic or assets (source cited) |
| **TEAM** | Technical/design decision the development team can make; owner needs no input (may be revisited) |
| **UNRECORDED** | Business topic reported as discussed, but no answer exists in the project materials — team to record answer |
| **OPEN** | Genuinely unresolved business decision → `OPEN_QUESTIONS.md`, organised by phase |

---

## A. Established requirements (traceable)

| ID | Decision / requirement | Source |
|---|---|---|
| E-01 | One platform for one owner managing multiple branches; owner can switch branches and see consolidated and branch-wise reports | Brief; infographic |
| E-02 | Branch managers access only authorised branches; branch-level data isolation | Brief; infographic |
| E-03 | Roles: Owner/Super Admin, Branch Admin/Manager, Accountant, Staff, Customer | Brief |
| E-04 | Customers (eventually) register, browse services, book, view history; staff manage bookings, attendance, leave, usage entry | Brief; infographic |
| E-05 | Module scope and client-supplied order M01–M12; per-module cycle ending in **approve & freeze** | Infographic |
| E-06 | Inventory is consumed per service (600 ml − 150 ml = 450 ml) via service–product mapping | Brief; infographic |
| E-07 | Retail CV: detected counts are compared with records; **discrepancies require human verification** | Brief; infographic |
| E-08 | Payroll: advances, deductions and monthly salary must be **traceable** | Brief |
| E-09 | Complaints tracked to resolution; feedback/review requests must follow **fair review practices** | Brief |
| E-10 | AI: Inventory, Scheduling, Quality, Customer Experience agents coordinated by an Orchestrator; churn prediction | Brief; infographic |
| E-11 | Stack proposed: React/TS/Vite/Tailwind/shadcn · Python/FastAPI/SQLAlchemy · Supabase · Gemini/LangChain/LangGraph · YOLO11/OpenCV · GitHub/Docker | Brief |
| E-12 | Scheduling includes an **approval step** (System + Staff) between booking request and execution | Infographic |
| E-13 | Menu pricing has **Regular and Member** prices, hair-length tiers, and "taxes applicable" | Menu cards |
| E-14 | Service→product quantities exist partly as grams, partly as kits, partly "DEPENDS"; mapping differs per branch | Mapping workbook |
| E-15 | Current stock is tracked manually in Excel per branch/month, with mixed units and negative balances | `NATURALS.xlsx` |
| E-16 | **Adoor** and **Attingal** are branches (consistent in all sources) | Workbooks; infographic |

## B. Technical decisions the team can make (no owner input needed)

| ID | Decision | Rationale | Replaces former question |
|---|---|---|---|
| T-01 | Tenant = **Organization**; Branch = authorisation boundary; `organization_id` on all business rows | Brief/infographic already call for a multi-tenant database; costs little now, expensive to retrofit. Whether *other* businesses are ever onboarded is a commercial matter that does not change the foundation | Q-GEN-4 |
| T-02 | **Branches are data, not code.** No hard-coded branch names; third branch name is seed data only | Removes the Varkala/Trivandrum conflict from the critical path | (Q-BR-1 for foundation) |
| T-03 | Customer profile is **organization-scoped** with per-branch visits | Single-owner business; per-branch silos would duplicate customers. Reversible by policy because the data model keeps branch on every visit | Q-CUS-1 |
| T-04 | Roles are **permission bundles** assigned per branch via memberships; roles can be added/edited without code change | Makes Receptionist/Accountant-scope outcomes a configuration choice | Q-ROLE-4, Q-BR-4 |
| T-05 | Authorisation data lives in our tables, not JWT metadata; all client access via FastAPI; RLS with restricted DB role per request | Security (see architecture) | — |
| T-06 | **Alembic** owns the schema; RLS in versioned SQL; RLS isolation tests in CI | Maintainability/security | — |
| T-07 | **i18n-ready from day one**, English as first locale. Malayalam content scope is a Phase 4/5 business matter | Retrofit is costly; translation is cheap later | part of Q-GEN-3 |
| T-08 | UI uses **neutral design tokens** (themeable); the infographic's violet palette may serve as a provisional SalonOS identity. **No Naturals logos/marks in the app** until rights are confirmed | Avoids trademark risk and rework | part of Q-UX-1 |
| T-09 | Auth provider abstraction: staff/owner/accountant by email (+MFA for privileged); customer method decided in Phase 5 | Supabase supports email and phone; SMS has per-message cost | part of Q-CUS-2 |
| T-10 | **Feedback mechanism:** collect internal feedback from **every** customer; offer the **same public review link to every** customer; notify management of low ratings and feed them into the complaint workflow | The brief mandates fair review practices; this design satisfies it. The infographic's "≤3 → Admin, ≥4 → Google" rule is superseded by E-09 where they conflict. Owner is informed, but the constraint is already set | Q-CX-1 |
| T-11 | Inventory is an **append-only ledger**; base units (ml/g/piece/kit) with enforced conversions; **negative stock allowed but flagged** (configurable) | The existing books already contain negatives; hard-blocking would stop service | part of Q-INV-4 |
| T-12 | Mapping model supports: fixed quantity, length-dependent quantity, kit, brand-line choice, min/max ranges, "actual to be entered", per-branch override, effective dates | Directly mirrors the workbook patterns (E-14) | — |
| T-13 | Stock aggregate per product per branch first; schema allows opened-container tracking later | Matches current Excel practice; avoids over-engineering | part of Q-INV-1 |
| T-14 | AI agents **recommend/draft only**; no autonomous financial, payroll, refund, stock or personnel action; CV never writes stock directly | Brief (human verification) + capstone safety guidance | Q-AI-1 default |
| T-15 | Privacy baseline: consent records, data minimisation, PII redaction before external LLM calls, private storage, audit log, no facial recognition. Legal wording/retention periods remain a business/legal item (Phase 5) | Engineering baseline independent of exact legal text | part of Q-LEG-1 |
| T-16 | Money as exact decimals; invoices immutable (credit/debit notes); idempotent write endpoints; UTC storage + branch timezone | Correctness | — |
| T-17 | Modular monolith, PWA (mobile-first), monorepo, CI, Docker; background-job tooling chosen when first needed (Phase 4) | See tech stack doc | — |
| T-18 | Dev Supabase project holds **synthetic data only**; production project created in the chosen region before real data | Region cannot be changed after creation | part of Q-HOST-1 |
| T-19 | **Mapping resolution rules:** only approved lines in their date window; each component resolved independently; most specific wins (branch+variant > branch > organization+variant > organization); an `excluded` line removes an inherited component | Needed for per-branch overrides and length-dependent amounts; see `architecture/PHASE3_DESIGN.md` | — |
| T-20 | **Draft → approve:** manual and imported mapping lines start as drafts; a person approves (audited); approval needs an active product/group and no overlap | Phase 3 exit criterion (owner approves line by line) | — |
| T-21 | **Approved mapping lines are immutable** except end-dating/notes; changes are new lines from a later date | Traceable history | — |
| T-22 | A service can be **active only when every live variant has a regular price**; unknown prices are never defaulted to 0 | Data completeness | P3-04 |
| T-23 | Non-managers and customers see **only active** catalogue/product/mapping rows (RLS) | Drafts must not leak | — |
| T-24 | **Branch-level management is configuration:** by default only owners manage prices and mapping; granting `catalogue.manage`/`mapping.manage` to a branch-scoped role enables branch overrides with no code change | Owner has not said whether managers may set prices | P3-03 |
| T-25 | Staff privacy: branch roles see only staff assigned to their branch; phone/email only for organization-wide staff managers; never in audit metadata | Privacy by default | — |
| T-26 | Units `g`/`ml`/`piece`/`kit`; quantities in the product's own unit, no conversion; group members share a unit | Prevents silent unit errors | P3-07 |
| T-27 | **Imports are CSV, draft-only, dry-run by default, all-or-nothing on commit**; unreadable cells are errors, never guesses | Owner reviews; no invented data | P3-04, P3-06, P3-07 |

## C. Reported as discussed — answer not in project materials (team to record)

Fill the **Recorded answer** column from your owner discussions. Leave blank if unknown; do not guess. Anything still blank moves to OPEN (see `OPEN_QUESTIONS.md`, which already lists these by the phase that needs them).

| ID | Topic | Recorded answer | Needed by |
|---|---|---|---|
| U-01 | Final third branch (Varkala vs Trivandrum) and any further branches | | Phase 3 |
| U-02 | Naturals franchise: are all branches under it; restrictions on pricing, products, branding, **software** | | Phase 3 |
| U-03 | Language: English only or also Malayalam (staff and/or customer) | | Phase 4 |
| U-04 | Who bills/takes payment today; Receptionist/front-desk role needed | | Phase 6 |
| U-05 | Accountant: all branches or assigned only | | Phase 6 |
| U-06 | Customer login: mobile OTP or email | | Phase 5 |
| U-07 | Branding: Naturals, own, or SalonOS identity; logo/design references provided | | Phase 5 |
| U-08 | Privacy/consent/data-storage requirements the owner wants | | Phase 5 |
| U-09 | Expected timeline and who reviews/approves each module | | Programme (non-blocking) |
| U-10 | Whether SalonOS is to serve other independent salon businesses (commercial intent) | | Does not block (T-01) |

## D. Old question IDs → disposition

Documents written in Phase 1 reference earlier IDs. They map as follows.

| Old IDs | Disposition |
|---|---|
| Q-GEN-4, Q-CUS-1, Q-ROLE-4, Q-BR-4, Q-ROLE-5, Q-GEN-1 | Team decision (T-01, T-03, T-04) / team-internal |
| Q-CX-1 | Mechanism decided (T-10); remaining CX items are Phase 9 |
| Q-AI-1, Q-INV-1 (default), Q-INV-4 (default) | Team default (T-14, T-13, T-11); owner may override |
| Q-BR-1, Q-BIZ-1, Q-GEN-3, Q-CUS-2, Q-ROLE-1, Q-ROLE-2, Q-UX-1, Q-LEG-1, Q-GEN-2 | Section C (UNRECORDED) and open items by phase |
| Q-HOST-1, Q-HOST-2 | Team (T-18); production region/budget owner item before go-live |
| All other Phase 1 IDs | Re-issued, de-duplicated, by phase in `OPEN_QUESTIONS.md` (column "Old ID") |
