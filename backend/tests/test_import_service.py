"""CSV importers: always drafts, row-level errors with line numbers, never a guess, safe dry runs."""

import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

from app import cli
from app.db.session import Database
from app.services import import_service as imp
from tests.helpers import World

CATALOGUE = """category,service,audience,variant,variant_type,regular_price,member_price,starting_price,duration_minutes,best_seller,source_reference
Hair Colour,Root Touch Up,ladies,,,1600,1450,,,yes,synthetic menu 1
Hair Colour,Global Colour,women,Short,hair_length,3000,2700,,,,synthetic menu 1
Hair Colour,Global Colour,women,Medium,hair_length,3500,3000,,,,synthetic menu 1
Hair Colour,Global Colour,women,Long,hair_length,4000,NA,,,,synthetic menu 1
Texture,Smoothening,men,,,4000,NA,yes,90,,
Texture,Bond Strengthener,women,,,1200 | 350,,,,,
Texture,Odd Audience,kids,,,100,,,,,
Texture,Unpriced Item,women,,,,,,,,
"""

PRODUCTS = """name,base_unit,brand,kind,pack_size,shade_code,source_reference
Colour Cream,g,BrandX,consumable,500,6-0,synthetic sheet
Developer,g,BrandX,consumable,1000,,synthetic sheet
Retail Shampoo,ml,BrandY,retail,250,,synthetic sheet
Bad Unit,litre,BrandX,consumable,,,
Heavy,g,BrandX,consumable,-5,,
"""

MAPPINGS = """service,audience,variant,branch_code,target_type,target_name,target_brand,quantity_text,notes
Global Colour,women,Short,,product,Colour Cream,BrandX,20 gms,
Global Colour,women,,,product,Developer,,15-20gms,
Global Colour,women,Long,A1,product,Colour Cream,BrandX,DEPENDS,branch practice
Global Colour,women,,,product,Colour Cream,BrandX,SHORT HAIR - 30gms MEDIUM HAIR - 35gms,
Global Colour,women,,,product,Mystery,,10 gms,
Global Colour,women,Tiny,,product,Developer,,10 gms,
Smoothening,men,,,product,Developer,,5 ml,
No Such Service,,,,product,Developer,,5 gms,
Smoothening,,,,product,Developer,,100 gms max,
Global Colour,women,,NOPE,product,Developer,,5 gms,
Global Colour,women,,,widget,Developer,,5 gms,
"""


@pytest.fixture
def session(database: Database, world: World) -> Iterator[Session]:
    """An owner-level session whose work is always rolled back, so every test starts clean."""
    with database.admin_connection() as connection, Session(connection) as db:
        db.begin()
        yield db
        db.rollback()


def count(session: Session, sql: str, **params: object) -> int:
    return int(session.execute(text(sql), params).scalar_one())


# --------------------------------------------------------------------------- catalogue
def test_catalogue_import_creates_drafts_only_and_reports_problem_rows_by_line(
    session: Session, world: World
) -> None:
    report = imp.import_catalogue(session, world.org_a, CATALOGUE)
    assert report.rows_read == 8
    assert report.created == {"categories": 2, "services": 4, "variants": 6}
    errors = {issue.line: issue.message for issue in report.errors}
    assert set(errors) == {7, 8}
    assert (
        "1200 | 350" in errors[7] and "single number" in errors[7]
    )  # the known menu typo is surfaced, not guessed
    assert "kids" in errors[8]

    services = session.execute(
        text(
            "SELECT name, audience, status, source, is_best_seller FROM salonos.services WHERE organization_id = :o AND source = 'import'"
        ),
        {"o": world.org_a},
    ).all()
    assert {s[0] for s in services} == {
        "Root Touch Up",
        "Global Colour",
        "Smoothening",
        "Unpriced Item",
    }
    assert {s[2] for s in services} == {
        "draft"
    }  # nothing becomes active without a person's approval
    assert {s[3] for s in services} == {"import"}
    by_name = {s[0]: s for s in services}
    assert (
        by_name["Root Touch Up"][1] == "women" and by_name["Root Touch Up"][4] is True
    )  # "ladies" -> women
    assert (
        count(
            session,
            "SELECT count(*) FROM salonos.service_variants WHERE organization_id = :o AND status <> 'draft'",
            o=world.org_a,
        )
        == 0
    )


def test_catalogue_import_keeps_na_member_prices_unknown_prices_and_starting_prices(
    session: Session, world: World
) -> None:
    imp.import_catalogue(session, world.org_a, CATALOGUE)
    rows = {
        (r[0], r[1]): r
        for r in session.execute(
            text(
                "SELECT s.name, v.label, v.regular_price, v.member_price, v.member_available, v.is_starting_price, v.duration_minutes "
                "FROM salonos.service_variants v JOIN salonos.services s ON s.id = v.service_id WHERE v.organization_id = :o"
            ),
            {"o": world.org_a},
        )
    }
    assert (
        rows[("Global Colour", "Long")][3] is None and rows[("Global Colour", "Long")][4] is False
    )  # NA for members
    assert (
        rows[("Global Colour", "Short")][3] == 2700 and rows[("Global Colour", "Short")][4] is True
    )
    assert rows[("Unpriced Item", None)][2] is None  # unknown price stays unknown (never 0)
    assert rows[("Smoothening", None)][5] is True and rows[("Smoothening", None)][6] == 90
    assert rows[("Root Touch Up", None)][6] is None  # no duration supplied: not invented


def test_catalogue_import_warns_about_missing_data_and_never_overwrites(
    session: Session, world: World
) -> None:
    first = imp.import_catalogue(session, world.org_a, CATALOGUE)
    assert any("no regular price" in w.message for w in first.warnings)
    assert any("no duration" in w.message for w in first.warnings)
    again = imp.import_catalogue(session, world.org_a, CATALOGUE)
    assert again.skipped_existing == 4 and again.created == {}
    assert (
        count(
            session,
            "SELECT count(*) FROM salonos.services WHERE organization_id = :o AND source = 'import'",
            o=world.org_a,
        )
        == 4
    )


@pytest.mark.parametrize(
    ("csv_text", "needle"),
    [
        ("name,price\nA,1\n", "missing column"),
        ("service,audience\n,men\n", "service name is empty"),
        ("service,regular_price\nA,abc\n", "single number"),
        ("service,regular_price\nA,10.555\n", "at most 2 decimals"),
        ("service,duration_minutes\nA,1.5h\n", "whole number"),
        ("service,regular_price,variant\nA,1,Short\nA,2,short\n", "unique"),
    ],
)
def test_catalogue_import_rejects_bad_input(
    session: Session, world: World, csv_text: str, needle: str
) -> None:
    report = imp.import_catalogue(session, world.org_a, csv_text)
    assert any(needle in issue.message for issue in report.errors), report.errors
    assert report.created.get("services", 0) == 0


def test_import_handles_bom_quotes_and_row_limits(
    session: Session, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    quoted = '﻿service,audience,regular_price\n"Cut, Wash & Style",women,"1,250"\n'
    report = imp.import_catalogue(session, world.org_a, quoted)
    assert report.created["services"] == 1 and not report.errors
    assert (
        count(
            session,
            "SELECT count(*) FROM salonos.service_variants WHERE regular_price = 1250 AND organization_id = :o",
            o=world.org_a,
        )
        == 1
    )
    monkeypatch.setattr(imp, "MAX_ROWS", 3)  # keep the test fast: the real limit is 5,000 rows
    huge = "service\n" + "\n".join(f"S{i}" for i in range(8))
    assert any(
        "split the file" in issue.message
        for issue in imp.import_catalogue(session, world.org_a, huge).errors
    )


# --------------------------------------------------------------------------- products
def test_product_import_creates_drafts_and_flags_invalid_rows(
    session: Session, world: World
) -> None:
    report = imp.import_products(session, world.org_a, PRODUCTS)
    assert report.created == {"products": 3}
    assert {issue.line for issue in report.errors} == {5, 6}
    rows = session.execute(
        text(
            "SELECT name, status, kind, base_unit FROM salonos.products WHERE organization_id = :o ORDER BY name"
        ),
        {"o": world.org_a},
    ).all()
    assert [(r[0], r[1]) for r in rows] == [
        ("Colour Cream", "draft"),
        ("Developer", "draft"),
        ("Retail Shampoo", "draft"),
    ]
    assert imp.import_products(session, world.org_a, PRODUCTS).skipped_existing == 3


# --------------------------------------------------------------------------- mappings
def test_mapping_import_resolves_references_keeps_source_text_and_creates_drafts(
    session: Session, world: World
) -> None:
    imp.import_catalogue(session, world.org_a, CATALOGUE)
    imp.import_products(session, world.org_a, PRODUCTS)
    report = imp.import_mappings(session, world.org_a, MAPPINGS)

    assert report.created == {"mapping lines": 4}
    errors = {issue.line: issue.message for issue in report.errors}
    assert set(errors) == {5, 6, 7, 8, 9, 11, 12}
    assert "several amounts" in errors[5]
    assert "not found" in errors[6] and "Mystery" in errors[6]
    assert "variant 'Tiny'" in errors[7]
    assert "does not match the unit" in errors[8]
    assert "service 'No Such Service' not found" in errors[9]
    assert "NOPE" in errors[11]
    assert "target_type" in errors[12]

    lines = session.execute(
        text(
            "SELECT quantity_mode, quantity, quantity_min, quantity_max, unit, status, source, source_text, notes, branch_id "
            "FROM salonos.service_product_mappings WHERE organization_id = :o ORDER BY created_at, id"
        ),
        {"o": world.org_a},
    ).all()
    assert (
        len(lines) == 4
        and {line[5] for line in lines} == {"draft"}
        and {line[6] for line in lines} == {"import"}
    )
    modes = {line[7]: line for line in lines}
    assert modes["20 gms"][0:5] == ("fixed", 20, None, None, "g")
    assert modes["15-20gms"][0:5] == (
        "range",
        None,
        15,
        20,
        "g",
    )  # a range stays a range: no default invented
    depends = modes["DEPENDS"]
    assert (
        depends[0] == "actual" and depends[1] is None and depends[9] == world.branch_a1
    )  # staff enter the real amount
    careful = modes["100 gms max"]
    assert careful[0] == "fixed" and "review" in (
        careful[8] or ""
    )  # kept, but flagged for a person
    assert any("needs a careful look" in w.message for w in report.warnings)


def test_mapping_import_needs_an_audience_when_a_service_name_is_ambiguous(
    session: Session, world: World
) -> None:
    both = "service,audience,regular_price\nSmoothening,women,5000\nSmoothening,men,4000\n"
    imp.import_catalogue(session, world.org_a, both)
    imp.import_products(session, world.org_a, "name,base_unit\nCream,g\n")
    report = imp.import_mappings(
        session, world.org_a, "service,target_name,quantity_text\nSmoothening,Cream,10 gms\n"
    )
    assert any(
        "ambiguous" in issue.message and "audience" in issue.message for issue in report.errors
    )
    ok = imp.import_mappings(
        session,
        world.org_a,
        "service,audience,target_name,quantity_text\nSmoothening,men,Cream,10 gms\n",
    )
    assert ok.created == {"mapping lines": 1} and not ok.errors


def test_mapping_import_into_a_group_and_duplicate_lines(session: Session, world: World) -> None:
    imp.import_catalogue(session, world.org_a, "service,audience,regular_price\nColour,women,100\n")
    imp.import_products(session, world.org_a, "name,base_unit\nCream,g\n")
    group = uuid.uuid4()
    session.execute(
        text(
            "INSERT INTO salonos.product_groups (id, organization_id, name, base_unit, status) VALUES (:i, :o, 'Any Brand', 'g', 'active')"
        ),
        {"i": group, "o": world.org_a},
    )
    csv_text = "service,target_type,target_name,quantity_text,effective_from\nColour,group,Any Brand,15-20 gms,2026-01-01\n"
    assert imp.import_mappings(session, world.org_a, csv_text).created == {"mapping lines": 1}
    repeat = imp.import_mappings(session, world.org_a, csv_text)
    assert repeat.skipped_existing == 1 and repeat.created == {}
    bad_date = imp.import_mappings(
        session,
        world.org_a,
        "service,target_type,target_name,quantity_text,effective_from\nColour,group,Any Brand,5 gms,01/02/2026\n",
    )
    assert any("YYYY-MM-DD" in issue.message for issue in bad_date.errors)


# --------------------------------------------------------------------------- the command-line tool
@pytest.fixture
def cli_env(
    monkeypatch: pytest.MonkeyPatch,
    database: Database,
    world: World,
    admin: Connection,
    tmp_path: Path,
) -> tuple[str, Path]:
    monkeypatch.setattr(cli, "get_database", lambda: database)
    slug = admin.execute(
        text("SELECT slug FROM salonos.organizations WHERE id = :o"), {"o": world.org_a}
    ).scalar_one()
    return str(slug), tmp_path


def run_cli(slug: str, kind: str, path: Path, *extra: str) -> int:
    return int(cli.main([f"import-{kind}", "--org", slug, "--file", str(path), *extra]))


def stored(admin: Connection, world: World) -> int:
    admin.rollback()
    return int(
        admin.execute(
            text(
                "SELECT count(*) FROM salonos.services WHERE organization_id = :o AND source = 'import'"
            ),
            {"o": world.org_a},
        ).scalar_one()
    )


def test_cli_dry_run_is_the_default_and_saves_nothing(
    cli_env: tuple[str, Path], admin: Connection, world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    slug, folder = cli_env
    good = folder / "good.csv"
    good.write_text("service,audience,regular_price\nCLI Cut,women,500\n", encoding="utf-8")
    assert run_cli(slug, "catalogue", good) == 0
    output = capsys.readouterr().out
    assert "would create 1 services (as drafts)" in output and "Dry run only" in output
    assert stored(admin, world) == 0


def test_cli_commit_saves_drafts_and_an_audit_event(
    cli_env: tuple[str, Path], admin: Connection, world: World
) -> None:
    slug, folder = cli_env
    good = folder / "good.csv"
    good.write_text("service,audience,regular_price\nCLI Cut,women,500\n", encoding="utf-8")
    assert run_cli(slug, "catalogue", good, "--commit") == 0
    assert stored(admin, world) == 1
    status = admin.execute(
        text("SELECT status FROM salonos.services WHERE organization_id = :o AND name = 'CLI Cut'"),
        {"o": world.org_a},
    ).scalar_one()
    assert status == "draft"
    audit = admin.execute(
        text(
            "SELECT metadata->'created' FROM salonos.audit_logs WHERE organization_id = :o AND action = 'import.catalogue'"
        ),
        {"o": world.org_a},
    ).scalar_one()
    assert audit["services"] == 1


def test_cli_saves_nothing_at_all_when_any_row_has_an_error(
    cli_env: tuple[str, Path], admin: Connection, world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    slug, folder = cli_env
    mixed = folder / "mixed.csv"
    mixed.write_text(
        "service,audience,regular_price\nValid One,women,500\nBroken,women,12 | 3\n",
        encoding="utf-8",
    )
    assert run_cli(slug, "catalogue", mixed, "--commit") == 2
    output = capsys.readouterr().out
    assert "ERROR    line 3" in output and "Nothing was saved" in output
    assert stored(admin, world) == 0  # the valid row was not saved either: fix the file and rerun
