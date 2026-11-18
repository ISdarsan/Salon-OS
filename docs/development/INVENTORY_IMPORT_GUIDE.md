# Inventory import guide and source-workbook analysis (Phase 7)

This guide has two parts: **what the existing workbooks actually contain** (a measured analysis, done before any code was written) and **how the safe import works**. Observations (things that were measured) are kept apart from interpretations (things that look likely but are **not confirmed by the owner**).

> The workbooks are confidential business documents. They stay in the root `assets/` folder, which is git-ignored. Nothing in this repository contains their data: the tests build synthetic workbooks in memory, and this guide quotes only sheet names, column headings, counts and a few generic terms. Counts below were produced by a script that applies simple, stated heuristics, so treat them as approximate (±a few rows), not as audited totals.

## Part 1 — What the workbooks contain

### 1.1 `assets/NATURALS.xlsx` — stock sheets (8 visible sheets, no hidden sheets)

| Sheet | Branch (interpretation) | Layout actually found | Product-like rows | Rows with usage | Rows all empty/zero |
|---|---|---|---|---|---|
| `Adr` | Adoor | A `PRODUCT NAME`, B `COUNT`, C `C.STOCK JULY`, D `O.STOCK SEP`, E `TOTAL USED`, F `CLOSING`, then 42 day columns (1…31, then 1…11) | ~292 | ~152 | ~116 |
| `Vrkl` | Varkala | A `SL.NO`, B `PRODUCTS`, D `O.QTY`, E `EMPTY`, F `C.QTY`, 41 day columns; labels `CHERYLS` (A2) and `ONAM` (AF2) | ~195 | ~76 | ~69 |
| `Attngl` | Attingal | `CONSUMABLES NEW ATTINGAL`; A `SL.NO`, B `PRODUCTS`; same `CHERYLS`/`ONAM` labels; 43 day columns | ~211 | ~96 | ~82 |
| `ATNGL SEP` | Attingal, "Sep" | A `PRODUCTS`; opening in C (no heading), closing in E; 46 day columns | ~276 | ~101 | ~106 |
| `VRKL SEP` | Varkala, "Sep" | A `PRODUCTS`; opening in B (no heading), `C.QTY` in D; 44 day columns | ~227 | ~86 | ~98 |
| `ATTNGL OCT` | Attingal, "Oct" | headings in row 2: `O.QTY`, `EMPTY`, `C.QTY`; 45 day columns | ~278 | ~89 | ~112 |
| `VRKL OCT` | Varkala, "Oct" | `C.QTY`; 43 day columns | ~227 | ~73 | ~113 |
| `ADR OCT` | Adoor, "Oct" | A `PRODUCT NAME`, B `O.STOCK SEP`, C `EMPTY`, D `IN STOCK`; 35 day columns (1…31, then 1…4) | ~295 | ~125 | ~136 |

Observations that matter for importing:

* **No unit anywhere.** No sheet has a unit column. The only unit-like tokens are inside product names (`20VOL`/`30 VOL` developer strengths, a few `ML`/`GM`). Quantities are bare numbers whose unit (g, ml, piece, box…) is not stated; a cell `3BOX` appears once.
* **Different layouts per sheet.** The name column is A or B, the opening column is B, C, D or an unlabelled column, and the closing column is a formula. Only the three older sheets (`Adr`, `Vrkl`, `Attngl`) share a layout among themselves; the Sep/Oct sheets each differ. A fixed layout would be wrong for most sheets, hence the column-mapping step.
* **Closing is a formula** `opening − sum(day usage)`. It goes negative whenever recorded usage exceeds the opening figure. Negative **closing** values: ~45 (`Adr`), 3 (`Vrkl`), 15 (`Attngl`), 24 (`ATNGL SEP`), 8 (`VRKL SEP`), 14 (`ATTNGL OCT`), 2 (`VRKL OCT`), 34 (`ADR OCT`). Negative **opening** values: ~12 in `Adr`, 2 in `Vrkl`, 2 in `ATTNGL OCT`.
* **Some stored closings disagree with the formula** (cached value ≠ opening − usage): ~16 rows in `Adr`, 2 in `Vrkl`, 2 in `ATNGL SEP`, 9 in `ATTNGL OCT`, 2 in `VRKL OCT`.
* **Ambiguous month boundaries.** `Adr` carries `C.STOCK JULY` and `O.STOCK SEP` (August is absent), its day headers run 1…31 and then wrap to 1…11, and every sheet's day headers wrap after 30/31 (the sheet spans more than one calendar month). `ADR OCT` ends at day 4, i.e. into November. The sheets named SEP/OCT therefore do not cover exactly one month, and `Vrkl`/`Attngl` carry no month name at all.
* **Repeated names.** After normalising case and punctuation each sheet has 4–15 repeated product names (developers 20/30/40, `NO 1`…`NO 5`, `SCRUB`, `BLONDER`, `MASK`, `PURIFYING SHAMPOO`, and spelling variants such as `COLOUR SAVE SHAMPOO` / `COLOR SAVE SHAMPOO`). The Adoor sheets name colour tubes by shade code (for example `1-0`, `6--88`), which are not unique product names in a catalogue sense.
* **Free text inside number cells / notes.** `OPENED` (up to 30 per sheet), `NOT OPENED`, `EXP`, `new`, `TOTAL BOX`, `PEDI`, `SKIN FACIAL`, `ONAM`; and cell comments such as `NEW=08/09`, `EMPTY=83`, `EXP=69`, `EXPIRED=749`, `almost expired`, `bottle weight=233`, `new bottle used=14/09`, `TO ATTINGAL 11/08 445=EXP`. Some product names themselves say `EXPIRED` (for example a product name with the suffix `EXPIRED`).
* **Hand-typed arithmetic** in opening cells (for example `=12+4`).
* **Section headings** appear as rows with a name and no numbers (brand or group names such as `SEASOUL`, `MATRIX`, `LOREAL`, `RAAGA`, `OLAPLEX`, `SKIN MIRACLE`, `VEDIC VALLY`); the day-sheet "SL.NO / PRODUCTS" header is repeated several times down a sheet.
* **Branches differ in what they stock.** Name overlap between sheets of the same branch is high (`Adr`∩`ADR OCT` ≈ 271 names; `ATNGL SEP`∩`ATTNGL OCT` ≈ 251; `VRKL SEP`∩`VRKL OCT` ≈ 203), but between branches it is low (`ADR OCT`∩`ATTNGL OCT` ≈ 29 names) because Adoor mainly lists colour and hair products while Attingal and Varkala list facial and treatment consumables.

Interpretations (**not confirmed**; recorded as open questions): that `Adr` is Adoor (the mapping workbook has an `ADOOR` sheet); that `EMPTY` counts finished containers; what `CHERYLS` and `ONAM` mark (the sheets show them as labels on row 2, `ONAM` at the column of the festival period); how `OPENED`/`NOT OPENED` should be counted; which figures are trusted and the cut-off date (P7-02).

### 1.2 `assets/NATURAL PRODUCT MAPING WITH SERVICES.xlsx` — service–product mapping (4 sheets)

| Sheet | Columns found | Notes |
|---|---|---|
| `ADOOR` (44 rows) | `SERVICE`, `SUGGESTED BY NATURALS`, `PRODUCT` | a facial/hair service list; the "suggested" and the "product" columns often differ (for example a suggested brand versus the product actually used) |
| `ATTINGAL` (rows 4–322, some merged cells) | same three columns | mostly the same lists as Adoor plus longer treatment lists |
| `VARKALA` (25 rows) | `SERVICE`, a men/women note, `PRODUCT` | brand lists only; **no quantities**; `KERATN` has `NIL` |
| `PDT MAPPING` (149 rows) | `SERVICE`, `PRODUCT/KIT`, `AMOUNT` (a **price**, not a stock amount), `PRODUCT/BRAND`, `QTY` | the only sheet with quantities |

`QTY` in `PDT MAPPING` mixes shapes: ranges (`15-20gms`), `DEPENDS`, `TUBE`, `KIT`, a minimum-length rule (`FOR MINIMUM LENGTH HAIR - 15-25gms`), a per-length ladder (`SHORT HAIR - 30gms  MEDIUM HAIR - 35-40gms  LONG HAIR - 40-45gms  EXTRA LONG HAIR-50-60gms`) and offer-dependent text (`FOR OFFER 100gms MAX WITHOUT OFFER DEPENDS UPON LENGTH`). The `AMOUNT` column holds prices such as `1200/1450`, `4500ONWARDS`, `5000/7000/9000` (Phase 6 open questions). This mapping was brought in by the Phase 3 importer as **drafts**; Phase 7 only ever uses lines that a person approved.

Open mapping questions (unchanged, now also P7-09…P7-11): is `PDT MAPPING` the approved standard; how do "suggested by Naturals" and the actual product differ and which governs; Varkala and colour quantities are missing.

### 1.3 Consequences for the importer

1. A fixed layout cannot work: the importer asks for the sheet, header row and name/quantity/unit columns.
2. There is no unit, so **a unit column must be mapped, or the person previewing must explicitly confirm** that every quantity is in the matched product's own base unit. Without either, **no row is clean**.
3. Negative values, text, cell notes, status words in the name, repeated names, unmatched products, unit conflicts and products that already have stock history are **excluded and reported**, never guessed.
4. Month boundaries and the cut-off date are the owner's decision: approval requires an explicit count date.
5. Product matching is against the existing Phase 3 product master; the importer never creates products.

## Part 2 — How the import works

Screens: **Inventory → Stock import** (needs `inventory.import.preview` at the branch; approval needs `inventory.import.approve`).

1. **Choose a file** (`.xlsx` or `.csv`, ≤ 5 MB, parsed in memory). *Inspect* lists the sheets, columns and a sample, with the file's SHA-256. Nothing is stored.
2. **Map**: sheet, header row, product column, quantity column, optional unit column and optional code column (matched against SKU/barcode), plus the explicit unit confirmation described above.
3. **Preview** classifies every row and stores a *preview batch* (`inventory_import_batches`: mapping, report, the clean rows). **A preview never changes stock.** Rows are matched by normalised name (case, punctuation and spacing ignored) or by code.
4. **Review the report.** Reasons you may see: `negative_value`, `text_in_quantity`, `quantity_missing`, `zero_quantity`, `cell_note_needs_review`, `name_contains_status_word`, `duplicate_name_in_sheet`, `no_matching_product`, `ambiguous_product_match`, `product_already_has_stock_history`, `unit_not_confirmed`, `unknown_or_missing_unit`, `unit_or_quantity_invalid`, `formula_without_value`. Headings (a name and nothing else) and blank rows are counted, not reported as errors.
5. **Approve** (owner): supply the **count date** (not in the future) and a note. All clean rows are written as `opening` ledger entries in **one transaction** (all or nothing), keyed by the batch so the approval is idempotent. A repeat approval changes nothing; approving a sheet whose identical file was already approved for the branch is refused; if any product received stock after the preview the whole approval is refused (**stale preview**) and nothing is written. **Reject** discards a preview.
6. Everything is audited (`inventory.import_previewed/approved/rejected`).

Excluded rows are for the owner to resolve in the source or through explicit stock entries later. **No real stock value is seeded by the system or by this repository.**

Not covered: service–product *mapping* imports (done in Phase 3 as draft-only CSV imports, `docs/development/DATA_IMPORT.md`); creating products from a sheet.
