"""Staff records, designations, branch assignments and skills.

No salary, attendance or HR documents here (Phase 8). Designations are owner-defined and nothing is seeded
(open question P3-08). Contact details (phone/email) are returned only to callers who can manage staff
organization-wide; everyone else with `staff.read` sees names, designation, branches and skills.
"""

import uuid
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ForbiddenError, NotFoundError, UnprocessableError
from app.core.permissions import Perm
from app.models import (
    Branch,
    Membership,
    Role,
    Service,
    StaffBranchAssignment,
    StaffDesignation,
    StaffMember,
    StaffServiceSkill,
)
from app.repositories.staff import StaffRepository
from app.schemas.staff import (
    BranchAssignmentWrite,
    DesignationCreate,
    DesignationUpdate,
    SkillsWrite,
    StaffCreate,
    StaffRead,
    StaffUpdate,
)
from app.services.audit_service import record_audit_event
from app.services.db_helpers import run_or_conflict


# --------------------------------------------------------------------------- designations
def create_designation(
    session: Session, actor: uuid.UUID | None, org: uuid.UUID, data: DesignationCreate
) -> StaffDesignation:
    designation = StaffDesignation(
        organization_id=org, name=data.name, sort_order=data.sort_order, status=data.status
    )
    run_or_conflict(
        session, lambda: session.add(designation), "A designation with this name already exists."
    )
    record_audit_event(
        session,
        actor_user_id=actor,
        action="staff.designation_created",
        resource_type="staff_designation",
        resource_id=designation.id,
        organization_id=org,
        metadata={"name": designation.name},
    )
    return designation


def update_designation(
    session: Session,
    actor: uuid.UUID | None,
    org: uuid.UUID,
    designation_id: uuid.UUID,
    data: DesignationUpdate,
) -> StaffDesignation:
    designation = StaffRepository(session).get_designation(org, designation_id)
    if designation is None:
        raise NotFoundError()
    changes = data.model_dump(exclude_unset=True)
    for key, value in changes.items():
        setattr(designation, key, value)
    run_or_conflict(session, lambda: None, "A designation with this name already exists.")
    record_audit_event(
        session,
        actor_user_id=actor,
        action="staff.designation_updated",
        resource_type="staff_designation",
        resource_id=designation.id,
        organization_id=org,
        metadata={"fields": sorted(changes)},
    )
    return designation


# --------------------------------------------------------------------------- validation helpers
def _check_designation(session: Session, org: uuid.UUID, designation_id: uuid.UUID | None) -> None:
    if (
        designation_id is not None
        and StaffRepository(session).get_designation(org, designation_id) is None
    ):
        raise UnprocessableError("The designation does not exist in this organization.")


def _check_login(session: Session, org: uuid.UUID, user_profile_id: uuid.UUID | None) -> None:
    """A staff member can only be linked to an account that belongs to this organization."""
    if user_profile_id is None:
        return
    member = session.scalars(
        select(Membership.id).where(
            Membership.organization_id == org,
            Membership.user_id == user_profile_id,
            Membership.status == "active",
        )
    ).first()
    if member is None:
        raise UnprocessableError("That login does not belong to this organization.")


def _check_branches(session: Session, org: uuid.UUID, branch_ids: list[uuid.UUID]) -> None:
    if not branch_ids:
        return
    found = set(
        session.scalars(
            select(Branch.id).where(Branch.organization_id == org, Branch.id.in_(branch_ids))
        )
    )
    if found != set(branch_ids):
        raise UnprocessableError("One or more branches do not exist in this organization.")


def _check_single_branch(branch_ids: list[uuid.UUID]) -> None:
    """A staff member belongs to exactly one branch (master prompt section 2). The database enforces it as well."""
    if len(set(branch_ids)) > 1:
        raise UnprocessableError(
            "A staff member belongs to exactly one branch. Only an Admin can transfer them to another."
        )


def _check_services(session: Session, org: uuid.UUID, service_ids: list[uuid.UUID]) -> None:
    if not service_ids:
        return
    found = set(
        session.scalars(
            select(Service.id).where(Service.organization_id == org, Service.id.in_(service_ids))
        )
    )
    if found != set(service_ids):
        raise UnprocessableError("One or more services do not exist in this organization.")


def _check_primary(branch_ids: list[uuid.UUID], primary: uuid.UUID | None) -> None:
    if primary is not None and primary not in branch_ids:
        raise UnprocessableError("The primary branch must be one of the assigned branches.")


# --------------------------------------------------------------------------- delegated scope (D-05)
def _scope(ctx: AuthContext | None, org: uuid.UUID) -> set[uuid.UUID] | None:
    """None = unrestricted (the Owner, or the operator tools). Otherwise the branches this Manager administers."""
    if ctx is None or ctx.has_permission(Perm.STAFF_MANAGE, org, None):
        return None
    branches = {
        g.branch_id
        for g in ctx.grants
        if g.organization_id == org
        and g.branch_id is not None
        and Perm.USER_MANAGE_STAFF in g.permissions
    }
    if not branches:
        raise ForbiddenError()
    return branches


def _require_in_scope(session: Session, member: StaffMember, scope: set[uuid.UUID] | None) -> None:
    if scope is None:
        return
    assigned = {
        a.branch_id
        for a in StaffRepository(session).all_assignments(member.id)
        if a.status == "active"
    }
    if not assigned & scope:
        raise ForbiddenError("This staff member is not assigned to a branch you administer.")


def _require_branches_in_scope(branch_ids: list[uuid.UUID], scope: set[uuid.UUID] | None) -> None:
    if scope is not None and not set(branch_ids) <= scope:
        raise ForbiddenError("You can only use branches where you administer staff.")


def _require_login_in_scope(
    session: Session, org: uuid.UUID, profile_id: uuid.UUID | None, scope: set[uuid.UUID] | None
) -> None:
    """A delegate may only link a login that already holds Staff access at one of their branches."""
    if scope is None or profile_id is None:
        return
    found = session.scalars(
        select(Membership.id)
        .join(Role, Role.id == Membership.role_id)
        .where(
            Membership.organization_id == org,
            Membership.user_id == profile_id,
            Membership.status == "active",
            Role.key == "staff",
            Membership.branch_id.in_(scope),
        )
    ).first()
    if found is None:
        raise ForbiddenError(
            "You can only link a login that holds Staff access at one of your branches."
        )


# --------------------------------------------------------------------------- staff
def to_read(
    session: Session,
    members: list[StaffMember],
    *,
    include_contact: bool | Callable[[list[uuid.UUID]], bool],
) -> list[StaffRead]:
    repo = StaffRepository(session)
    ids = [m.id for m in members]
    assignments = repo.assignments(ids)
    skills = repo.skills(ids)
    result: list[StaffRead] = []
    for member in members:
        read = StaffRead.model_validate(member)
        rows = assignments.get(member.id, [])
        read.branch_ids = sorted(a.branch_id for a in rows)
        read.primary_branch_id = next((a.branch_id for a in rows if a.is_primary), None)
        read.service_ids = sorted(skills.get(member.id, []))
        allowed = include_contact(read.branch_ids) if callable(include_contact) else include_contact
        if not allowed:
            read.phone = None
            read.email = None
        result.append(read)
    return result


def _apply_branches(
    session: Session,
    org: uuid.UUID,
    staff_id: uuid.UUID,
    branch_ids: list[uuid.UUID],
    primary: uuid.UUID | None,
) -> None:
    existing = {a.branch_id: a for a in StaffRepository(session).all_assignments(staff_id)}
    wanted = set(branch_ids)
    for assignment in existing.values():
        assignment.is_primary = False  # clear first so the one-primary unique index never trips
    # End the branches that are no longer wanted BEFORE adding a new one, so the one-active-branch index never trips.
    for branch_id, ended in existing.items():
        if branch_id not in wanted:
            ended.status = "ended"
    session.flush()
    for branch_id in wanted:
        row = existing.get(branch_id)
        if row is None:
            session.add(
                StaffBranchAssignment(organization_id=org, staff_id=staff_id, branch_id=branch_id)
            )
        else:
            row.status = "active"
    session.flush()
    if primary is not None:
        for row in StaffRepository(session).all_assignments(staff_id):
            if row.branch_id == primary:
                row.is_primary = True
        session.flush()


def _apply_skills(
    session: Session, org: uuid.UUID, staff_id: uuid.UUID, service_ids: list[uuid.UUID]
) -> None:
    existing = {s.service_id: s for s in StaffRepository(session).all_skills(staff_id)}
    wanted = set(service_ids)
    for service_id in wanted:
        row = existing.get(service_id)
        if row is None:
            session.add(
                StaffServiceSkill(organization_id=org, staff_id=staff_id, service_id=service_id)
            )
        else:
            row.is_active = True
    for service_id, row in existing.items():
        if service_id not in wanted:
            row.is_active = False
    session.flush()


def create_staff(
    session: Session,
    actor: uuid.UUID | None,
    org: uuid.UUID,
    data: StaffCreate,
    *,
    ctx: AuthContext | None = None,
) -> StaffMember:
    scope = _scope(ctx, org)
    if scope is not None and not data.branch_ids:
        raise ForbiddenError("Choose at least one branch you administer.")
    _require_branches_in_scope(data.branch_ids, scope)
    _require_login_in_scope(session, org, data.user_profile_id, scope)
    _check_designation(session, org, data.designation_id)
    _check_login(session, org, data.user_profile_id)
    _check_branches(session, org, data.branch_ids)
    _check_single_branch(data.branch_ids)
    _check_services(session, org, data.service_ids)
    _check_primary(data.branch_ids, data.primary_branch_id)
    member = StaffMember(
        organization_id=org,
        full_name=data.full_name,
        display_name=data.display_name,
        designation_id=data.designation_id,
        user_profile_id=data.user_profile_id,
        phone=data.phone,
        email=data.email,
        joined_on=data.joined_on,
        status=data.status,
    )
    run_or_conflict(
        session,
        lambda: session.add(member),
        "That login is already linked to another staff member.",
    )
    _apply_branches(session, org, member.id, data.branch_ids, data.primary_branch_id)
    _apply_skills(session, org, member.id, data.service_ids)
    # Audit metadata deliberately excludes contact details.
    record_audit_event(
        session,
        actor_user_id=actor,
        action="staff.created",
        resource_type="staff_member",
        resource_id=member.id,
        organization_id=org,
        metadata={"branches": len(data.branch_ids), "skills": len(data.service_ids)},
    )
    return member


def get_staff(session: Session, org: uuid.UUID, staff_id: uuid.UUID) -> StaffMember:
    member = StaffRepository(session).get_staff(org, staff_id)
    if member is None:
        raise NotFoundError()
    return member


def update_staff(
    session: Session,
    actor: uuid.UUID | None,
    org: uuid.UUID,
    staff_id: uuid.UUID,
    data: StaffUpdate,
    *,
    ctx: AuthContext | None = None,
) -> StaffMember:
    scope = _scope(ctx, org)
    member = get_staff(session, org, staff_id)
    _require_in_scope(session, member, scope)
    changes = data.model_dump(exclude_unset=True)
    if "user_profile_id" in changes:
        _require_login_in_scope(session, org, changes["user_profile_id"], scope)
    if "designation_id" in changes:
        _check_designation(session, org, changes["designation_id"])
    if "user_profile_id" in changes:
        _check_login(session, org, changes["user_profile_id"])
    for key, value in changes.items():
        setattr(member, key, value)
    run_or_conflict(session, lambda: None, "That login is already linked to another staff member.")
    record_audit_event(
        session,
        actor_user_id=actor,
        action="staff.updated",
        resource_type="staff_member",
        resource_id=member.id,
        organization_id=org,
        metadata={"fields": sorted(changes)},
    )
    return member


def set_branches(
    session: Session,
    actor: uuid.UUID | None,
    org: uuid.UUID,
    staff_id: uuid.UUID,
    data: BranchAssignmentWrite,
    *,
    ctx: AuthContext | None = None,
) -> StaffMember:
    scope = _scope(ctx, org)
    member = get_staff(session, org, staff_id)
    _require_in_scope(session, member, scope)
    _require_branches_in_scope(data.branch_ids, scope)
    _check_branches(session, org, data.branch_ids)
    _check_single_branch(data.branch_ids)
    _check_primary(data.branch_ids, data.primary_branch_id)
    current = {
        a.branch_id
        for a in StaffRepository(session).all_assignments(member.id)
        if a.status == "active"
    }
    transfer = bool(current) and bool(data.branch_ids) and set(data.branch_ids) != current
    if transfer and ctx is not None and not ctx.has_permission(Perm.USER_MANAGE, org, None):
        raise ForbiddenError("Only an Admin can transfer a staff member to another branch.")
    _apply_branches(session, org, member.id, data.branch_ids, data.primary_branch_id)
    if transfer:
        record_audit_event(
            session,
            actor_user_id=actor,
            action="staff.transferred",
            resource_type="staff_member",
            resource_id=member.id,
            organization_id=org,
            metadata={
                "from": sorted(str(b) for b in current),
                "to": [str(b) for b in data.branch_ids],
            },
        )
    record_audit_event(
        session,
        actor_user_id=actor,
        action="staff.branches_set",
        resource_type="staff_member",
        resource_id=member.id,
        organization_id=org,
        metadata={"branches": [str(b) for b in data.branch_ids]},
    )
    return member


def set_skills(
    session: Session,
    actor: uuid.UUID | None,
    org: uuid.UUID,
    staff_id: uuid.UUID,
    data: SkillsWrite,
    *,
    ctx: AuthContext | None = None,
) -> StaffMember:
    scope = _scope(ctx, org)
    member = get_staff(session, org, staff_id)
    _require_in_scope(session, member, scope)
    _check_services(session, org, data.service_ids)
    _apply_skills(session, org, member.id, data.service_ids)
    record_audit_event(
        session,
        actor_user_id=actor,
        action="staff.skills_set",
        resource_type="staff_member",
        resource_id=member.id,
        organization_id=org,
        metadata={"skills": len(data.service_ids)},
    )
    return member
