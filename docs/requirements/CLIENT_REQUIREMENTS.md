# Client Requirements

Legend: **[CONFIRMED]** stated in the project brief, infographic or assets (source cited) · **[TEAM]** decided by the development team (see `OWNER_DECISIONS.md` §B) · **[ASSUMPTION]** unverified · **[OPEN]** genuinely unresolved business decision (see `OPEN_QUESTIONS.md`, by phase).

> **Revision note (post-discussion update):** requirements below are classed as *established* (traceable to brief/infographic/assets), *team-decided*, or *open*. Owner discussions held outside the repository are not visible to this document; topics reported as discussed but without a recorded answer are listed in `OWNER_DECISIONS.md` §C as **UNRECORDED** and are **not** treated as confirmed. Prior "assumptions" are not promoted to confirmed.

---

## 0. Classification at a glance

| Class | Items | Where detailed |
|---|---|---|
| **Established** | R-01 – R-19 below; E-01 – E-16 | §1, `OWNER_DECISIONS.md` §A |
| **Team-decided** | Tenancy model, shared customer profile, role mechanism, security model, review mechanism, inventory ledger, AI recommend-only, i18n-ready, neutral theme, privacy baseline | `OWNER_DECISIONS.md` §B (T-01–T-18) |
| **Unrecorded** (reported discussed) | Third branch, franchise restrictions, language, billing role, accountant scope, login method, branding, privacy requirements, timeline | `OWNER_DECISIONS.md` §C |
| **Open by phase** | Per-phase business decisions | `OPEN_QUESTIONS.md` |

## 1. Confirmed requirements

### 1.1 From the client brief and the infographic

| ID | Requirement | Source |
|---|---|---|
| R-01 | One platform for one owner managing multiple salons/branches | Brief; infographic "Multi-Branch Setup" |
| R-02 | Owner can switch between branches and view consolidated + branch-wise reports | Brief; infographic |
| R-03 | Branch-level data isolation; branch managers see only authorised branches | Brief; infographic |
| R-04 | Five roles: Owner/Super Admin, Branch Admin/Manager, Accountant, Staff, Customer | Brief (infographic shows four portals: Customer, Staff, Branch Admin, Central Admin/Owner) |
| R-05 | **Customer portal:** register/login, browse services & staff, book/reschedule, reviews & complaints, track history & invoices | Infographic |
| R-06 | **Staff portal:** view assigned bookings, confirm/update status, enter product usage, attendance & leave, view work schedule | Infographic |
| R-07 | **Branch Admin portal:** daily operations, inventory & retail, billing & expenses, staff & payroll, branch-level reports | Infographic |
| R-08 | **Owner portal:** manage multiple salons, switch branches, consolidated reports, approve key actions, configure system & users | Infographic |
| R-09 | 7-step workflow: (1) Service discovery & booking [Customer] → (2) Scheduling & approval [System + Staff] → (3) Service execution [Salon] → (4) Product usage entry [Staff/Accountant] → (5) Billing & payment [Customer] → (6) Inventory update [Automatic] → (7) Reports & insights [Admin/Owner] | Infographic |
| R-10 | Scheduling: slot management, staff allocation, rescheduling, customer request acceptance | Infographic |
| R-11 | Inventory: product database, **service-to-product mapping**, quantity usage (infographic example "500ml − 150ml"), stock tracking & alerts, replenishment suggestions | Infographic; brief (600 ml − 150 ml = 450 ml) |
| R-12 | Retail management via computer vision: capture shelf image → YOLO product detection → product counting → stock estimation → stock **reconciliation** with records; discrepancies need human verification | Infographic; brief |
| R-13 | Finance & payroll: billing & invoices, daily expenses, salary/advances/deductions, payroll generation, payment history; salary advances/deductions/monthly salary must be traceable | Infographic; brief |
| R-14 | Staff management: attendance, leave requests & approval, work scheduling, monthly/daily performance, incentives | Infographic |
| R-15 | Customer experience: reviews, complaints & resolution, customer requests, feedback analysis. Brief: complaints tracked and resolved; feedback/review requests **must follow fair review practices**. The infographic's "≤3 → Admin, ≥4 → Google" routing conflicts with this; the brief's constraint governs and the mechanism is team-decided (T-10, §4) | Infographic; brief |
| R-16 | AI agents: Inventory, Scheduling, Quality, Customer Experience, coordinated by an Orchestrator that resolves conflicts and produces unified recommendations | Infographic; brief |
| R-17 | Customer churn prediction | Brief; infographic M12 |
| R-18 | Secure, centralised **multi-tenant database** covering customers, staff, bookings, inventory, retail sales, expenses, payroll, reviews, reports | Infographic "Data Layer" |
| R-19 | Delivery by module M01–M12, each with discuss → document → develop → test → demo → feedback → approve & freeze | Infographic |

### 1.2 Infographic module plan (client-supplied order)

M01 Foundation (Auth, Roles, Branches) · M02 Customer Portal · M03 Staff Portal · M04 Scheduling & Appointments · M05 Billing & Payments · M06 Inventory · M07 Retail Management (YOLO Vision) · M08 Expenses & Payroll · M09 Complaints & Reviews · M10 Reports & Staff Performance · M11 AI Agents (4 + Orchestrator) · M12 Churn Prediction & Deployment.

See `IMPLEMENTATION_ROADMAP.md` for a **proposed** reordering and the reasons (e.g., booking needs the service catalogue/scheduling before a customer portal is useful).

---

## 2. What the assets actually contain

### 2.1 Menu cards (Ladies "FLOW", Men "TONE") — service catalogue seed

Reviewed: Ladies pp. 1–12 (all service pages through the Treatments/"science of transformative care" pages); Men pp. 1–8 (through the treatments pages). **Later pages (skincare, nails, etc.) were not reviewed in this phase** — recommended for Phase 2 data capture.

Observed catalogue structure **[CONFIRMED]**:
- Categories: Cuts & Styling, Wash & Styling, World of Colours, Texture Matters (smoothening/straightening/keratin/botox/neoplex/nanoplastia), Style It Right (ironing/tongs/updo), Treatments & Hair Spa, Scalp Treatment, "Science of Transformative Care" (named therapies), Pure Opulence Hair Spa; Men also: shave/beard/moustache services.
- **Two price columns: Regular and Member** (printed "MEMEBER" — typo in source). Many services are "NA" for members.
- **Variant pricing by hair length**: Short | Medium | Long (3-tier or 2-tier "Medium | Long"), and some by streak/partial/full.
- "Best Seller" badges; footnotes "Above services includes shampoo and conditioning" and **"Taxes are applicable"**.
- Gender-specific menus with different prices for the same service name (e.g. Smoothening: Men 4000, Ladies 5000|7000|9000).

Data issues spotted (must be resolved with the owner before import) **[CONFIRMED observations]**:
- Ladies Treatments lists **"Frizz Ease" twice** with identical prices.
- Ladies Style-It-Right: Tongs member price printed **"1200 | 350"** (likely typo).
- Men "Intense alchemy" has **no price**; "Neoplex 3500 / Nanoplastia 4000 *on words* (onwards)" — open-ended pricing.
- `PDT MAPPING` prices vs. menu: Keratin Restore women 3533 (mapping) vs **3535** (menu).
- Menu variants like "Medium | Long" imply price depends on hair length chosen at service time.

### 2.2 `NATURAL PRODUCT MAPING WITH SERVICES.xlsx`

| Sheet | Content | Observation |
|---|---|---|
| `ADOOR` (≈34 rows) | Service → "Suggested by Naturals" product → actual product used (facials, men's grooming, hair spas, mani/pedi) | Branch-specific product choices; some "COMING SOON", "NOT AVAILABLE" |
| `ATTINGAL` (≈47 rows) | Same structure, with extra services | Layout shifted (data starts col E–H), cells largely blank elsewhere |
| `VARKALA` (≈14 rows) | Service category → **list of acceptable brands** only | No quantities; looser mapping: multiple brands per category |
| `PDT MAPPING` (≈95 rows) | Service → price → product/kit/brand → **quantity** | Quantities are partly numeric ("15–20 gms", "20 gms shampoo", "3–5 gms de-tan face") and partly **qualitative ("DEPENDS", "KIT", "TUBE")**; hair-spa quantities vary by length (short 30 g, medium 35–40 g, long 40–45 g, extra long 50–60 g); smoothening "100 gms max with offer, otherwise depends on length" |

Implications **[PROPOSED]**:
- Mapping is **three-tier**: (a) fixed quantity (grams), (b) length-dependent quantity, (c) **kit** (one kit per service) or "depends" (staff must record actual usage manually).
- Product mapping is **per-branch** (Adoor/Attingal/Varkala differ) → mapping must be branch-overridable.
- A mapping may reference a **brand/line**, not a SKU ("LOREAL, SCH, SP, BIOLAGE") → the system must support "any of these brands" and record which was actually used.
- Items flagged **EXPIRED** ("Hydra skin lightening", "Underarms") → product lifecycle / expiry matters.

### 2.3 `NATURALS.xlsx` — current consumable inventory records

- Sheets per branch/month: Adoor (`Adr`, `ADR OCT`), Attingal (`Attngl`, `ATNGL SEP`, `ATTNGL OCT`), Varkala (`Vrkl`, `VRKL SEP`, `VRKL OCT`). Titles read "CONSUMABLES NEW ATTINGAL", "CHERYLS", "ONAM" (a festival-period section). **[ASSUMPTION]** "Cheryls" is a supplier/brand section.
- Columns: product name, opening stock (O.QTY / O.STOCK SEP), EMPTY (used-up containers), closing/in-stock, then **daily columns 1–31 (and 1–n of the next month)** holding quantities used each day.
- Product groups: **Schwarzkopf (SCH) colour shades** (codes like `1-0`, `6--88`, `9--98`, `L--89`), developers 20/30/40 vol, Glatt (straightening), spa cream, blond lightener, **L'Oréal** (incl. items suffixed "RETAIL"), Seasoul and Naturals facial/pedi kits, Raaga (de-tan), Sensiglow, Panchathathwa, etc.
- Units are **mixed**: grams/ml for bulk (spa cream 8877, repair spa 15429), **counts of kits/tubes** for kits (e.g. Naturals Gold kit 80 → 74).
- Data-quality red flags **[CONFIRMED observations]**: negative "COUNT" values (e.g. −292.4, −119.3), negative opening-stock values (−487, −914), the same product repeated across months and branches with different layouts, zero rows, entries flagged "exp"/"EXPIRED", "not opened"/"OPENED" notes, and **column headers for days that wrap into the next month with no month label** (month boundary ambiguous).

Implications **[PROPOSED]**: this is the best evidence of how stock is really handled today — **manual daily consumption tallies in Excel**. SalonOS must support (a) **bulk consumption in g/ml, (b) kit/pack consumption, (c) opened-container tracking**, (d) expiry, (e) a one-time **cleaned opening-stock import** (do not import these sheets blindly).

### 2.4 Infographic (SalonOS Intelligent Workflow)
Authoritative for scope and module order. Notable concrete items: **review routing rule** (≤3 → Admin, ≥4 → Google); example usage "500 ml − 150 ml"; "Salon A (Adoor), Salon B (Attingal), Salon C (Trivandrum)"; visible brand: purple/violet palette, scissors-comb logo mark, soft pastel role colours (pink customer, blue staff, green branch admin, purple owner).

### 2.5 Capstone PDF
Reference only (see Overview §4). Useful guardrails it states: consented/staged video, **no facial identification or emotion inference**, human review for financial/personnel/customer-impacting/inventory-adjustment actions, video-only observation **cannot measure consumption precisely**, acceptance criteria are "targets, not guarantees", licence checks for models/music/data.

---

## 3. Business-logic requirements understood

| Area | Requirement as understood | Status |
|---|---|---|
| Inventory | A 600 ml bottle; 150 ml used in a service → 450 ml remaining. Stock must reflect consumption per service, per bottle/container. | **[CONFIRMED]** concept; **[OPEN]** how bottle vs. aggregate stock is tracked (see Q-INV-*) |
| Retail CV | Camera detects shelf products; detected quantity compared with records; discrepancy → **human verification** before any adjustment. | **[CONFIRMED]** |
| Multi-branch | Owner switches branches, sees consolidated reports; managers restricted to authorised branches. | **[CONFIRMED]** |
| Payroll | Advances, deductions, monthly salary computation all traceable. Rules (rates, commission, incentives, statutory deductions) not provided. | **[CONFIRMED]** need; **[OPEN]** rules |
| Complaints | Tracked to resolution. SLA, escalation, compensation approval not provided. | **[CONFIRMED]** need; **[OPEN]** |
| Reviews | Follow *fair review practices*. | **[CONFIRMED]**; see §4 |
| AI | 4 agents + Orchestrator; recommend; humans approve consequential actions. | **[CONFIRMED]** agents; approvals **[PROPOSED]** |

## 4. Review routing — resolved as a team decision (T-10)

The infographic routes ≤3★ privately to Admin and only ≥4★ to Google. That is **review gating**, which conflicts with the brief's requirement that feedback and review requests follow *fair review practices* (and with Google's review policies and consumer-protection rules — legal confirmation advised).

**Decision [TEAM, T-10]:** collect internal feedback from **every** customer; offer the **same** public review link to **every** customer; notify management of low ratings and route them into the complaint workflow. This satisfies the brief and the intent of the infographic (management learns quickly about unhappy customers). It is no longer an open owner question; the owner should simply be informed. Remaining Phase 9 items (SLA, compensation limits, per-branch Google links) are in `OPEN_QUESTIONS.md`.

## 5. Constraints and non-functional expectations (assumed from "real commercial SaaS")

- Security/privacy of customer data (India's **DPDP Act 2023** likely applies — **[ASSUMPTION]**, legal confirmation needed).
- Currency **INR**, GST on services — **[ASSUMPTION]**; menu says "Taxes are applicable" without rates. **[OPEN]** Q-BILL-*
- Mobile-first for staff and customers; desktop for managers/accountants. **[PROPOSED]**
- Auditability of money and stock. **[PROPOSED]**

## 6. Information still missing (by need, not repeated as a questionnaire)

- **Before Phase 3:** final branch list, franchise restrictions, price scope, menu corrections, remaining menu pages, service durations, mapping authority/quantities.
- **Before Phases 4–6:** booking/cancellation rules, attendance method, language scope, login method, branding, privacy requirements, billing role, accountant scope, GST, membership rules.
- **Before Phases 7–13:** usage-recording and stock-decrement rule, opening stock, payroll rules, complaint policy, KPIs, camera plan and detector licence route, Quality Agent definition, churn definition.

Authoritative, phase-ordered list: `OPEN_QUESTIONS.md`. Decision status of every item: `OWNER_DECISIONS.md`.

## 7. Changes from the previous revision

| Item | Before | Now |
|---|---|---|
| Review routing | Open owner question (Q-CX-1) | Team decision T-10; constraint from brief E-09 |
| Multi-organisation | Open owner question | Team decision T-01 (org-scoped model regardless) |
| Shared customer profile | Open question | Team default T-03 |
| Roles Receptionist / Accountant scope | Blocking P0 | Configurable roles (T-04); business answer needed only at Phase 6 |
| Language, branding, login method | P0 blockers | Foundation is i18n-ready, theme-neutral, auth-agnostic (T-07–T-09); answers needed Phase 4–5 |
| Branch list | P0 blocker | Branches are data (T-02); needed Phase 3 |
| Question count | ~90 questions | Phase-organised tracker of business decisions only |
