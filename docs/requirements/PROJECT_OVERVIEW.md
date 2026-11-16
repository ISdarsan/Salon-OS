# SalonOS — Project Overview

**Status:** Phase 1 (Discovery) — awaiting developer/owner review
**Date:** 2026-11-16

**Legend used in all Phase 1 documents**

| Tag | Meaning |
|---|---|
| **[CONFIRMED]** | Stated by the client or visible in a provided asset |
| **[PROPOSED]** | Technical or product recommendation from this analysis; needs approval |
| **[ASSUMPTION]** | Inferred, not verified; must be validated with the salon owner |
| **[OPEN]** | Unresolved question; see `OPEN_QUESTIONS.md` |

---

## 1. Project state at the start of Phase 1

- `d:\SalonOS` contains **only an `assets/` folder** with 6 files. There is **no source code, no Git repository, no package manifest, no existing docs**. **[CONFIRMED]**
- All six assets were preserved untouched. The only change made is the new `docs/` directory.

### Assets inventory

| File | Size | What it is | Relevance |
|---|---|---|---|
| `SalonOS Intelligent Workflow Infographic.png` | 1.9 MB | One-page product plan: 4 portals, 7-step salon workflow, 6 business module groups, 4 AI agents + Orchestrator, multi-tenant data layer, multi-branch setup, module plan M01–M12, per-module dev workflow | **Primary requirements source.** Defines scope, roles, module order and some business rules (e.g. review routing) |
| `Ladies Menu Card.pdf` | 2.9 MB | Brand menu card ("FLOW") with ladies' services, **Regular vs Member price**, length-based price tiers (Short/Medium/Long), "Taxes are applicable" | Seed for service catalogue and pricing rules; shows **Naturals** branding |
| `Men Menu Card.pdf` | 2.3 MB | Brand menu card ("TONE") with men's services and Regular/Member prices | Same as above |
| `NATURAL PRODUCT MAPING WITH SERVICES.xlsx` | 27 KB | 4 sheets: `ADOOR`, `ATTINGAL`, `VARKALA` (service → product/brand suggestions per branch) and `PDT MAPPING` (service → price → product/brand → quantity in grams/kits) | **Core input for service–product consumption mapping** |
| `NATURALS.xlsx` | 838 KB | 8 monthly/branch stock sheets (`Adr`, `Vrkl`, `Attngl`, `ATNGL SEP`, `VRKL SEP`, `ATTNGL OCT`, `VRKL OCT`, `ADR OCT`): opening stock, daily usage columns 1–31, closing stock, by product group (Schwarzkopf shades, developers, L'Oréal, Seasoul, Naturals kits, Raaga…) | **Real consumable inventory records**; shows how stock is tracked today (manually, by day) |
| `Agentic_AI_Computer_Vision_15_Capstone_Projects (2).pdf` | 52 KB | A 20-day training/capstone programme document listing 15 projects, incl. #6 stock monitoring, #10 queue optimisation, #13 retail recommendation, #14 complaint resolution, #15 multi-agent command centre; includes safety/licensing guidance | Source of the AI/CV module ideas and of constraints (consent, no face ID, human approval). See §4 note |

Details of each asset are analysed in `CLIENT_REQUIREMENTS.md` §2.

## 2. What SalonOS is

SalonOS is a **multi-branch salon management platform** for one owner operating several branches. **[CONFIRMED]**

From the infographic: *"Single platform for multiple salons · Switch between branches · Branch-level data isolation · Consolidated and branch-wise reports."*

### Branches
- Spreadsheets name three branches: **Adoor, Attingal, Varkala**. **[CONFIRMED]**
- The infographic shows **Adoor, Attingal, and "Trivandrum"** as Salon A/B/C. **[CONFIRMED — but conflicts with the spreadsheets]** → **[OPEN]** Q-BR-1.

### Brand context
- Menu cards, product kits and the mapping workbook are all **Naturals**-branded ("World's fastest growing salon chain", KL-B code). **[ASSUMPTION]** the client operates **franchise outlets of the Naturals chain** in Kerala. This affects branding rules, mandatory price lists, approved suppliers and whether SalonOS may reuse the Naturals name/logo. **[OPEN]** Q-BIZ-1, Q-UX-1.

### Primary users
Central Owner/Super Admin · Branch Admin/Manager · Accountant · Staff · Customer (details in `USER_ROLES_AND_PERMISSIONS.md`).

### Intended capabilities
Scheduling, billing, consumable + retail inventory, service-product consumption, retail computer vision, expenses/payroll, attendance/leave, complaints/reviews, analytics, AI agents (Inventory, Scheduling, Quality, Customer Experience + Orchestrator), churn prediction.

## 3. Product principles (proposed)

1. **Workflow-first, not dashboard-first.** Each role opens into the task they do all day (front-desk board, today's bookings, stock to reorder), not a generic KPI wall. **[PROPOSED]**
2. **Inventory is a ledger, not a number.** Every change in stock is a traceable movement. **[PROPOSED]**
3. **Humans approve consequential actions.** AI recommends; people approve stock adjustments, refunds, payroll, compensation. (Echoed by the capstone document.) **[PROPOSED]**
4. **Security by construction.** Tenant and branch isolation enforced in the database, not only in UI. **[PROPOSED]**
5. **Incremental delivery with sign-off per phase**, as the infographic's per-module workflow prescribes (Discuss → Document → Develop → Test → Demo → Feedback → Approve & Freeze). **[CONFIRMED]**

## 4. Notes on the capstone PDF

The capstone PDF is a *training programme brief* (20 days, 3–5 members/team, proof-of-concept scope). It is **not** a statement of the salon owner's requirements. It is treated here as a **reference for AI/CV feasibility and safety practices**, not as client scope. **[ASSUMPTION]** that SalonOS may be (or may have originated as) a capstone/learning project that is also intended for a real salon. **[OPEN]** Q-GEN-1: confirm whether SalonOS is a commercial product, a real deployment, or both — this changes timeline, data-protection obligations and acceptance criteria.

## 5. Document map

| Document | Purpose |
|---|---|
| `requirements/CLIENT_REQUIREMENTS.md` | What the client asked for, what the assets prove, data-quality findings |
| `requirements/BUSINESS_MODULES.md` | 16-module analysis |
| `requirements/USER_ROLES_AND_PERMISSIONS.md` | Roles and proposed permission matrix |
| `requirements/OPEN_QUESTIONS.md` | Consolidated questions for the owner |
| `architecture/TECH_STACK_RECOMMENDATION.md` | Stack evaluation |
| `architecture/PROPOSED_SYSTEM_ARCHITECTURE.md` | Multi-tenant, security, data & AI architecture |
| `architecture/IMPLEMENTATION_ROADMAP.md` | Phased plan |
