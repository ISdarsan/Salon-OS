"""Backup and restore drill against a THROWAWAY embedded PostgreSQL. It never connects to any configured database.

Steps: start an embedded server in a temporary directory, migrate a fresh database to head, add a few synthetic rows,
`pg_dump` the application schemas, `pg_restore` into a second empty database, then run the verification checks from
docs/engineering/BACKUP_AND_RESTORE.md. Exit code 0 only if every check passes.

    .venv\\Scripts\\python.exe scripts\\backup_restore_drill.py
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any, cast

import pixeltable_pgserver as pgserver
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

BACKEND = Path(__file__).resolve().parents[1]
BIN = Path(pgserver.__file__).resolve().parent / "pginstall" / "bin"
SCHEMAS = ("salonos", "salonos_private")
results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(("PASS " if ok else "FAIL ") + name + (f" ({detail})" if detail else ""))


def run(binary: str, *args: str) -> None:
    subprocess.run([str(BIN / f"{binary}.exe"), *args], check=True, capture_output=True, text=True)  # noqa: S603


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="salonos-drill-"))
    server = cast(Any, pgserver).get_server(work / "data", cleanup_mode="delete")
    try:
        base = make_url(server.get_uri().replace("postgresql://", "postgresql+psycopg://", 1))
        admin = create_engine(base, isolation_level="AUTOCOMMIT")
        src_name, dst_name = (
            f"drill_src_{uuid.uuid4().hex[:6]}",
            f"drill_dst_{uuid.uuid4().hex[:6]}",
        )
        with admin.connect() as c:
            c.execute(text(f'CREATE DATABASE "{src_name}"'))
            c.execute(text(f'CREATE DATABASE "{dst_name}"'))
        src_url = base.set(database=src_name).render_as_string(hide_password=False)
        dst_url = base.set(database=dst_name).render_as_string(hide_password=False)

        config = Config(str(BACKEND / "alembic.ini"))
        config.set_main_option("script_location", str(BACKEND / "alembic"))
        config.attributes["database_url"] = src_url
        config.attributes["skip_logging_config"] = True
        command.upgrade(config, "head")

        src = create_engine(src_url)
        with src.begin() as c:  # synthetic rows only
            org = c.execute(
                text(
                    "INSERT INTO salonos.organizations (name, slug) VALUES ('Drill Salon', :s) RETURNING id"
                ),
                {"s": f"drill-{uuid.uuid4().hex[:6]}"},
            ).scalar_one()
            c.execute(
                text(
                    "INSERT INTO salonos.branches (organization_id, name, branch_code) VALUES (:o, 'Drill Branch', 'DR-1')"
                ),
                {"o": org},
            )
            c.execute(
                text(
                    "INSERT INTO salonos.audit_logs (organization_id, action, resource_type, metadata) "
                    "VALUES (:o, 'drill.seed', 'organization', '{}'::jsonb)"
                ),
                {"o": org},
            )

        dump = work / "salonos.dump"
        src_conn = src_url.replace("postgresql+psycopg://", "postgresql://", 1)
        dst_conn = dst_url.replace("postgresql+psycopg://", "postgresql://", 1)
        run(
            "pg_dump",
            "--format=custom",
            "--no-owner",
            *[f"--schema={s}" for s in SCHEMAS],
            "-f",
            str(dump),
            src_conn,
        )
        check(
            "dump written",
            dump.exists() and dump.stat().st_size > 0,
            f"{dump.stat().st_size} bytes",
        )
        run("pg_restore", "--no-owner", f"--dbname={dst_conn}", str(dump))

        dst = create_engine(dst_url)

        def scalar(engine, sql: str) -> object:  # type: ignore[no-untyped-def]
            with engine.connect() as c:
                return c.execute(text(sql)).scalar_one()

        tables = [
            r[0]
            for r in create_engine(src_url)
            .connect()
            .execute(
                text(
                    "SELECT relname FROM pg_class WHERE relnamespace = 'salonos'::regnamespace AND relkind = 'r' ORDER BY 1"
                )
            )
        ]
        dst_tables = [
            r[0]
            for r in dst.connect().execute(
                text(
                    "SELECT relname FROM pg_class WHERE relnamespace = 'salonos'::regnamespace AND relkind = 'r' ORDER BY 1"
                )
            )
        ]
        check("same set of tables", tables == dst_tables, f"{len(tables)} tables")
        mismatched = [
            t
            for t in tables
            if scalar(src, f"SELECT count(*) FROM salonos.{t}")  # noqa: S608
            != scalar(dst, f"SELECT count(*) FROM salonos.{t}")  # noqa: S608
        ]  # noqa: S608
        check("row counts equal in every table", not mismatched, ", ".join(mismatched))
        check(
            "seeded rows restored",
            scalar(dst, "SELECT count(*) FROM salonos.branches WHERE branch_code = 'DR-1'") == 1,
        )
        no_rls = scalar(
            dst,
            "SELECT count(*) FROM pg_class WHERE relnamespace = 'salonos'::regnamespace AND relkind = 'r' "
            "AND NOT (relrowsecurity AND relforcerowsecurity)",
        )
        check("RLS enabled and forced on every restored table", no_rls == 0, f"{no_rls} without")
        policies_src = scalar(src, "SELECT count(*) FROM pg_policies WHERE schemaname = 'salonos'")
        policies_dst = scalar(dst, "SELECT count(*) FROM pg_policies WHERE schemaname = 'salonos'")
        check("policy count equal", policies_src == policies_dst, f"{policies_dst}")
        try:
            with dst.begin() as c:
                c.execute(text("UPDATE salonos.audit_logs SET action = 'tampered'"))
            check(
                "append-only trigger survived (audit_logs update refused)",
                False,
                "update succeeded",
            )
        except DBAPIError:
            check("append-only trigger survived (audit_logs update refused)", True)
        grants = scalar(
            dst,
            "SELECT count(*) FROM information_schema.role_table_grants WHERE grantee = 'salonos_app' AND table_schema = 'salonos'",
        )
        grants_src = scalar(
            src,
            "SELECT count(*) FROM information_schema.role_table_grants WHERE grantee = 'salonos_app' AND table_schema = 'salonos'",
        )
        check(
            "application-role grants restored",
            grants == grants_src and int(str(grants)) > 0,
            f"{grants}",
        )
        src.dispose()
        dst.dispose()
        admin.dispose()
    finally:
        server.cleanup()
    failed = [n for n, ok, _ in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
