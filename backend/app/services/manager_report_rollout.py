"""The staged rollout of "financial reporting is an Owner-granted add-on for Managers" (owner decision 10).

Step 1 (migration 0014): the add-on `addon_financial_reports` exists and an Owner can grant it per Manager and branch
(`access_service.grant_addon`, audited by the database). Nothing is removed: every Manager keeps the four reporting
permissions in the Manager bundle, so no existing Manager loses a report or an export.

Step 2 (this module, an explicit OPERATOR command, never run by the product): remove the four permissions from the
Manager bundle. It refuses to run unless EVERY active Manager branch membership, in every organization, already holds
the add-on at that branch, so no Manager is cut off. Nothing is granted automatically. A restore command puts the
four permissions back (they are never deleted from the permissions table or from the Owner bundle).

The dry run changes nothing.
"""

import uuid

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError
from app.core.permissions import Perm, RoleKey
from app.models import (
    Branch,
    Membership,
    Organization,
    Permission,
    Role,
    RolePermission,
    UserProfile,
)
from app.schemas.access import ManagerReportRollout, ManagerReportRow
from app.services.audit_service import record_audit_event

REPORT_PERMISSIONS: tuple[str, ...] = (
    Perm.REPORT_FINANCIAL,
    Perm.REPORT_EXPORT,
    Perm.CASH_RECONCILE,
    Perm.INVENTORY_REPORT,
)


def _role_id(session: Session, key: str) -> uuid.UUID:
    return session.scalars(select(Role.id).where(Role.key == key)).one()


def _bundle_has(session: Session) -> set[str]:
    manager = _role_id(session, RoleKey.BRANCH_MANAGER)
    return set(
        session.scalars(
            select(Permission.key)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .where(RolePermission.role_id == manager, Permission.key.in_(REPORT_PERMISSIONS))
        )
    )


def dry_run(session: Session, org: uuid.UUID | None = None) -> ManagerReportRollout:
    """Every active Manager branch membership, whether it holds the add-on, and what it would lose."""
    manager = _role_id(session, RoleKey.BRANCH_MANAGER)
    addon = _role_id(session, RoleKey.ADDON_FINANCIAL_REPORTS)
    stmt = (
        select(Membership, UserProfile, Branch.name)
        .join(UserProfile, UserProfile.id == Membership.user_id)
        .join(Branch, Branch.id == Membership.branch_id)
        .where(
            Membership.role_id == manager,
            Membership.status == "active",
            Membership.branch_id.is_not(None),
        )
    )
    if org is not None:
        stmt = stmt.where(Membership.organization_id == org)
    held_addons = {
        (m.organization_id, m.user_id, m.branch_id)
        for m in session.scalars(
            select(Membership).where(Membership.role_id == addon, Membership.status == "active")
        )
    }
    still = _bundle_has(session)
    rows: list[ManagerReportRow] = []
    for membership, profile, branch_name in session.execute(stmt).all():
        has = (membership.organization_id, membership.user_id, membership.branch_id) in held_addons
        assert membership.branch_id is not None  # noqa: S101
        rows.append(
            ManagerReportRow(
                user_id=membership.user_id,
                full_name=profile.full_name,
                email=profile.email,
                branch_id=membership.branch_id,
                branch_name=branch_name,
                has_addon=has,
                would_lose=[] if has or not still else sorted(still),
            )
        )
    rows.sort(key=lambda r: ((r.full_name or r.email or "").lower(), r.branch_name or ""))
    missing = sum(1 for r in rows if not r.has_addon)
    return ManagerReportRollout(
        bundle_still_has_reports=bool(still),
        permissions=sorted(REPORT_PERMISSIONS),
        rows=rows,
        ready=missing == 0,
        missing=missing,
    )


def apply_removal(session: Session) -> int:
    """Remove the four reporting permissions from the Manager bundle. Operator step; refuses unless every Manager is ready."""
    state = dry_run(session)
    if not state.ready:
        raise ConflictError(
            f"{state.missing} active Manager branch membership(s) do not hold the financial reports add-on yet; "
            "grant it first. Nothing was changed."
        )
    manager = _role_id(session, RoleKey.BRANCH_MANAGER)
    permission_ids = list(
        session.scalars(select(Permission.id).where(Permission.key.in_(REPORT_PERMISSIONS)))
    )
    removed = len(
        session.execute(
            delete(RolePermission)
            .where(
                RolePermission.role_id == manager, RolePermission.permission_id.in_(permission_ids)
            )
            .returning(RolePermission.permission_id)
        ).all()
    )
    for org_id in session.scalars(select(Organization.id)):
        record_audit_event(
            session,
            actor_user_id=None,
            action="access.manager_reports_removed",
            resource_type="role",
            resource_id=manager,
            organization_id=org_id,
            metadata={"permissions": sorted(REPORT_PERMISSIONS), "via": "cli"},
        )
    return removed


def restore(session: Session) -> int:
    """Put the four reporting permissions back into the Manager bundle (the rollback of `apply_removal`)."""
    manager = _role_id(session, RoleKey.BRANCH_MANAGER)
    have = _bundle_has(session)
    missing = [p for p in REPORT_PERMISSIONS if p not in have]
    if not missing:
        return 0
    for permission_id in session.scalars(select(Permission.id).where(Permission.key.in_(missing))):
        session.execute(insert(RolePermission).values(role_id=manager, permission_id=permission_id))
    for org_id in session.scalars(select(Organization.id)):
        record_audit_event(
            session,
            actor_user_id=None,
            action="access.manager_reports_restored",
            resource_type="role",
            resource_id=manager,
            organization_id=org_id,
            metadata={"permissions": sorted(missing), "via": "cli"},
        )
    return len(missing)
