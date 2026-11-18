"""Stock-sheet import: inspect, preview (validation report), approve as opening stock, reject. Synthetic workbooks only."""

import io
import json
import uuid
from datetime import date
from typing import Any

import openpyxl
import pytest
from openpyxl.comments import Comment
from sqlalchemy import Connection, text

from tests.api_helpers import Api, auth, make_product
from tests.helpers import Person, World
from tests.phase7_helpers import P7, entry, level, stock

MAP = {
    "header_row": 1,
    "name_column": "A",
    "quantity_column": "B",
    "assume_product_base_unit": True,
}


@pytest.fixture
def api(api7: Api) -> Api:
    return api7


@pytest.fixture
def dup_note(api: Api, world: World) -> dict[str, str]:
    return {
        "dup": make_product(api, world.owner_a, "Test Dup Product", "g")["id"],
        "note": make_product(api, world.owner_a, "Test Note Product", "g")["id"],
    }


def workbook(
    rows: list[tuple[Any, ...]], comments: dict[str, str] | None = None, sheet: str = "STOCK SEP"
) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = sheet
    ws.append(["PRODUCTS", "O.QTY", "C.QTY"])
    for row in rows:
        ws.append(list(row))
    for cell, note in (comments or {}).items():
        ws[cell].comment = Comment(note, "tester")
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


MESSY = [
    ("Test Colour Tube", 120),
    ("TEST COLOUR TUBE B", 55.5),
    ("Test Cream Bottle", 300),
    ("Test Facial Kit", 2),
    ("Test Retail Shampoo", -4),  # negative
    ("Test Retail Jar", "OPENED"),  # text in a quantity cell
    ("Unknown Item", 10),  # no product
    ("SEASOUL",),  # a heading, not a product
    (None, None),
    ("Test Dup Product", 5),
    ("TEST DUP PRODUCT", 6),  # repeated product
    ("Test Note Product", 7),  # has a cell note (row 14 below)
]
NOTE_AT = {"B13": "EMPTY=83"}


def post_file(
    api: Api,
    who: Person,
    path: str,
    content: bytes,
    filename: str = "stock.xlsx",
    mapping: dict[str, Any] | None = None,
) -> Any:
    params: dict[str, Any] = {"filename": filename}
    if mapping is not None:
        params["mapping"] = json.dumps(mapping)
    return api.client.post(
        api.url(path),
        headers={**auth(api.keys, who), "content-type": "application/octet-stream"},
        params=params,
        content=content,
    )


def preview(
    api: Api,
    world: World,
    content: bytes,
    mapping: dict[str, Any] | None = None,
    who: Person | None = None,
) -> Any:
    return post_file(
        api,
        who or world.manager_a1,
        f"/branches/{world.branch_a1}/inventory/imports/preview",
        content,
        mapping=mapping or MAP,
    )


def movement_count(admin: Connection, world: World) -> int:
    return int(
        admin.execute(
            text("SELECT count(*) FROM salonos.stock_movements WHERE organization_id = :o"),
            {"o": world.org_a},
        ).scalar_one()
    )


def approve(api: Api, who: Person, batch: str, **body: Any) -> Any:
    return api.post(
        who,
        f"/inventory/imports/{batch}/approve",
        {"as_of_date": "2026-10-01", "note": "cut-off count", **body},
    )


# --------------------------------------------------------------------------- inspect and preview
def test_inspect_lists_sheets_columns_and_a_sample_without_touching_anything(
    api: Api, world: World, p7: P7, admin: Connection
) -> None:
    before = movement_count(admin, world)
    response = post_file(
        api,
        world.manager_a1,
        f"/branches/{world.branch_a1}/inventory/imports/inspect",
        workbook(MESSY),
    )
    assert response.status_code == 200, response.text
    info = response.json()
    assert [s["name"] for s in info["sheets"]] == ["STOCK SEP"] and len(info["sha256"]) == 64
    assert info["sheets"][0]["sample"][0]["cells"][:2] == ["PRODUCTS", "O.QTY"] and info["sheets"][
        0
    ]["column_letters"][:2] == ["A", "B"]
    assert "unit" in info["units_note"].lower() and movement_count(admin, world) == before


def test_preview_classifies_every_row_and_never_changes_stock(
    api: Api, world: World, p7: P7, dup_note: dict[str, str], admin: Connection
) -> None:
    before_products = admin.execute(text("SELECT count(*) FROM salonos.products")).scalar_one()
    response = preview(api, world, workbook(MESSY, NOTE_AT))
    assert response.status_code == 200, response.text
    body = response.json()
    summary = body["batch"]["summary"]
    assert (
        body["batch"]["status"] == "previewed"
        and summary["clean"] == 4
        and summary["section_labels"] == 1
    )
    reasons = {r["name"]: r["reasons"] for r in body["excluded_rows"]}
    assert "negative_value" in reasons["Test Retail Shampoo"]
    assert "text_in_quantity" in reasons["Test Retail Jar"]
    assert "no_matching_product" in reasons["Unknown Item"]
    assert all(
        "duplicate_name_in_sheet" in reasons[n] for n in ("Test Dup Product", "TEST DUP PRODUCT")
    )
    assert "cell_note_needs_review" in reasons["Test Note Product"]
    assert {r["product_name"]: r["base_quantity"] for r in body["clean_rows"]} == {
        "Test Colour Tube": "120.000",
        "Test Colour Tube B": "55.500",
        "Test Cream Bottle": "300.000",
        "Test Facial Kit": "2.000",
    }
    assert all(r["unit"] == r["base_unit"] for r in body["clean_rows"])
    assert movement_count(admin, world) == 0  # a preview has no stock effect at all
    assert (
        admin.execute(text("SELECT count(*) FROM salonos.products")).scalar_one() == before_products
    )  # nothing created


def test_without_a_unit_column_or_an_explicit_confirmation_nothing_is_clean(
    api: Api, world: World, p7: P7
) -> None:
    body = preview(api, world, workbook(MESSY), {**MAP, "assume_product_base_unit": False}).json()
    assert body["batch"]["summary"]["clean"] == 0
    assert body["batch"]["summary"]["excluded_by_reason"]["unit_not_confirmed"] >= 4


def test_a_unit_column_is_validated_and_converted(api: Api, world: World, p7: P7) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["PRODUCTS", "QTY", "UNIT"])
    ws.append(["Test Colour Tube", 2, "kg"])
    ws.append(["Test Cream Bottle", 1.5, "L"])
    ws.append(["Test Facial Kit", 3, "gm"])  # a g unit on a kit product
    ws.append(["Test Retail Shampoo", 4, "furlong"])  # unknown unit
    out = io.BytesIO()
    wb.save(out)
    mapping = {"header_row": 1, "name_column": "A", "quantity_column": "B", "unit_column": "C"}
    body = preview(api, world, out.getvalue(), mapping).json()
    assert {r["product_name"]: r["base_quantity"] for r in body["clean_rows"]} == {
        "Test Colour Tube": "2000.000",
        "Test Cream Bottle": "1500.000",
    }
    reasons = {r["name"]: r["reasons"] for r in body["excluded_rows"]}
    assert (
        "unit_or_quantity_invalid" in reasons["Test Facial Kit"]
        and "unknown_or_missing_unit" in reasons["Test Retail Shampoo"]
    )


def test_csv_is_supported_and_a_products_with_history_is_excluded(
    api: Api, world: World, p7: P7
) -> None:
    stock(api, world.manager_a1, world.branch_a1, entry("opening", p7.colour, "1"))
    content = b"PRODUCTS,O.QTY\nTest Colour Tube,50\nTest Cream Bottle,70\n"
    body = post_file(
        api,
        world.manager_a1,
        f"/branches/{world.branch_a1}/inventory/imports/preview",
        content,
        "stock.csv",
        MAP,
    ).json()
    assert [r["product_name"] for r in body["clean_rows"]] == ["Test Cream Bottle"]
    assert "product_already_has_stock_history" in body["excluded_rows"][0]["reasons"]


def test_bad_oversized_and_empty_files_are_refused(api: Api, world: World, p7: P7) -> None:
    path = f"/branches/{world.branch_a1}/inventory/imports/preview"
    assert (
        post_file(api, world.manager_a1, path, b"this is not a workbook", mapping=MAP).status_code
        == 422
    )
    assert post_file(api, world.manager_a1, path, b"x", "stock.txt", MAP).status_code == 422
    assert post_file(api, world.manager_a1, path, b"", mapping=MAP).status_code == 422
    assert (
        post_file(
            api, world.manager_a1, path, b"x" * (5 * 1024 * 1024 + 1), mapping=MAP
        ).status_code
        == 413
    )
    bad_map = post_file(api, world.manager_a1, path, workbook(MESSY), mapping={"name_column": "A"})
    assert bad_map.status_code == 422
    wrong_col = post_file(
        api,
        world.manager_a1,
        path,
        workbook(MESSY),
        mapping={**MAP, "name_column": "NO SUCH HEADER"},
    )
    assert wrong_col.status_code == 422
    wrong_sheet = post_file(
        api, world.manager_a1, path, workbook(MESSY), mapping={**MAP, "sheet": "NOPE"}
    )
    assert wrong_sheet.status_code == 422


# --------------------------------------------------------------------------- approval is explicit, whole and once
def test_approval_writes_only_the_clean_rows_as_opening_stock_in_one_step(
    api: Api, world: World, p7: P7, dup_note: dict[str, str], admin: Connection
) -> None:
    batch = preview(api, world, workbook(MESSY, NOTE_AT)).json()["batch"]
    assert approve(api, world.manager_a1, batch["id"]).status_code in (
        403,
        404,
    )  # a manager may preview, not approve
    assert level(api, world.manager_a1, world.branch_a1, p7.colour) == "0.000"
    missing_note = api.post(
        world.owner_a, f"/inventory/imports/{batch['id']}/approve", {"as_of_date": "2026-10-01"}
    )
    assert missing_note.status_code == 422
    future = approve(api, world.owner_a, batch["id"], as_of_date="2999-01-01")
    assert future.status_code == 422
    done = approve(api, world.owner_a, batch["id"])
    assert done.status_code == 200, done.text
    assert (
        done.json()["status"] == "approved"
        and done.json()["as_of_date"] == "2026-10-01"
        and done.json()["result"]["movements_written"] == 4
    )
    assert level(api, world.manager_a1, world.branch_a1, p7.colour) == "120.000"
    assert level(api, world.manager_a1, world.branch_a1, p7.colour_b) == "55.500"
    assert (
        level(api, world.manager_a1, world.branch_a1, p7.shampoo) == "0.000"
    )  # the negative row was NOT imported
    assert level(api, world.manager_a1, world.branch_a1, dup_note["dup"]) == "0.000"
    moves = api.get(world.manager_a1, "/stock/movements", movement_type="opening").json()["items"]
    assert len(moves) == 4 and all(
        m["reference_type"] == "import" and m["occurred_at"].startswith("2026-10-01") for m in moves
    )
    assert all("cut-off count" in (m["reason"] or "") for m in moves)
    # approving again changes nothing; the same file cannot be applied a second time
    assert (
        approve(api, world.owner_a, batch["id"]).status_code == 200
        and movement_count(admin, world) == 4
    )
    again = preview(api, world, workbook(MESSY, NOTE_AT)).json()
    # (the products now have history, so nothing is clean on a second preview)
    assert again["batch"]["summary"]["clean"] == 0
    assert api.post(
        world.owner_a,
        f"/inventory/imports/{again['batch']['id']}/approve",
        {"as_of_date": "2026-10-01", "note": "x y z"},
    ).status_code in (409, 422)
    audit = admin.execute(
        text(
            "SELECT count(*) FROM salonos.audit_logs WHERE organization_id = :o AND action IN ('inventory.import_previewed', 'inventory.import_approved')"
        ),
        {"o": world.org_a},
    ).scalar_one()
    assert audit >= 3


def test_a_stale_preview_is_refused_and_writes_nothing(
    api: Api, world: World, p7: P7, admin: Connection
) -> None:
    batch = preview(api, world, workbook(MESSY)).json()["batch"]
    stock(
        api, world.manager_a1, world.branch_a1, entry("opening", p7.cream_ml, "9", "ml")
    )  # history appears after the preview
    before = movement_count(admin, world)
    refused = approve(api, world.owner_a, batch["id"])
    assert refused.status_code == 409
    assert movement_count(admin, world) == before  # all or nothing
    assert level(api, world.manager_a1, world.branch_a1, p7.colour) == "0.000"
    assert (
        api.get(world.owner_a, f"/inventory/imports/{batch['id']}").json()["batch"]["status"]
        == "previewed"
    )


def test_rejecting_discards_a_preview_and_blocks_its_approval(
    api: Api, world: World, p7: P7
) -> None:
    batch = preview(api, world, workbook(MESSY)).json()["batch"]
    assert api.post(world.manager_a1, f"/inventory/imports/{batch['id']}/reject").status_code in (
        403,
        404,
    )
    assert (
        api.post(world.owner_a, f"/inventory/imports/{batch['id']}/reject").json()["status"]
        == "rejected"
    )
    assert approve(api, world.owner_a, batch["id"]).status_code == 409


def test_an_approved_import_cannot_be_rejected(api: Api, world: World, p7: P7) -> None:
    batch = preview(api, world, workbook(MESSY)).json()["batch"]
    approve(api, world.owner_a, batch["id"])
    assert api.post(world.owner_a, f"/inventory/imports/{batch['id']}/reject").status_code == 409


def test_an_import_with_no_clean_rows_cannot_be_approved(api: Api, world: World, p7: P7) -> None:
    batch = preview(api, world, workbook([("Unknown Item", 1)])).json()["batch"]
    assert batch["summary"]["clean"] == 0
    assert approve(api, world.owner_a, batch["id"]).status_code == 422


# --------------------------------------------------------------------------- permissions and isolation
def test_import_rights_and_branch_isolation(api: Api, world: World, p4: Any, p7: P7) -> None:
    path = f"/branches/{world.branch_a1}/inventory/imports"
    content = workbook(MESSY)
    for person in (
        p4.reception,
        world.accountant_a_all,
        world.staff_a1,
        world.customer_a,
        world.no_access,
        p7.manager_a2,
        world.owner_b,
    ):
        assert post_file(api, person, f"{path}/inspect", content).status_code in (403, 404), person
        assert post_file(api, person, f"{path}/preview", content, mapping=MAP).status_code in (
            403,
            404,
        ), person
    batch = preview(api, world, content).json()["batch"]
    assert api.get(world.manager_a1, "/inventory/imports").json()["total"] == 1
    assert (
        api.get(p7.manager_a2, "/inventory/imports").json()["total"] == 0
    )  # another branch's previews are invisible
    assert api.get(p7.manager_a2, f"/inventory/imports/{batch['id']}").status_code == 404
    assert api.get(world.accountant_a_all, "/inventory/imports").status_code in (403, 404)
    assert api.get(world.owner_a, f"/inventory/imports/{uuid.uuid4()}").status_code == 404
    assert (
        api.get(world.owner_a, "/inventory/imports", branch_id=str(world.branch_a1)).json()["total"]
        == 1
    )


def test_the_source_workbook_in_assets_is_never_a_test_input() -> None:
    """The tests use synthetic workbooks built in memory; the real stock sheets stay out of the test suite."""
    from pathlib import Path

    here = Path(__file__).read_text(encoding="utf-8")
    assert "NATURALS.xlsx" not in here.replace('NATURALS.xlsx" not in', "")
    assert date.today().year >= 2026
