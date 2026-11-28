"""Legacy Receptionist / front-desk membership migration: a dry-run report and an owner-confirmed apply.

The business has three internal roles (Owner, Manager, Staff). Front-desk work is granted as Staff plus technical
add-ons (migration 0014). This tool offers that mapping, one person and branch at a time, and only on the Owner's
explicit confirmation:

    front_desk    -> Staff + addon_billing_desk
    receptionist  -> Staff + addon_billing_desk + addon_booking_desk
    accountant    -> NEVER converted: it stays exactly as it is and is shown for information only.

Rules that hold for every mapping:
  * Nothing is remapped automatically; the dry run shows the complete before/after permission diff (what the person
    would GAIN and what they would LOSE) and the Owner must accept the gained permissions for that person.
  * An organization-wide legacy membership is never mapped without the Owner choosing the branches; branches are
    never invented.
  * A suspended legacy membership, or an existing Staff membership that is not active, is NOT mapped (that would
    reactivate access somebody decided to suspend). Resolve it first.
  * The superseded membership is set to `revoked` (never deleted) and the database records every change in the
    immutable access audit. The apply is one transaction and idempotent. It is never run by the product on its own,
    and it is NOT run against any hosted database by this repository.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ForbiddenError, UnprocessableError
from app.core.permissions import RoleKey
from app.models import Branch, Membership, Role, UserProfile
from app.schemas.access import LegacyMapping, LegacyReport, LegacyRow
from app.services.access_service import _check_branches, _flush, label_of

# legacy role key -> (target role keys: the Staff base first, then the add-ons)
MAPPINGS: dict[str, tuple[str, ...]] = {
    RoleKey.FRONT_DESK: (RoleKey.STAFF, RoleKey.ADDON_BILLING_DESK),
    RoleKey.RECEPTIONIST: (RoleKey.STAFF, RoleKey.ADDON_BILLING_DESK, RoleKey.ADDON_BOOKING_DESK),
}
SUGGEST_BRANCH = (
    "Becomes Staff plus the listed technical add-ons at the same branch after your confirmation. "
    "Check the permissions gained and lost below."
)
CHOOSE_BRANCHES = (
    "Organization-wide: Staff and the add-ons are always limited to a branch, so choose the branch(es) this person "
    "should work at. Nothing is chosen for you."
)
ACCOUNTANT_NOTE = (
    "Accountant is never converted. The membership keeps working exactly as it is (read-only finance access) until "
    "you decide otherwise outside this tool."
)
SUSPENDED_NOTE = "Suspended: reactivate or revoke this membership first; it is not mapped."


def _permissions(session: Session, role_key: str) -> set[str]:
    role = session.scalars(select(Role).where(Role.key == role_key)).one()
    return {p.key for p in role.permissions}


def diff_for(session: Session, role_key: str) -> tuple[list[str], list[str], list[str], list[str]]:
    """(before, after, added, lost) permissions of mapping a legacy role to its Staff + add-on targets."""
    before = _permissions(session, role_key)
    after: set[str] = set()
    for target in MAPPINGS.get(role_key, ()):
        after |= _permissions(session, target)
    return (
        sorted(before),
        sorted(after),
        sorted(after - before),
        sorted(before - after),
    )


def report(session: Session, org: uuid.UUID) -> LegacyReport:
    """Dry run: lists every legacy membership with its proposed mapping and permission diff. Changes nothing."""
    rows = session.execute(
        select(Membership, Role, UserProfile, Branch.name)
        .join(Role, Role.id == Membership.role_id)
        .join(UserProfile, UserProfile.id == Membership.user_id)
        .outerjoin(Branch, Branch.id == Membership.branch_id)
        .where(
            Membership.organization_id == org,
            Role.key.in_([RoleKey.RECEPTIONIST, RoleKey.ACCOUNTANT, RoleKey.FRONT_DESK]),
        )
    ).all()
    out: list[LegacyRow] = []
    for membership, role, profile, branch_name in rows:
        scoped = membership.branch_id is not None
        convertible = role.key in MAPPINGS
        if not convertible:
            before = sorted(_permissions(session, role.key))
            suggestion, note, choose = None, ACCOUNTANT_NOTE, False
            after: list[str] = before
            added: list[str] = []
            lost: list[str] = []
            targets: list[str] = []
        else:
            before, after, added, lost = diff_for(session, role.key)
            targets = list(MAPPINGS[role.key])
            suggestion = RoleKey.STAFF
            if membership.status == "suspended":
                note, choose = SUSPENDED_NOTE, False
            elif scoped:
                note, choose = SUGGEST_BRANCH, False
            else:
                note, choose = CHOOSE_BRANCHES, True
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
                convertible=convertible,
                target_roles=targets,
                permissions_before=before,
                permissions_after=after,
                permissions_added=added,
                permissions_lost=lost,
            )
        )
    out.sort(key=lambda r: ((r.full_name or r.email or "").lower(), r.role_key))
    return LegacyReport(dry_run=True, rows=out)


def _membership(
    session: Session, org: uuid.UUID, user_id: uuid.UUID, branch_id: uuid.UUID, role_id: uuid.UUID
) -> Membership | None:
    return session.scalars(
        select(Membership).where(
            Membership.organization_id == org,
            Membership.user_id == user_id,
            Membership.role_id == role_id,
            Membership.branch_id == branch_id,
        )
    ).first()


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
        if not row.convertible:
            skipped.append(
                f"{mapping.membership_id}: Accountant memberships are never converted by this tool"
            )
            continue
        if not mapping.confirm:
            skipped.append(f"{mapping.membership_id}: not confirmed by the owner")
            continue
        if row.status == "revoked":
            skipped.append(f"{mapping.membership_id}: already revoked (nothing to migrate)")
            continue
        if row.status != "active":
            skipped.append(f"{mapping.membership_id}: {SUSPENDED_NOTE}")
            continue
        if row.permissions_added and not mapping.accept_added_permissions:
            skipped.append(
                f"{mapping.membership_id}: the owner has not accepted the permissions this person would gain "
                f"({', '.join(row.permissions_added)})"
            )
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
        targets = [
            session.scalars(select(Role).where(Role.key == key)).one() for key in row.target_roles
        ]
        # every branch is checked BEFORE anything is created: a mapping is all or nothing for the person
        blocked = [
            b
            for b in branches
            for role in targets
            if (held := _membership(session, org, row.user_id, b, role.id)) is not None
            and held.status != "active"
        ]
        if blocked:
            skipped.append(
                f"{mapping.membership_id}: the person already has a suspended or revoked Staff or add-on "
                "membership at a chosen branch; resolve it first (it is never reactivated by a mapping)"
            )
            continue
        for branch in branches:
            for role in targets:
                existing = _membership(session, org, row.user_id, branch, role.id)
                if existing is None:
                    session.add(
                        Membership(
                            organization_id=org,
                            branch_id=branch,
                            user_id=row.user_id,
                            role_id=role.id,
                        )
                    )
                    created += 1
                _flush(session)  # the Staff base first: an add-on needs it active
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
