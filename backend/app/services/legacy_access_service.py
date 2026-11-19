"""Legacy Receptionist / Accountant membership migration (D-02): a dry-run report and an owner-confirmed apply.

Nothing is remapped automatically. Every mapping needs the owner's explicit confirmation for that person; an
organization-wide membership is never mapped without the owner choosing the branches; branches are never invented. The
superseded membership is set to `revoked` (never deleted) and the database records every change in the immutable access
audit. The apply is one transaction and idempotent (running it again changes nothing). It is never run by the product on
its own, and it is NOT run against any hosted database by this repository.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ForbiddenError, UnprocessableError
from app.core.permissions import RoleKey
from app.models import Branch, Membership, Role, UserProfile
from app.schemas.access import LegacyMapping, LegacyReport, LegacyRow
from app.services.access_service import _check_branches, _flush, label_of

SUGGEST_BRANCH = "Becomes a Manager at the same branch after your confirmation."
CHOOSE_BRANCHES = (
    "Organization-wide: a Manager can never be organization-wide, so choose the branch(es) this person should "
    "manage. Nothing is chosen for you."
)
ACCOUNTANT_NOTE = (
    "There is no Accountant job in the approved model. Decide per person: map to Manager at branches you choose, "
    "or leave the account unchanged (it keeps working until you decide)."
)


def report(session: Session, org: uuid.UUID) -> LegacyReport:
    """Dry run: lists every legacy membership with a SUGGESTION. Changes nothing."""
    rows = session.execute(
        select(Membership, Role, UserProfile, Branch.name)
        .join(Role, Role.id == Membership.role_id)
        .join(UserProfile, UserProfile.id == Membership.user_id)
        .outerjoin(Branch, Branch.id == Membership.branch_id)
        .where(
            Membership.organization_id == org,
            Role.key.in_([RoleKey.RECEPTIONIST, RoleKey.ACCOUNTANT]),
        )
    ).all()
    out: list[LegacyRow] = []
    for membership, role, profile, branch_name in rows:
        scoped = membership.branch_id is not None
        if role.key == RoleKey.RECEPTIONIST and scoped:
            suggestion, note, choose = RoleKey.BRANCH_MANAGER, SUGGEST_BRANCH, False
        elif role.key == RoleKey.RECEPTIONIST:
            suggestion, note, choose = None, CHOOSE_BRANCHES, True
        else:
            suggestion, note, choose = None, ACCOUNTANT_NOTE, True
        out.append(
            LegacyRow(
                membership_id=membership.id,
                user_id=profile.id,
                full_name=profile.full_name,
                email=profile.email,
                role_key=role.key,
                role_label=label_of(role),
                organization_wide=not scoped,
                branch_id=membership.branch_id,
                branch_name=branch_name,
                status=membership.status,
                suggested_role_key=suggestion,
                suggestion_note=note,
                needs_branch_choice=choose,
            )
        )
    out.sort(key=lambda r: ((r.full_name or r.email or "").lower(), r.role_key))
    return LegacyReport(dry_run=True, rows=out)


def apply(
    session: Session,
    org: uuid.UUID,
    mappings: list[LegacyMapping],
    *,
    operator_ok: bool = False,
    ctx_owner: bool = False,
) -> LegacyReport:
    """Apply ONLY confirmed mappings. `ctx_owner` is the API owner check; `operator_ok` is the operator command line."""
    if not (ctx_owner or operator_ok):
        raise ForbiddenError("Only an owner can migrate legacy memberships.")
    manager = session.scalars(select(Role).where(Role.key == RoleKey.BRANCH_MANAGER)).one()
    base = report(session, org)
    by_id = {row.membership_id: row for row in base.rows}
    applied: list[uuid.UUID] = []
    skipped: list[str] = []
    created = revoked = 0
    for mapping in mappings:
        row = by_id.get(mapping.membership_id)
        if row is None:
            skipped.append(f"{mapping.membership_id}: not a legacy membership of this organization")
            continue
        if not mapping.confirm:
            skipped.append(f"{mapping.membership_id}: not confirmed by the owner")
            continue
        if row.status == "revoked":
            skipped.append(f"{mapping.membership_id}: already revoked (nothing to migrate)")
            continue
        branches = list(dict.fromkeys(mapping.branch_ids))
        if not branches:
            if row.needs_branch_choice or row.branch_id is None:
                skipped.append(f"{mapping.membership_id}: the owner has not chosen any branch")
                continue
            branches = [
                row.branch_id
            ]  # the person's own, already-held branch: not an invented assignment
        if len(branches) != len(mapping.branch_ids) and mapping.branch_ids:
            raise UnprocessableError("Duplicate branches in a mapping.")
        _check_branches(session, org, branches)
        for branch in branches:
            existing = session.scalars(
                select(Membership).where(
                    Membership.organization_id == org,
                    Membership.user_id == row.user_id,
                    Membership.role_id == manager.id,
                    Membership.branch_id == branch,
                )
            ).first()
            if existing is None:
                session.add(
                    Membership(
                        organization_id=org,
                        branch_id=branch,
                        user_id=row.user_id,
                        role_id=manager.id,
                    )
                )
                created += 1
            elif existing.status != "active":
                existing.status = "active"
                created += 1
            _flush(session)
        old = session.get(Membership, mapping.membership_id)
        if old is not None and old.status != "revoked":
            old.status = "revoked"  # superseded, never deleted
            revoked += 1
            _flush(session)
        applied.append(mapping.membership_id)
    return LegacyReport(
        dry_run=False,
        rows=report(session, org).rows,
        applied=applied,
        skipped=skipped,
        created_memberships=created,
        revoked_memberships=revoked,
    )
