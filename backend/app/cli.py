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
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db.session import get_database
from app.models import Branch, Membership, Organization, Role, UserProfile
from app.schemas.access import LegacyMapping
from app.services import (
    import_service,
    legacy_access_service,
    manager_report_rollout,
    notification_service,
)
from app.services.audit_service import record_audit_event
from app.services.branch_service import DEFAULT_BRANCH_TIMEZONE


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


def _create_branch(
    session: Session, org_slug: str, name: str, code: str, timezone: str = DEFAULT_BRANCH_TIMEZONE
) -> None:
    organization = session.scalars(select(Organization).where(Organization.slug == org_slug)).one()
    branch = Branch(organization_id=organization.id, name=name, branch_code=code, timezone=timezone)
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
    if not role.is_assignable:
        raise SystemExit(
            f"The role '{role_key}' is retired and cannot be assigned. Use 'branch_manager' (Manager) or 'staff'; "
            "legacy memberships are migrated with 'legacy-report' and 'legacy-apply'."
        )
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


def _override_report() -> int:
    """Read-only: list the retired branch price/availability overrides (they are no longer read or written)."""
    database = get_database()
    with database.admin_connection() as connection, Session(connection) as session:
        rows = session.execute(
            text(
                "SELECT o.slug, b.branch_code, s.name, v.label, x.regular_price, x.member_price, x.is_available, x.status "
                "FROM salonos.branch_variant_overrides x "
                "JOIN salonos.organizations o ON o.id = x.organization_id "
                "JOIN salonos.branches b ON b.id = x.branch_id "
                "JOIN salonos.service_variants v ON v.id = x.variant_id "
                "JOIN salonos.services s ON s.id = v.service_id "
                "ORDER BY 1, 2, 3, 4"
            )
        ).all()
    print(
        f"READ ONLY: {len(rows)} retired branch override row(s). Nothing is read or written by the application any more."
    )
    for slug, branch, service, variant, regular, member, available, status in rows:
        print(
            f"- {slug} / {branch} | {service} ({variant or 'default'}) | regular={regular} member={member} "
            f"available={available} status={status}"
        )
    return 0


def _legacy_report(org_slug: str) -> int:
    """Dry run: list legacy Receptionist/Accountant memberships with suggestions. Changes nothing."""
    database = get_database()
    with database.admin_connection() as connection, Session(connection) as session:
        organization = session.scalars(
            select(Organization).where(Organization.slug == org_slug)
        ).one()
        result = legacy_access_service.report(session, organization.id)
    print(f"DRY RUN: {len(result.rows)} legacy membership(s) in {org_slug}; nothing was changed.")
    for row in result.rows:
        scope = f"branch {row.branch_name}" if row.branch_id else "ORGANIZATION-WIDE"
        print(
            f"- {row.membership_id} {row.full_name or row.email} | {row.role_key} | {scope} | {row.status}"
        )
        print(f"    suggestion: {row.suggestion_note}")
        if row.convertible:
            print(f"    would become: {' + '.join(row.target_roles)}")
            print(
                f"    permissions GAINED ({len(row.permissions_added)}): {', '.join(row.permissions_added) or '-'}"
            )
            print(
                f"    permissions LOST ({len(row.permissions_lost)}): {', '.join(row.permissions_lost) or '-'}"
            )
    return 0


def _legacy_apply(org_slug: str, plan_path: Path) -> int:
    """Apply an owner-confirmed plan file. Each mapping needs `confirm: true`; `confirmed_by_owner` must be an active owner."""
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    mappings = [LegacyMapping(**m) for m in plan.get("mappings", [])]
    database = get_database()
    with database.admin_connection() as connection, Session(connection) as session, session.begin():
        organization = session.scalars(
            select(Organization).where(Organization.slug == org_slug)
        ).one()
        owner_email = str(plan.get("confirmed_by_owner", "")).strip().lower()
        owner = session.scalars(
            select(UserProfile)
            .join(Membership, Membership.user_id == UserProfile.id)
            .join(Role, Role.id == Membership.role_id)
            .where(
                Membership.organization_id == organization.id,
                Membership.status == "active",
                Role.key == "owner",
                UserProfile.email == owner_email,
            )
        ).first()
        if owner is None:
            raise SystemExit(
                "The plan must name an active owner of this organization in 'confirmed_by_owner'."
            )
        result = legacy_access_service.apply(session, organization.id, mappings, operator_ok=True)
        record_audit_event(
            session,
            actor_user_id=None,
            action="legacy.migration_applied",
            resource_type="organization",
            resource_id=organization.id,
            organization_id=organization.id,
            metadata={
                "confirmed_by_owner": str(owner.id),
                "applied": len(result.applied),
                "skipped": len(result.skipped),
                "via": "cli",
            },
        )
    print(
        f"Applied {len(result.applied)} mapping(s); created {result.created_memberships}, revoked {result.revoked_memberships}."
    )
    for note in result.skipped:
        print(f"  skipped: {note}")
    return 0


def _manager_reports(action: str, org_slug: str | None) -> int:
    """Staged rollout of the financial reports add-on for Managers (see manager_report_rollout)."""
    database = get_database()
    with database.admin_connection() as connection, Session(connection) as session, session.begin():
        if action == "report":
            org_id = None
            if org_slug:
                org_id = session.scalars(
                    select(Organization.id).where(Organization.slug == org_slug)
                ).one()
            state = manager_report_rollout.dry_run(session, org_id)
            print(
                "DRY RUN: nothing was changed. Manager bundle still has the reporting permissions: "
                f"{state.bundle_still_has_reports}; ready to remove them: {state.ready} "
                f"({state.missing} Manager branch membership(s) lack the add-on)."
            )
            for row in state.rows:
                flag = "has add-on" if row.has_addon else "LACKS add-on"
                print(f"- {row.full_name or row.email} | {row.branch_name} | {flag}")
            return 0
        if action == "apply":
            removed = manager_report_rollout.apply_removal(session)
            print(f"Removed {removed} reporting permission(s) from the Manager bundle.")
            return 0
        restored = manager_report_rollout.restore(session)
        print(f"Restored {restored} reporting permission(s) to the Manager bundle.")
        return 0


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


def _expire_pending() -> int:
    """Release the slot of every PENDING request whose hold has ended (12 h, or 1 h before the start). Safe to repeat."""
    database = get_database()
    with database.admin_connection() as connection:
        expired = connection.execute(
            text("SELECT salonos_private.expire_pending_bookings(:now)"), {"now": datetime.now(UTC)}
        ).scalar_one()
        connection.commit()
    print(f"Expired {expired} pending booking request(s); their slots are free again.")
    return 0


def _process_outbox() -> int:
    """Hand waiting messages to the delivery provider. Only the fake provider exists: nothing leaves the system."""
    from app.core.config import get_settings
    from app.services.notification_provider import get_provider, process_outbox

    handled = process_outbox(get_database(), get_provider(get_settings()))
    print(
        f"Handled {handled} message(s) with the fake provider. Nothing was sent outside the system."
    )
    return 0


def _warmup(tier: str) -> int:
    """Demo warm-up: load the local model now so the first scenario run is not a cold start. Explicit, never automatic."""
    from app.services.llm.gateway import get_gateway

    result = get_gateway().warmup("quality" if tier == "quality" else "default")
    print(
        f"Model ready: {result['provider']} / {result['model']} ({result['tier']}); "
        f"load {result['load_ms']} ms, first reply {result['total_ms']} ms."
    )
    return 0


def _worker(loop: bool, interval: int) -> int:
    """Run the background worker once, or repeatedly until stopped (Ctrl+C). Only the fake provider exists."""
    import signal
    import threading

    from app.core.config import get_settings
    from app.services.notification_provider import get_provider
    from app.services.vision.detector import build_detector
    from app.services.worker_ops import run_guarded_cycle

    settings = get_settings()
    provider = get_provider(settings)
    detector = build_detector(settings)  # None when vision is not configured
    stop = threading.Event()
    # A deploy or `docker stop` sends SIGTERM: finish the cycle that is running, release the lock, then exit cleanly.
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    try:
        while not stop.is_set():
            report = run_guarded_cycle(get_database(), settings, provider, detector=detector)
            if report is None:
                print("worker: another worker holds the lock; cycle skipped")
                if not loop:
                    return 0
                stop.wait(interval)
                continue
            print(
                f"worker: expired {report.expired_bookings}, escalated {report.escalated}, churn rows {report.churn_rows}, "
                f"review links queued {report.review_links_queued}, messages handled {report.messages_handled}, "
                f"events {report.events_detected}, cases {report.cases_created}, cases run {report.cases_run}, "
                f"photos {report.photos_processed}, photos purged {report.photos_purged}"
                + (f", errors: {'; '.join(report.errors)}" if report.errors else "")
            )
            if not loop:
                return 1 if report.errors else 0
            stop.wait(interval)
        return 0
    finally:
        if detector is not None:
            detector.close()


def _alerts() -> int:
    """Exit 0 when healthy, 1 on warnings, 2 on a critical finding: any scheduler or monitor can alert on the exit code."""
    from app.services.worker_ops import check_alerts

    found = check_alerts(get_database())
    for alert in found:
        print(f"{alert.severity.upper()} {alert.code}: {alert.message}")
    if not found:
        print("OK: worker recent, no failed steps, nothing stuck.")
    return 2 if any(a.severity == "critical" for a in found) else (1 if found else 0)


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
    branch.add_argument(
        "--timezone",
        default=DEFAULT_BRANCH_TIMEZONE,
        help=f"IANA time zone (default {DEFAULT_BRANCH_TIMEZONE}; editable later)",
    )

    grant = commands.add_parser("grant-role")
    grant.add_argument("--org", required=True, help="organization slug")
    grant.add_argument(
        "--email", required=True, help="e-mail of a user who has signed in at least once"
    )
    grant.add_argument("--role", required=True)
    grant.add_argument(
        "--branch-code", help="limit the grant to one branch (omit for organization-wide)"
    )

    commands.add_parser(
        "override-report", help="list retired branch price/availability overrides (read only)"
    )
    legacy_report = commands.add_parser(
        "legacy-report", help="dry run of the legacy role migration"
    )
    legacy_report.add_argument("--org", required=True, help="organization slug")
    legacy_apply = commands.add_parser(
        "legacy-apply", help="apply an owner-confirmed legacy migration plan"
    )
    legacy_apply.add_argument("--org", required=True, help="organization slug")
    legacy_apply.add_argument(
        "--plan", required=True, type=Path, help="JSON plan: confirmed_by_owner + mappings"
    )

    worker = commands.add_parser(
        "worker",
        help="background jobs: expire requests, escalate complaints, refresh churn, queue review links, send messages",
    )
    worker.add_argument("--loop", action="store_true", help="keep running until stopped")
    worker.add_argument(
        "--interval", type=int, default=60, help="seconds between cycles with --loop"
    )
    commands.add_parser(
        "alerts",
        help="health check for a monitor: worker recent, no failed steps, nothing stuck (exit 0/1/2)",
    )
    warm = commands.add_parser(
        "warmup", help="demo warm-up: load the local language model before the first scenario run"
    )
    warm.add_argument("--tier", choices=("default", "quality"), default="default")
    mr_report = commands.add_parser(
        "manager-reports-report", help="dry run: which Managers hold the financial reports add-on"
    )
    mr_report.add_argument("--org", help="organization slug (default: every organization)")
    mr_apply = commands.add_parser(
        "manager-reports-apply",
        help="remove the four reporting permissions from the Manager bundle (refuses unless every Manager has the add-on)",
    )
    mr_apply.add_argument(
        "--confirm", action="store_true", help="required: this changes the Manager role"
    )
    mr_restore = commands.add_parser(
        "manager-reports-restore",
        help="put the four reporting permissions back into the Manager bundle",
    )
    mr_restore.add_argument("--confirm", action="store_true", help="required")

    for name in ("import-catalogue", "import-products", "import-mappings"):
        imp = commands.add_parser(name)
        imp.add_argument("--org", required=True, help="organization slug")
        imp.add_argument("--file", required=True, type=Path)
        imp.add_argument("--commit", action="store_true", help="save as drafts (default: dry run)")

    commands.add_parser(
        "expire-pending", help="expire booking requests that were not answered in time"
    )
    commands.add_parser(
        "process-outbox", help="hand waiting messages to the (fake) delivery provider"
    )

    remind = commands.add_parser("notify-upcoming")
    remind.add_argument("--org", required=True, help="organization slug")
    remind.add_argument(
        "--within-hours",
        required=True,
        type=int,
        help="remind for appointments starting within N hours",
    )

    args = parser.parse_args(argv)
    if args.command == "override-report":
        return _override_report()
    if args.command == "legacy-report":
        return _legacy_report(args.org)
    if args.command == "legacy-apply":
        return _legacy_apply(args.org, args.plan)
    if args.command == "manager-reports-report":
        return _manager_reports("report", args.org)
    if args.command in ("manager-reports-apply", "manager-reports-restore"):
        if not args.confirm:
            raise SystemExit(
                "Add --confirm: this changes the Manager role bundle for every organization."
            )
        return _manager_reports(args.command.removeprefix("manager-reports-"), None)
    if args.command == "expire-pending":
        return _expire_pending()
    if args.command == "worker":
        return _worker(args.loop, args.interval)
    if args.command == "alerts":
        return _alerts()
    if args.command == "warmup":
        return _warmup(args.tier)
    if args.command == "process-outbox":
        return _process_outbox()
    if args.command == "notify-upcoming":
        return _notify_upcoming(args.org, args.within_hours)
    if args.command.startswith("import-"):
        return _run_import(args.command.removeprefix("import-"), args.org, args.file, args.commit)
    database = get_database()
    with database.admin_connection() as connection, Session(connection) as session, session.begin():
        if args.command == "create-organization":
            _create_organization(session, args.name, args.slug)
        elif args.command == "create-branch":
            _create_branch(session, args.org, args.name, args.code, args.timezone)
        else:
            _grant_role(session, args.org, args.email, args.role, args.branch_code)
    return 0


if __name__ == "__main__":
    sys.exit(main())
