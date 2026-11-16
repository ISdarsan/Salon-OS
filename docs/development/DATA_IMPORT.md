# Importing Catalogue, Products and Mapping Lines

Prepare data as UTF-8 CSV and import it from the command line. **Everything is created as DRAFT**; nothing is used by the system until a manager reviews and approves it in the app. The importers never guess: a cell they cannot read with confidence is reported with its line number and the row is skipped.

> The client's source files (menu cards, workbooks) are confidential and git-ignored. Prepare the CSVs locally and **do not commit them** (`import/` and `*.csv` under it are suggested private locations; add them to `.gitignore` if you use a folder in the repo).

## Commands (run from `backend/`)

```powershell
# 1. dry run (default): validates against the real database rules, saves nothing, prints a report
.\.venv\Scripts\python.exe -m app.cli import-products  --org <org-slug> --file products.csv
.\.venv\Scripts\python.exe -m app.cli import-catalogue --org <org-slug> --file catalogue.csv
.\.venv\Scripts\python.exe -m app.cli import-mappings  --org <org-slug> --file mappings.csv

# 2. when the report shows no ERROR lines, save as drafts
.\.venv\Scripts\python.exe -m app.cli import-catalogue --org <org-slug> --file catalogue.csv --commit
```
Order matters for mappings: **catalogue and products first**, then mappings (they refer to them by name).
If any row has an error, **nothing is saved** (not even the good rows): fix the CSV and rerun. Existing records are never overwritten; duplicates are reported as skipped. A successful commit writes an audit event (`import.<kind>`).

## catalogue.csv

| Column | Required | Notes |
|---|---|---|
| `service` | ✔ | Service name |
| `audience` | | `women` (alias `ladies`), `men`, `all` (default). The same name may exist once per audience |
| `category` | | Created if missing |
| `variant` | | Option name, e.g. `Short`, `Medium`, `Long`, `Partial`. Empty = the single standard option. Several rows with the same service/audience become its options |
| `variant_type` | | `standard`, `hair_length`, `area`, `quantity`, `other` (default `standard` without a variant name, otherwise `other` — never inferred) |
| `regular_price` | | Number, up to 2 decimals. **Empty = price unknown** (stays draft). `1200 \| 350` is an **error** |
| `member_price` | | Number, empty (unknown) or `NA` (not available to members) |
| `starting_price` | | `yes` for "onwards" prices |
| `duration_minutes` | | Whole number; empty if not provided (never guessed) |
| `best_seller` | | `yes` |
| `source_reference` | | Free text, e.g. "Ladies menu p.7" |

```csv
category,service,audience,variant,variant_type,regular_price,member_price,starting_price,duration_minutes,best_seller,source_reference
Hair Colour,Global Colour,women,Short,hair_length,3000,2700,,,,example
Hair Colour,Global Colour,women,Long,hair_length,4000,NA,,,,example
```
(Example values are synthetic.)

## products.csv

`name`✔, `base_unit`✔ (`g`, `ml`, `piece`, `kit`), `brand`, `product_line`, `kind` (`consumable` default, or `retail`), `pack_size`, `sku`, `barcode`, `shade_code`, `source_reference`.
Kits (facial, mani-pedi) are products measured in `kit`. Groups ("any of these brands") are created in the app (Products → Product groups) and referenced from mapping lines by name.

## mappings.csv

| Column | Required | Notes |
|---|---|---|
| `service` ✔, `target_name` ✔ | ✔ | Existing service and product (or group) names |
| `audience` | | Needed only when a service name exists for both women and men |
| `variant` | | Option name; empty = applies to every option |
| `branch_code` | | Empty = organization default; otherwise that branch's override |
| `target_type` | | `product` (default) or `group` |
| `target_brand` | | Disambiguates products with the same name |
| `quantity_text` | | The original wording, parsed as below |
| `effective_from` | | `YYYY-MM-DD`; default today |
| `source_reference`, `notes` | | Free text |

How `quantity_text` is read (case-insensitive; the original text is always kept on the line):

| Wording | Result |
|---|---|
| `20 gms`, `20gms`, `30 GM`, `500 ml`, `0.5 kg`, `2 pcs` | fixed amount (kg and l are converted to g and ml) |
| `15-20 gms`, `10 to 15 gms` | **range** (no default or midpoint is invented — open question P3-07) |
| `KIT` | one kit |
| `DEPENDS`, `VARIES`, `NIL`, empty | **actual** — staff enter the amount at service time |
| `100 gms max`, `20 gms shampoo` | kept, but the line is flagged "needs a careful look" |
| several amounts in one cell, `TUBE`, anything else | **error**: split it by hand (e.g. one row per option) |

The unit in the text must match the unit of the product, otherwise the row is an error (no conversion between g and ml).

## After importing
Open the app → **Service catalogue** (drafts are marked) → fix missing prices/durations → make services active; **Products** → activate; each service's **Product usage** page → review each line against the original wording and **Approve**. Lines for inactive products cannot be approved until the product is active.
