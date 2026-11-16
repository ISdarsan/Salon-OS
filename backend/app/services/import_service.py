"""CSV importers for the catalogue, product master and mapping lines.

Principles (Phase 3 exit criterion: "owner reviews and approves the imported data line by line"):
  * Everything imported is created as DRAFT. Nothing becomes active until a person approves it.
  * Rows that cannot be read with confidence are REPORTED with their line number and skipped; the importer
    never guesses a price, unit or quantity. A cell such as "1200 | 350" is an error to be fixed in the source.
  * Existing records are never overwritten; duplicates are reported as skipped.
  * The source text of every quantity is kept verbatim on the line.

The importers are pure application logic working on a Session. The CLI decides whether to commit or roll back
(dry run is the default), so the database constraints validate even a dry run.
"""

import csv
import io
import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import Branch, Product, ProductGroup, Service, ServiceCategory
from app.schemas.catalogue import CategoryCreate, ServiceCreate, VariantInput
from app.schemas.product import MappingCreate, ProductCreate
from app.services import catalogue_service, mapping_service, product_service
from app.services.quantity_text import parse_quantity_text

MAX_ROWS = 5000
TRUE_WORDS = {"1", "true", "yes", "y"}
AUDIENCE_ALIASES = {"all": "all", "women": "women", "ladies": "women", "men": "men"}


@dataclass
class Issue:
    line: int
    message: str


@dataclass
class ImportReport:
    kind: str
    rows_read: int = 0
    created: dict[str, int] = field(default_factory=dict)
    skipped_existing: int = 0
    errors: list[Issue] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)

    def count(self, what: str, n: int = 1) -> None:
        self.created[what] = self.created.get(what, 0) + n


def _rows(
    content: str, required: set[str], report: ImportReport
) -> list[tuple[int, dict[str, str]]]:
    reader = csv.DictReader(io.StringIO(content.lstrip("﻿")))
    headers = {(h or "").strip().lower() for h in (reader.fieldnames or [])}
    missing = required - headers
    if missing:
        report.errors.append(Issue(1, f"missing column(s): {', '.join(sorted(missing))}"))
        return []
    rows: list[tuple[int, dict[str, str]]] = []
    for index, raw in enumerate(reader, start=2):
        if index - 1 > MAX_ROWS:
            report.errors.append(Issue(index, f"more than {MAX_ROWS} rows; split the file"))
            break
        rows.append(
            (index, {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items() if k})
        )
    report.rows_read = len(rows)
    return rows


def _price(value: str, line: int, label: str, report: ImportReport) -> tuple[Decimal | None, bool]:
    """Returns (price, ok). Empty = unknown (None). Anything unreadable is an error, never a guess."""
    if value == "":
        return None, True
    try:
        amount = Decimal(value.replace(",", ""))
    except InvalidOperation:
        report.errors.append(Issue(line, f"{label} '{value}' is not a single number"))
        return None, False
    if amount < 0 or amount.as_tuple().exponent < -2:  # type: ignore[operator]
        report.errors.append(
            Issue(line, f"{label} '{value}' must be a non-negative amount with at most 2 decimals")
        )
        return None, False
    return amount, True


# --------------------------------------------------------------------------- catalogue
def import_catalogue(session: Session, org: uuid.UUID, content: str) -> ImportReport:
    """Columns: service, audience, category, variant, variant_type, regular_price, member_price, starting_price,
    duration_minutes, best_seller, source_reference. ``member_price`` may be ``NA`` (not available to members)."""
    report = ImportReport("catalogue")
    rows = _rows(content, {"service"}, report)
    groups: dict[tuple[str, str, str], list[tuple[int, dict[str, str]]]] = {}
    for line, row in rows:
        audience = AUDIENCE_ALIASES.get(row.get("audience", "all").lower() or "all")
        if audience is None:
            report.errors.append(
                Issue(line, f"audience '{row.get('audience')}' must be women, men or all")
            )
            continue
        if not row.get("service"):
            report.errors.append(Issue(line, "service name is empty"))
            continue
        groups.setdefault(
            (row.get("category", "").lower(), audience, row["service"].lower()), []
        ).append((line, row))

    categories = {
        c.name.lower(): c
        for c in session.scalars(
            select(ServiceCategory).where(ServiceCategory.organization_id == org)
        )
    }
    for (_category_key, audience, _), members in groups.items():
        first_line, first = members[0]
        existing = session.scalars(
            select(Service.id).where(
                Service.organization_id == org,
                Service.audience == audience,
                func.lower(Service.name) == first["service"].lower(),
                Service.status != "archived",
            )
        ).first()
        if existing is not None:
            report.skipped_existing += 1
            report.warnings.append(
                Issue(first_line, f"'{first['service']}' ({audience}) already exists; skipped")
            )
            continue

        variants: list[VariantInput] = []
        ok = True
        for line, row in members:
            regular, ok1 = _price(row.get("regular_price", ""), line, "regular_price", report)
            member_raw = row.get("member_price", "")
            member_available = member_raw.upper() != "NA"
            member, ok2 = _price(
                "" if not member_available else member_raw, line, "member_price", report
            )
            duration_text = row.get("duration_minutes", "")
            duration = None
            if duration_text:
                if not duration_text.isdigit():
                    report.errors.append(
                        Issue(line, f"duration_minutes '{duration_text}' is not a whole number")
                    )
                    ok = False
                else:
                    duration = int(duration_text)
            ok = ok and ok1 and ok2
            if regular is None and ok1:
                report.warnings.append(
                    Issue(line, "no regular price: stays draft until a price is entered")
                )
            try:
                variants.append(
                    VariantInput(
                        label=row.get("variant") or None,
                        variant_type=(
                            row.get("variant_type")
                            or ("other" if row.get("variant") else "standard")
                        ),
                        regular_price=regular,
                        member_price=member,
                        member_available=member_available,
                        is_starting_price=row.get("starting_price", "").lower() in TRUE_WORDS,
                        duration_minutes=duration,
                    )
                )
            except ValidationError as exc:
                ok = False
                report.errors.append(Issue(line, f"variant invalid: {exc.errors()[0]['msg']}"))
        if not ok:
            continue

        category_id = None
        category_name = first.get("category", "")
        if category_name:
            category = categories.get(category_name.lower())
            if category is None:
                category = catalogue_service.create_category(
                    session, None, org, CategoryCreate(name=category_name)
                )
                categories[category_name.lower()] = category
                report.count("categories")
            category_id = category.id
        try:
            data = ServiceCreate(
                name=first["service"],
                category_id=category_id,
                audience=audience,
                is_best_seller=first.get("best_seller", "").lower() in TRUE_WORDS,
                status="draft",
                source_reference=first.get("source_reference") or None,
                variants=variants,
            )
            catalogue_service.create_service(session, None, org, data, source="import")
            report.count("services")
            report.count("variants", len(variants))
            if all(v.duration_minutes is None for v in variants):
                report.warnings.append(
                    Issue(first_line, f"'{first['service']}': no duration provided")
                )
        except (ValidationError, AppError) as exc:
            message = exc.errors()[0]["msg"] if isinstance(exc, ValidationError) else exc.message
            report.errors.append(Issue(first_line, f"'{first['service']}': {message}"))
    return report


# --------------------------------------------------------------------------- products
def import_products(session: Session, org: uuid.UUID, content: str) -> ImportReport:
    """Columns: name, base_unit (g|ml|piece|kit), brand, product_line, kind, pack_size, sku, barcode, shade_code,
    source_reference."""
    report = ImportReport("products")
    for line, row in _rows(content, {"name", "base_unit"}, report):
        pack, ok = _price(row.get("pack_size", ""), line, "pack_size", report)
        if not ok:
            continue
        try:
            data = ProductCreate(
                name=row["name"],
                brand=row.get("brand") or None,
                product_line=row.get("product_line") or None,
                kind=(row.get("kind") or "consumable"),
                base_unit=row["base_unit"],
                pack_size=pack,
                sku=row.get("sku") or None,
                barcode=row.get("barcode") or None,
                shade_code=row.get("shade_code") or None,
                status="draft",
                source_reference=row.get("source_reference") or None,
            )
        except ValidationError as exc:
            report.errors.append(Issue(line, exc.errors()[0]["msg"]))
            continue
        try:
            product_service.create_product(session, None, org, data, source="import")
            report.count("products")
        except AppError:
            report.skipped_existing += 1
            report.warnings.append(Issue(line, f"'{row['name']}' already exists; skipped"))
    return report


# --------------------------------------------------------------------------- mappings
def _find_service(
    session: Session, org: uuid.UUID, name: str, audience: str | None
) -> Service | str:
    query = select(Service).where(
        Service.organization_id == org,
        func.lower(Service.name) == name.lower(),
        Service.status != "archived",
    )
    if audience:
        query = query.where(Service.audience == audience)
    found = list(session.scalars(query))
    if not found:
        return f"service '{name}' not found"
    if len(found) > 1:
        return f"service '{name}' is ambiguous (women/men versions exist); add the audience column"
    return found[0]


def import_mappings(session: Session, org: uuid.UUID, content: str) -> ImportReport:
    """Columns: service, target_name, quantity_text, audience, variant, branch_code, target_type (product|group),
    target_brand, source_reference, notes, effective_from (YYYY-MM-DD)."""
    report = ImportReport("mappings")
    for line, row in _rows(content, {"service", "target_name"}, report):
        audience = AUDIENCE_ALIASES.get(row["audience"].lower()) if row.get("audience") else None
        if row.get("audience") and audience is None:
            report.errors.append(
                Issue(line, f"audience '{row['audience']}' must be women, men or all")
            )
            continue
        service = _find_service(session, org, row["service"], audience)
        if isinstance(service, str):
            report.errors.append(Issue(line, service))
            continue

        variant_id = None
        if row.get("variant"):
            variant = next(
                (v for v in service.variants if (v.label or "").lower() == row["variant"].lower()),
                None,
            )
            if variant is None:
                report.errors.append(
                    Issue(line, f"variant '{row['variant']}' not found on '{service.name}'")
                )
                continue
            variant_id = variant.id
        branch_id = None
        if row.get("branch_code"):
            branch_id = session.scalars(
                select(Branch.id).where(
                    Branch.organization_id == org, Branch.branch_code == row["branch_code"]
                )
            ).first()
            if branch_id is None:
                report.errors.append(Issue(line, f"branch code '{row['branch_code']}' not found"))
                continue

        target_type = (row.get("target_type") or "product").lower()
        product_id = group_id = None
        unit: str | None
        if target_type == "group":
            groups = list(
                session.scalars(
                    select(ProductGroup).where(
                        ProductGroup.organization_id == org,
                        func.lower(ProductGroup.name) == row["target_name"].lower(),
                        ProductGroup.status != "archived",
                    )
                )
            )
            if len(groups) != 1:
                report.errors.append(
                    Issue(
                        line,
                        f"product group '{row['target_name']}' {'not found' if not groups else 'is ambiguous'}",
                    )
                )
                continue
            group_id, unit = groups[0].id, groups[0].base_unit
        elif target_type == "product":
            query = select(Product).where(
                Product.organization_id == org,
                func.lower(Product.name) == row["target_name"].lower(),
                Product.status != "archived",
            )
            if row.get("target_brand"):
                query = query.where(func.lower(Product.brand) == row["target_brand"].lower())
            products = list(session.scalars(query))
            if len(products) != 1:
                report.errors.append(
                    Issue(
                        line,
                        f"product '{row['target_name']}' {'not found' if not products else 'is ambiguous; add target_brand'}",
                    )
                )
                continue
            product_id, unit = products[0].id, products[0].base_unit
        else:
            report.errors.append(Issue(line, "target_type must be product or group"))
            continue

        parsed = parse_quantity_text(row.get("quantity_text"))
        if parsed.mode is None:
            report.errors.append(Issue(line, f"quantity '{parsed.source_text}': {parsed.reason}"))
            continue
        if parsed.unit is not None and parsed.unit != unit:
            report.errors.append(
                Issue(
                    line,
                    f"quantity unit '{parsed.unit}' does not match the unit of '{row['target_name']}' ({unit})",
                )
            )
            continue
        effective_from = None
        if row.get("effective_from"):
            try:
                effective_from = date.fromisoformat(row["effective_from"])
            except ValueError:
                report.errors.append(
                    Issue(line, f"effective_from '{row['effective_from']}' must be YYYY-MM-DD")
                )
                continue
        notes = row.get("notes") or None
        if parsed.needs_review and parsed.reason:
            notes = f"{notes + ' | ' if notes else ''}review: {parsed.reason}"
            report.warnings.append(Issue(line, f"needs a careful look: {parsed.reason}"))
        try:
            data = MappingCreate(
                service_id=service.id,
                variant_id=variant_id,
                branch_id=branch_id,
                product_id=product_id,
                product_group_id=group_id,
                quantity_mode=parsed.mode,
                quantity=parsed.quantity,
                quantity_min=parsed.quantity_min,
                quantity_max=parsed.quantity_max,
                unit=unit,
                effective_from=effective_from,
                source_text=parsed.source_text or None,
                source_reference=row.get("source_reference") or None,
                notes=notes,
            )
            mapping_service.create_mapping(session, None, org, data, source="import")
            report.count("mapping lines")
        except ValidationError as exc:
            report.errors.append(Issue(line, exc.errors()[0]["msg"]))
        except AppError as exc:
            if exc.status_code == 409:
                report.skipped_existing += 1
                report.warnings.append(Issue(line, "line already exists; skipped"))
            else:
                report.errors.append(Issue(line, exc.message))
    return report
