# Phase 3 Design — Catalogue, Staff, Product Master and Service–Product Mapping

Status: implemented and tested locally (migration `0002_catalogue_staff_mapping`). Not yet applied to a hosted database.
Legend: **[CONFIRMED]** from brief/assets · **[TEAM]** decided by the development team · **[OPEN]** owner decision still needed (`requirements/OPEN_QUESTIONS.md`).

## 1. The principle: support every plausible answer, decide none

All eight Phase 3 business questions (P3-01 … P3-08) are still unanswered. Rather than guess, the model is built so that **either answer works without a code change**, and data the owner has not supplied stays **empty** instead of defaulted.

| Open question | How the design stays neutral |
|---|---|
| P3-01 branch list | Branches are data; nothing in code or seed names a branch |
| P3-02 franchise restrictions | Nothing is mandated; prices/products are editable data. If a franchisor system is required later, the catalogue can stay the local source |
| P3-03 same prices everywhere? | Organization-level prices **plus** optional per-branch overrides (`branch_variant_overrides`). Unused = identical prices |
| P3-04 menu data errors | The importer **rejects** unreadable cells (`1200 \| 350`) with line numbers instead of guessing |
| P3-05 durations / remaining menus | `duration_minutes` is nullable; the UI flags "Duration not provided". Nothing is defaulted |
| P3-06 / P3-07 mapping authority and default quantities | A mapping line keeps the **original wording** (`source_text`); ranges stay ranges; "DEPENDS" becomes `actual` (staff enter the amount); no default or midpoint is ever computed |
| P3-08 designations | `staff_designations` is owner-defined; **zero rows seeded** |

Also not invented: tax, membership rules, who may override prices, whether customers see member prices (the printed menus show both columns publicly, so the API returns both).

## 2. Data model (12 tables; every one has `organization_id`, RLS enabled and forced)

```
service_categories 1─* services 1─* service_variants 1─* branch_variant_overrides *─1 branches
                         │                 │
                         │                 └──────────────┐
                         *                                │ (service_id, variant_id) composite FK
   staff_service_skills *─ staff_members 1─* staff_branch_assignments *─1 branches
                              │ designation (owner-defined)
                              └─ optional link to a login (user_profiles)

products 1─* product_group_members *─1 product_groups
   │                                        │
   └──────── service_product_mappings ──────┘   (exactly one of product / group; service; optional variant; optional branch)
```
Key rules enforced **in the database**:
- Composite foreign keys `(organization_id, x_id)` so a row can never reference another tenant's parent (tested even with the RLS-bypassing owner connection).
- A mapping's variant must belong to its service (`(service_id, variant_id)` FK).
- `service_variants`: unique label per service (case-insensitive), at most one unlabeled "standard" variant, prices ≥ 0, member price must be empty when "not available to members".
- `services`: unique name per audience (women/men/all) among non-archived rows — the menus reuse names across audiences **[CONFIRMED]**.
- `service_product_mappings`: target is a product **xor** a group; mode/quantity/unit shape is enforced with null-safe CHECKs (found and fixed during testing: a `fixed` line with a NULL quantity used to slip through because `NULL > 0` is NULL); an active line must carry `approved_at`; uniqueness treats NULL branch/variant as equal.
- No hard deletes: removal is a status change (`is_active=false` on join tables); the app role has no DELETE.
- Money is `numeric(12,2)`, quantities `numeric(12,3)`; the API serializes them as decimal **strings**.

## 3. Business rules and team decisions

| ID | Decision | Why |
|---|---|---|
| T-19 | **Mapping resolution** (pure function, `mapping_resolution.py`): only approved lines in their date window count; each component (product or group) is resolved independently; most specific wins — *branch+variant > branch > organization+variant > organization*; an `excluded` line removes an inherited component at that scope | Gives per-branch overrides (confirmed need: branch sheets differ) and length-dependent amounts without duplicating shared components such as shampoo |
| T-20 | **Draft → approve**: manual and imported lines start as `draft`; a person approves (`approved_by`, `approved_at`, audited). Approval needs the service not archived, the product/group **active**, and no overlapping approved line | Delivers the Phase 3 exit criterion "owner approves line by line" and keeps unreviewed data out of stock logic |
| T-21 | **Approved lines are immutable** except end-dating and notes; to change an amount, add a new line from a later date | Traceable history |
| T-22 | **A service can be `active` only when every live variant has a regular price**; otherwise it stays draft | Never sell/show an unpriced item; never default a price to 0 |
| T-23 | Non-managers (and customers) only ever see **active** services/variants/products/lines; drafts, inactive and archived are manager-only — enforced by RLS | Draft data must not leak to customers or staff |
| T-24 | **Branch-level permissions are configuration**: policies use `has_permission(org, branch, perm)`, so granting `catalogue.manage` or `mapping.manage` to a *branch-scoped role* lets that branch set its own overrides/lines — no code change. By default **only owners** manage; branch managers are read-only | P3-03 unanswered. Proven by tests that create such a role as pure data |
| T-25 | Staff: managers see only staff **assigned to their branch**; contact details (phone/email) are returned only to organization-wide staff managers; audit entries never contain contact details | Privacy by default |
| T-26 | Units are `g`, `ml`, `piece`, `kit`; quantities must use the **product's own unit** (no conversion); a group's members share one unit; a product's unit cannot change while referenced | Prevents silent unit errors in future stock maths |
| T-27 | **Imports are CSV, draft-only, all-or-nothing under `--commit`, dry-run by default**; any row error blocks saving the whole file | The owner reviews, fixes the source, reruns; nothing half-imported |

## 4. Permissions added (reference data, migration-seeded)

`catalogue.read/manage`, `staff.read/manage`, `product.read/manage`, `mapping.read/manage`.

| Role | catalogue | staff | product | mapping |
|---|---|---|---|---|
| Owner | read+manage | read+manage | read+manage | read+manage |
| Branch manager | read | read (own branch) | read | read |
| Accountant | read | read | read | read |
| Staff | read | — | read | read |
| Customer | read | — | — | — |

These bundles are **proposals** (`USER_ROLES_AND_PERMISSIONS.md`) and are plain rows: the owner can change them without code changes.

## 5. API (all under `/api/v1/organizations/{organization_id}`)

| Area | Endpoints |
|---|---|
| Catalogue | `GET/POST /service-categories` · `PATCH …/{id}` · `GET/POST /services` · `GET/PATCH /services/{id}` · `POST /services/{id}/variants` · `PATCH …/variants/{vid}` · `GET /branches/{bid}/catalogue` · `PUT /branches/{bid}/variants/{vid}/override` |
| Staff | `GET/POST /staff-designations` · `PATCH …` · `GET/POST /staff` · `GET/PATCH /staff/{id}` · `PUT /staff/{id}/branches` · `PUT /staff/{id}/skills` |
| Products | `GET/POST /products` · `PATCH …` · `GET/POST /product-groups` · `PATCH …` · `PUT /product-groups/{id}/members` |
| Mapping | `GET/POST /service-mappings` · `PATCH …/{id}` · `POST …/{id}/approve` · `POST …/{id}/archive` · `GET /services/{id}/effective-mapping?branch_id=&variant_id=&on=` |

Conventions: list endpoints paginate (`limit`/`offset`, max 200) and filter; requests reject unknown fields (tenant keys cannot be smuggled in); every mutation is audited with the actor; errors use the standard envelope; a branch id from another organization is a 404.

## 6. Where each requirement lives

| Phase 3 item (roadmap) | Delivered in |
|---|---|
| Service catalogue: categories, variants by length, Regular/Member prices, durations | `catalogue_service.py`, `CataloguePage` / `ServiceSheet` |
| Import from menus after cleansing | `import_service.py` + CLI (`DATA_IMPORT.md`) — drafts, line-numbered errors |
| Staff profiles, skills, branch assignment | `staff_service.py`, `TeamPage` / `StaffSheet` |
| Product master (consumable + retail), units | `product_service.py`, `ProductsPage` |
| Service–product mapping with branch overrides | `mapping_service.py`, `mapping_resolution.py`, `MappingPage` |
| Owner reviews/approves line by line | draft → approve flow (API + UI), audit trail |

## 7. Not in Phase 3 (deliberately)
Prices/tax calculation and invoicing (Phase 6), availability and booking (Phase 4), stock quantities and movements (Phase 7), salary/attendance (Phase 8), a UI for CSV import (CLI only for now), a membership-management UI.

## 8. Evidence the data model fits the real material
The quantity parser was run (locally, counts only — no data kept) over the real `PDT MAPPING` quantity column: 35 non-empty cells → 14 fixed amounts, 8 ranges, 7 "staff enter" (DEPENDS and similar), **6 unreadable cells flagged for a person** (several amounts in one cell, "TUBE"). 0 values were guessed.
