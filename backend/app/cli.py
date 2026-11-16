"""Administrative commands for bootstrapping a deployment.

These run with owner-level database access (NOT through Row Level Security), so they are for
operators only and are never exposed over HTTP. Typical first-time setup:

    python -m app.cli create-organization --name "My Salon Group" --slug my-salon-group
    python -m app.cli create-branch --org my-salon-group --name "Main" --code MAIN
    # the owner signs in once (creating their profile), then:
    python -m app.cli grant-role --org my-salon-group --email owner@example.com --role owner

Importing data prepared as CSV (always creates DRAFTS for the owner to review; dry run unless --commit):
    python -m app.cli import-products   --org my-salon-group --file products.csv
    python -m app.cli import-catalogue  --org my-salon-group --file catalogue.csv --commit
    python -m app.cli import-mappings   --org my-salon-group --file mappings.csv
Formats: docs/development/DATA_IMPORT.md

In-app reminders for upcoming confirmed appointments (no default lead time exists: you must choose one):
    python -m app.cli notify-upcoming --org my-salon-group --within-hours 24
"""

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_database
from app.models import Branch, Membership, Organization, Role, UserProfile
from app.services import import_service, notification_service
from app.services.audit_service import record_audit_event


def _create_organization(session: Session, name: str, slug: str) -> None:
    organization = Organization(name=name, slug=slug)
    session.add(organization)
    session.flush()
    record_audit_event(
        session,
        actor_user_id=None,
        action="organization.created",
        resource_type="organization",
        resource_id=organization.id,
        organization_id=organization.id,
        metadata={"slug": slug, "via": "cli"},
    )
    print(f"Created organization {slug} ({organization.id})")


def _create_branch(session: Session, org_slug: str, name: str, code: str) -> None:
    organization = session.scalars(select(Organization).where(Organization.slug == org_slug)).one()
    branch = Branch(organization_id=organization.id, name=name, branch_code=code)
    session.add(branch)
    session.flush()
    record_audit_event(
        session,
        actor_user_id=None,
        action="branch.created",
        resource_type="branch",
        resource_id=branch.id,
        organization_id=organization.id,
        branch_id=branch.id,
        metadata={"branch_code": code, "via": "cli"},
    )
    print(f"Created branch {code} ({branch.id}) in {org_slug}")


def _grant_role(
    session: Session, org_slug: str, email: str, role_key: str, branch_code: str | None
) -> None:
    organization = session.scalars(select(Organization).where(Organization.slug == org_slug)).one()
    profile = session.scalars(select(UserProfile).where(UserProfile.email == email)).one()
    role = session.scalars(select(Role).where(Role.key == role_key)).one()
    branch_id = None
    if branch_code:
        branch_id = session.scalars(
            select(Branch.id).where(
                Branch.organization_id == organization.id, Branch.branch_code == branch_code
            )
        ).one()
    membership = Membership(
        organization_id=organization.id, branch_id=branch_id, user_id=profile.id, role_id=role.id
    )
    session.add(membership)
    session.flush()
    record_audit_event(
        session,
        actor_user_id=None,
        action="membership.granted",
        resource_type="membership",
        resource_id=membership.id,
        organization_id=organization.id,
        branch_id=branch_id,
        metadata={"role": role_key, "user_id": str(profile.id), "via": "cli"},
    )
    print(
        f"Granted {role_key} to {email} in {org_slug}"
        + (f" (branch {branch_code})" if branch_code else "")
    )


def _run_import(kind: str, org_slug: str, path: Path, commit: bool) -> int:
    importers = {
        "catalogue": import_service.import_catalogue,
        "products": import_service.import_products,
        "mappings": import_service.import_mappings,
    }
    content = path.read_text(encoding="utf-8")
    database = get_database()
    with database.admin_connection() as connection, Session(connection) as session:
        transaction = session.begin()
        organization = session.scalars(
            select(Organization).where(Organization.slug == org_slug)
        ).one()
        report = importers[kind](session, organization.id, content)
        committed = commit and not report.errors
        if committed:
            record_audit_event(
                session,
                actor_user_id=None,
                action=f"import.{kind}",
                resource_type="import",
                organization_id=organization.id,
                metadata={
                    "rows": report.rows_read,
                    "created": report.created,
                    "skipped": report.skipped_existing,
                },
            )
            transaction.commit()
        else:
            transaction.rollback()
    print(f"{kind} import: {report.rows_read} row(s) read")
    for what, count in report.created.items():
        print(f"  {'created' if committed else 'would create'} {count} {what} (as drafts)")
    print(f"  already existing (skipped): {report.skipped_existing}")
    for issue in report.warnings:
        print(f"  warning  line {issue.line}: {issue.message}")
    for issue in report.errors:
        print(f"  ERROR    line {issue.line}: {issue.message}")
    if report.errors:
        print("Nothing was saved: fix the errors above in the CSV and run again.")
        return 2
    print("Saved." if committed else "Dry run only. Add --commit to save these as drafts.")
    return 0


def _notify_upcoming(org_slug: str, within_hours: int) -> int:
    database = get_database()
    with database.admin_connection() as connection, Session(connection) as session, session.begin():
        organization = session.scalars(
            select(Organization).where(Organization.slug == org_slug)
        ).one()
        created = notification_service.send_upcoming_reminders(
            session, organization.id, within_hours=within_hours, now=datetime.now(UTC)
        )
    print(f"Created {created} in-app reminder(s). Nothing was sent outside the system.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    org = commands.add_parser("create-organization")
    org.add_argument("--name", required=True)
    org.add_argument("--slug", required=True)

    branch = commands.add_parser("create-branch")
    branch.add_argument("--org", required=True, help="organization slug")
    branch.add_argument("--name", required=True)
    branch.add_argument("--code", required=True)

    grant = commands.add_parser("grant-role")
    grant.add_argument("--org", required=True, help="organization slug")
    grant.add_argument(
        "--email", required=True, help="e-mail of a user who has signed in at least once"
    )
    grant.add_argument("--role", required=True)
    grant.add_argument(
        "--branch-code", help="limit the grant to one branch (omit for organization-wide)"
    )

    for name in ("import-catalogue", "import-products", "import-mappings"):
        imp = commands.add_parser(name)
        imp.add_argument("--org", required=True, help="organization slug")
        imp.add_argument("--file", required=True, type=Path)
        imp.add_argument("--commit", action="store_true", help="save as drafts (default: dry run)")

    remind = commands.add_parser("notify-upcoming")
    remind.add_argument("--org", required=True, help="organization slug")
    remind.add_argument(
        "--within-hours",
        required=True,
        type=int,
        help="remind for appointments starting within N hours",
    )

    args = parser.parse_args(argv)
    if args.command == "notify-upcoming":
        return _notify_upcoming(args.org, args.within_hours)
    if args.command.startswith("import-"):
        return _run_import(args.command.removeprefix("import-"), args.org, args.file, args.commit)
    database = get_database()
    with database.admin_connection() as connection, Session(connection) as session, session.begin():
        if args.command == "create-organization":
            _create_organization(session, args.name, args.slug)
        elif args.command == "create-branch":
            _create_branch(session, args.org, args.name, args.code)
        else:
            _grant_role(session, args.org, args.email, args.role, args.branch_code)
    return 0


if __name__ == "__main__":
    sys.exit(main())
