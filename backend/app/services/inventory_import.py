"""Safe stock-sheet import: inspect -> preview (validation report) -> approve (opening stock) or reject.

Principles (docs/development/INVENTORY_IMPORT_GUIDE.md):
  * Nothing is imported blindly. A preview classifies every row; only CLEAN rows can become opening stock, and only
    after a person with `inventory.import.approve` supplies the cut-off date and a note.
  * Rows that are ambiguous are EXCLUDED and reported, never guessed: negative values, text in a quantity cell, a
    cell note (EXPIRED, EMPTY, "bottle weight"...), names repeated in the sheet, names that match no product or
    several products, unknown or missing units, products that already have stock history at the branch.
  * Products are matched to the existing Phase 3 product master; the importer never creates products.
  * The approval writes every clean row in ONE transaction (all or nothing), through the same ledger as everything
    else, and is idempotent. An approved batch can never be applied twice.
  * Nothing is read from or written to disk; the uploaded file is parsed in memory and only the validated rows and
    the report are kept (the file's SHA-256 identifies it).
"""

import csv
import hashlib
import io
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.core.permissions import Perm
from app.models import InventoryImportBatch, Product, StockMovement
from app.schemas.inventory import ImportBatchRead, ImportMapping, ImportPreviewRead
from app.services import inventory_service as inv
from app.services.audit_service import record_audit_event
from app.services.inventory_units import UnitError, to_base

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 20000
UNIT_ALIASES = {
    "g": "g", "gm": "g", "gms": "g", "gram": "g", "grams": "g",
    "kg": "kg", "kgs": "kg",
    "ml": "ml", "l": "l", "ltr": "l", "litre": "l", "liter": "l",
    "pc": "piece", "pcs": "piece", "piece": "piece", "pieces": "piece", "nos": "piece", "no": "piece",
    "kit": "kit", "kits": "kit",
}  # fmt: skip
NOTE_WORDS = re.compile(r"\b(EXP|EXPIRED|EMPTY|OPENED|NOT OPENED|NEW|BOX|WEIGHT)\b", re.I)


class ImportFileError(UnprocessableError):
    code = "import_file_invalid"
    message = "The file could not be read."


@dataclass
class Cell:
    value: Any
    note: str | None = None
    formula: bool = False


@dataclass
class Sheet:
    name: str
    rows: list[list[Cell]] = field(default_factory=list)  # 1-based row r is rows[r - 1]


def column_letter(index: int) -> str:
    out = ""
    while index:
        index, rem = divmod(index - 1, 26)
        out = chr(65 + rem) + out
    return out


def column_index(spec: str, header: list[Cell] | None) -> int | None:
    """0-based column from a letter ('B') or a header text ('PRODUCTS')."""
    text = spec.strip()
    if re.fullmatch(r"[A-Za-z]{1,3}", text):
        number = 0
        for ch in text.upper():
            number = number * 26 + (ord(ch) - 64)
        return number - 1
    if header:
        for i, cell in enumerate(header):
            if isinstance(cell.value, str) and cell.value.strip().lower() == text.lower():
                return i
    return None


# --------------------------------------------------------------------------- reading files
def _csv_value(raw: str) -> Any:
    """CSV has no types: a plain number becomes a number, anything else stays text (and is then reported)."""
    value = raw.strip()
    if value == "":
        return None
    if re.fullmatch(r"-?\d+(\.\d+)?", value):
        return Decimal(value)
    return value


def read_sheets(content: bytes, filename: str) -> list[Sheet]:
    if len(content) > MAX_BYTES:
        raise ImportFileError("The file is larger than 5 MB.")
    lower = filename.lower()
    if lower.endswith(".csv"):
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ImportFileError("A CSV file must be UTF-8.") from exc
        rows = [[Cell(_csv_value(v)) for v in row] for row in csv.reader(io.StringIO(text))]
        if len(rows) > MAX_ROWS:
            raise ImportFileError("Too many rows.")
        return [Sheet("CSV", rows)]
    if not lower.endswith(".xlsx"):
        raise ImportFileError("Upload an .xlsx or .csv file.")
    import openpyxl
    from openpyxl.utils.exceptions import InvalidFileException

    try:
        values = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
        formulas = openpyxl.load_workbook(io.BytesIO(content), data_only=False)
    except (InvalidFileException, OSError, KeyError, ValueError) as exc:
        raise ImportFileError("This is not a readable .xlsx workbook.") from exc
    except Exception as exc:  # noqa: BLE001 - openpyxl raises many types for corrupt zips
        raise ImportFileError("This is not a readable .xlsx workbook.") from exc
    sheets: list[Sheet] = []
    for ws in values.worksheets:
        if ws.sheet_state != "visible":
            continue
        if ws.max_row > MAX_ROWS * 4:
            raise ImportFileError(f"Sheet '{ws.title}' is too large.")
        wf = formulas[ws.title]
        sheet = Sheet(ws.title)
        last_used = 0
        for r in range(1, ws.max_row + 1):
            row: list[Cell] = []
            has_any = False
            for c in range(1, min(ws.max_column, 120) + 1):
                cell = ws.cell(r, c)
                fcell = wf.cell(r, c)
                is_formula = isinstance(fcell.value, str) and fcell.value.startswith("=")
                note = cell.comment.text.strip() if cell.comment else None
                if cell.value is not None or note:
                    has_any = True
                row.append(Cell(cell.value, note, is_formula))
            sheet.rows.append(row)
            if has_any:
                last_used = r
        sheet.rows = sheet.rows[:last_used]
        sheets.append(sheet)
    return sheets


def _show(value: Any) -> str | None:
    if value is None:
        return None
    return str(value)[:60]


def inspect_file(content: bytes, filename: str) -> dict[str, Any]:
    sheets = read_sheets(content, filename)
    out = []
    for sheet in sheets:
        width = max((len(r) for r in sheet.rows[:30]), default=0)
        out.append(
            {
                "name": sheet.name,
                "rows": len(sheet.rows),
                "columns": min(width, 26),
                "column_letters": [column_letter(i + 1) for i in range(min(width, 26))],
                "sample": [
                    {"row": i + 1, "cells": [_show(c.value) for c in row[:26]]}
                    for i, row in enumerate(sheet.rows[:12])
                ],
            }
        )
    return {
        "filename": filename,
        "sha256": hashlib.sha256(content).hexdigest(),
        "sheets": out,
        "units_note": (
            "Stock sheets usually carry no unit. Map a unit column, or explicitly confirm that every quantity "
            "is in the matched product's own base unit."
        ),
    }


# --------------------------------------------------------------------------- validation
def normalise(name: str) -> str:
    return re.sub(r"[^A-Z0-9]+", " ", name.upper()).strip()


@dataclass
class Classified:
    clean: list[dict[str, Any]] = field(default_factory=list)
    excluded: list[dict[str, Any]] = field(default_factory=list)
    skipped_blank: int = 0
    section_labels: int = 0


def _number(value: Any) -> Decimal | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float | Decimal):
        try:
            return Decimal(str(value))
        except InvalidOperation:
            return None
    return None


def classify_rows(
    session: Session,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    sheet: Sheet,
    mapping: ImportMapping,
    kits_may_be_partial: bool | None,
) -> Classified:
    header_cells = (
        sheet.rows[mapping.header_row - 1] if mapping.header_row <= len(sheet.rows) else []
    )
    name_col = column_index(mapping.name_column, header_cells)
    qty_col = column_index(mapping.quantity_column, header_cells)
    unit_col = column_index(mapping.unit_column, header_cells) if mapping.unit_column else None
    code_col = column_index(mapping.code_column, header_cells) if mapping.code_column else None
    if name_col is None or qty_col is None:
        raise ImportFileError("The name or quantity column could not be found in the sheet.")
    if mapping.unit_column and unit_col is None:
        raise ImportFileError("The unit column could not be found in the sheet.")
    products = list(
        session.scalars(
            select(Product).where(Product.organization_id == org, Product.status != "archived")
        )
    )
    by_name: dict[str, list[Product]] = {}
    by_code: dict[str, list[Product]] = {}
    for p in products:
        by_name.setdefault(normalise(p.name), []).append(p)
        for code in (p.sku, p.barcode):
            if code:
                by_code.setdefault(code.strip().upper(), []).append(p)
    with_history = set(
        session.scalars(
            select(StockMovement.product_id).where(
                StockMovement.organization_id == org, StockMovement.branch_id == branch_id
            )
        )
    )
    start = mapping.first_data_row or mapping.header_row + 1
    end = min(mapping.last_data_row or len(sheet.rows), len(sheet.rows))
    seen: dict[str, list[int]] = {}
    staged: list[dict[str, Any]] = []
    result = Classified()

    def cell(row: list[Cell], col: int | None) -> Cell:
        return row[col] if col is not None and col < len(row) else Cell(None)

    for number in range(start, end + 1):
        row = sheet.rows[number - 1]
        name_cell, qty_cell = cell(row, name_col), cell(row, qty_col)
        raw_name = str(name_cell.value).strip() if name_cell.value is not None else ""
        if not raw_name:
            result.skipped_blank += 1
            continue
        if (
            qty_cell.value is None
            and not qty_cell.note
            and not name_cell.note
            and all(c.value is None for i, c in enumerate(row) if i != name_col)
        ):
            result.section_labels += 1  # a heading such as a brand name
            continue
        item: dict[str, Any] = {
            "row": number,
            "name": raw_name,
            "quantity_raw": _show(qty_cell.value),
            "reasons": [],
            "notes": [n for n in (name_cell.note, qty_cell.note) if n],
        }
        seen.setdefault(normalise(raw_name), []).append(number)
        staged.append(item | {"_qty": qty_cell, "_row": row})
    for item in staged:
        reasons: list[str] = item["reasons"]
        quantity_cell: Cell = item.pop("_qty")
        row = item.pop("_row")
        if len(seen[normalise(item["name"])]) > 1:
            reasons.append("duplicate_name_in_sheet")
        if item["notes"]:
            reasons.append("cell_note_needs_review")
        if NOTE_WORDS.search(item["name"]):
            reasons.append("name_contains_status_word")
        if quantity_cell.formula and quantity_cell.value is None:
            reasons.append("formula_without_value")
        qty = _number(quantity_cell.value)
        if quantity_cell.value is None:
            reasons.append("quantity_missing")
        elif qty is None:
            reasons.append("text_in_quantity")
        elif qty < 0:
            reasons.append("negative_value")
        elif qty == 0:
            reasons.append("zero_quantity")
        # product match
        candidates: list[Product] = []
        if code_col is not None:
            code = cell(row, code_col).value
            if code is not None:
                candidates = by_code.get(str(code).strip().upper(), [])
        if not candidates:
            candidates = by_name.get(normalise(item["name"]), [])
        product: Product | None = None
        if not candidates:
            reasons.append("no_matching_product")
        elif len(candidates) > 1:
            reasons.append("ambiguous_product_match")
        else:
            product = candidates[0]
            if product.id in with_history:
                reasons.append("product_already_has_stock_history")
        unit = None
        if unit_col is not None:
            raw_unit = cell(row, unit_col).value
            unit = UNIT_ALIASES.get(str(raw_unit).strip().lower()) if raw_unit is not None else None
            if unit is None:
                reasons.append("unknown_or_missing_unit")
        elif not mapping.assume_product_base_unit:
            reasons.append("unit_not_confirmed")
        elif product is not None:
            unit = product.base_unit
        base = None
        if product is not None and qty is not None and qty > 0 and unit is not None:
            try:
                base = to_base(
                    qty, unit, product.base_unit, kits_may_be_partial=kits_may_be_partial
                )
            except UnitError as exc:
                reasons.append("unit_or_quantity_invalid")
                item["detail"] = exc.message
        if reasons or product is None or base is None or unit is None:
            result.excluded.append(item)
        else:
            result.clean.append(
                {
                    "row": item["row"],
                    "name": item["name"],
                    "product_id": str(product.id),
                    "product_name": product.name,
                    "quantity": str(qty),
                    "unit": unit,
                    "base_quantity": str(base),
                    "base_unit": product.base_unit,
                }
            )
    return result


def _batch_read(batch: InventoryImportBatch) -> ImportBatchRead:
    return ImportBatchRead(
        id=batch.id,
        branch_id=batch.branch_id,
        source_filename=batch.source_filename,
        sheet_name=batch.sheet_name,
        status=batch.status,
        summary=batch.summary,
        as_of_date=batch.as_of_date,
        created_at=batch.created_at,
        approved_at=batch.approved_at,
        result=batch.result,
    )


def preview_import(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    content: bytes,
    filename: str,
    mapping: ImportMapping,
) -> ImportPreviewRead:
    """Validate a sheet and store the preview. Has NO effect on stock."""
    inv.require(ctx, Perm.INVENTORY_IMPORT_PREVIEW, org, branch_id)
    inv.get_branch(session, org, branch_id)
    sheets = read_sheets(content, filename)
    sheet = next((s for s in sheets if mapping.sheet is None or s.name == mapping.sheet), None)
    if sheet is None:
        raise ImportFileError("The chosen sheet does not exist in the file.")
    settings = inv.settings_row(session, org)
    result = classify_rows(
        session, org, branch_id, sheet, mapping, settings.kits_may_be_partial if settings else None
    )
    reasons: dict[str, int] = {}
    for item in result.excluded:
        for r in item["reasons"]:
            reasons[r] = reasons.get(r, 0) + 1
    digest = hashlib.sha256(content).hexdigest()
    already = session.scalar(
        select(func.count())
        .select_from(InventoryImportBatch)
        .where(
            InventoryImportBatch.organization_id == org,
            InventoryImportBatch.branch_id == branch_id,
            InventoryImportBatch.source_sha256 == digest,
            InventoryImportBatch.sheet_name == sheet.name,
            InventoryImportBatch.status == "approved",
        )
    )
    summary = {
        "rows_in_sheet": len(sheet.rows),
        "clean": len(result.clean),
        "excluded": len(result.excluded),
        "blank_rows": result.skipped_blank,
        "section_labels": result.section_labels,
        "excluded_by_reason": reasons,
        "same_file_already_approved": bool(already),
        "assumed_product_base_unit": mapping.assume_product_base_unit and not mapping.unit_column,
        "excluded_rows": result.excluded[:500],
        "note": (
            "Only clean rows can become opening stock, after an authorized person approves them with a cut-off "
            "date. Excluded rows need the owner's review (open question P7-02)."
        ),
    }
    batch = InventoryImportBatch(
        id=uuid.uuid4(),
        organization_id=org,
        branch_id=branch_id,
        source_filename=filename[:255],
        source_sha256=digest,
        sheet_name=sheet.name,
        mapping=mapping.model_dump(mode="json"),
        summary=summary,
        clean_rows=result.clean,
        created_by=ctx.profile_id,
    )
    session.add(batch)
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="inventory.import_previewed",
        resource_type="inventory_import",
        resource_id=batch.id,
        organization_id=org,
        branch_id=branch_id,
        metadata={
            "filename": filename[:255],
            "sheet": sheet.name,
            "clean": len(result.clean),
            "excluded": len(result.excluded),
        },
    )
    return ImportPreviewRead(
        batch=_batch_read(batch), clean_rows=result.clean, excluded_rows=result.excluded
    )


def get_import(session: Session, org: uuid.UUID, batch_id: uuid.UUID) -> InventoryImportBatch:
    batch = session.scalars(
        select(InventoryImportBatch).where(
            InventoryImportBatch.organization_id == org, InventoryImportBatch.id == batch_id
        )
    ).first()
    if batch is None:
        raise NotFoundError()
    return batch


def read_import(session: Session, org: uuid.UUID, batch_id: uuid.UUID) -> ImportPreviewRead:
    batch = get_import(session, org, batch_id)
    return ImportPreviewRead(
        batch=_batch_read(batch),
        clean_rows=list(batch.clean_rows),
        excluded_rows=list(batch.summary.get("excluded_rows", [])),
    )


def list_imports(
    session: Session, org: uuid.UUID, branch_id: uuid.UUID | None, limit: int, offset: int
) -> tuple[list[ImportBatchRead], int]:
    query = select(InventoryImportBatch).where(InventoryImportBatch.organization_id == org)
    if branch_id:
        query = query.where(InventoryImportBatch.branch_id == branch_id)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = session.scalars(
        query.order_by(InventoryImportBatch.created_at.desc()).limit(limit).offset(offset)
    )
    return [_batch_read(b) for b in rows], int(total)


def approve_import(
    session: Session, ctx: AuthContext, org: uuid.UUID, batch_id: uuid.UUID, as_of: date, note: str
) -> ImportBatchRead:
    """Write every clean row as opening stock in one transaction, or nothing."""
    batch = session.scalars(
        select(InventoryImportBatch)
        .where(InventoryImportBatch.organization_id == org, InventoryImportBatch.id == batch_id)
        .with_for_update()
    ).first()
    if batch is None:
        raise NotFoundError()
    inv.require(ctx, Perm.INVENTORY_IMPORT_APPROVE, org, batch.branch_id)
    if batch.status == "approved":
        return _batch_read(batch)  # idempotent: never applied twice
    if batch.status != "previewed":
        raise ConflictError("This import was rejected.")
    if as_of > datetime.now(UTC).date():
        raise inv.StockError("The cut-off date cannot be in the future.")
    if not batch.clean_rows:
        raise inv.StockError("There are no clean rows to import.")
    again = session.scalar(
        select(func.count())
        .select_from(InventoryImportBatch)
        .where(
            InventoryImportBatch.organization_id == org,
            InventoryImportBatch.branch_id == batch.branch_id,
            InventoryImportBatch.source_sha256 == batch.source_sha256,
            InventoryImportBatch.sheet_name == batch.sheet_name,
            InventoryImportBatch.status == "approved",
        )
    )
    if again:
        raise ConflictError("This sheet was already imported for this branch.")
    key = f"import-{batch.id}"
    request_hash = inv.stable_hash({"batch": str(batch.id), "as_of": str(as_of)})
    occurred = datetime.combine(as_of, datetime.min.time().replace(hour=12), tzinfo=UTC)
    written = 0
    try:
        with session.begin_nested():
            for number, row in enumerate(batch.clean_rows, start=1):
                product_id = uuid.UUID(row["product_id"])
                if session.scalar(
                    select(func.count())
                    .select_from(StockMovement)
                    .where(
                        StockMovement.branch_id == batch.branch_id,
                        StockMovement.product_id == product_id,
                    )
                ):
                    raise ConflictError(
                        "A product in this preview received stock after the preview was made. Preview again."
                    )
                facts = inv.product_facts(session, org, product_id)
                inv.add_movement(
                    session,
                    ctx,
                    org,
                    batch.branch_id,
                    facts,
                    movement_type="opening",
                    base_quantity=Decimal(row["base_quantity"]),
                    entered_quantity=Decimal(row["quantity"]),
                    entered_unit=row["unit"],
                    key=key,
                    line_no=number,
                    request_hash=request_hash,
                    reason=f"Opening stock import: {note}",
                    reference_type="import",
                    reference_id=batch.id,
                    occurred_at=occurred,
                )
                written += 1
            batch.status = "approved"
            batch.approved_by = ctx.profile_id
            batch.approved_at = datetime.now(UTC)
            batch.as_of_date = as_of
            batch.result = {"movements_written": written, "note": note}
            session.flush()
    except IntegrityError as exc:
        raise ConflictError("This import could not be applied.") from exc
    except DBAPIError as exc:
        raise inv._translate(exc) from exc
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="inventory.import_approved",
        resource_type="inventory_import",
        resource_id=batch.id,
        organization_id=org,
        branch_id=batch.branch_id,
        metadata={"as_of_date": str(as_of), "movements": written, "note": note},
    )
    return _batch_read(batch)


def reject_import(
    session: Session, ctx: AuthContext, org: uuid.UUID, batch_id: uuid.UUID
) -> ImportBatchRead:
    batch = get_import(session, org, batch_id)
    inv.require(ctx, Perm.INVENTORY_IMPORT_APPROVE, org, batch.branch_id)
    if batch.status == "approved":
        raise ConflictError("An approved import cannot be rejected; record reversals instead.")
    if batch.status == "previewed":
        batch.status = "rejected"
        batch.rejected_by = ctx.profile_id
        batch.rejected_at = datetime.now(UTC)
        session.flush()
        record_audit_event(
            session,
            actor_user_id=ctx.profile_id,
            action="inventory.import_rejected",
            resource_type="inventory_import",
            resource_id=batch.id,
            organization_id=org,
            branch_id=batch.branch_id,
            metadata={},
        )
    return _batch_read(batch)
