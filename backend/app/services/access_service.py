"""User and access management (roles D-01..D-06, D-10, D-12).

Authorization is enforced three times: the route guard, this service (clear, friendly refusals) and, independently,
the database (row-level security plus the membership guard trigger from migrations 0007 and 0008). Nothing here
trusts the frontend. Identity-provider invitation is NOT implemented: access can only be assigned to a person who has
already signed in once (see docs/development/ROLE_REWORK_FINAL_DELIVERY_REPORT.md, external dependencies).
"""

import hashlib
import uuid
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import (
    AppError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnprocessableError,
)
from app.core.permissions import Perm, RoleKey
from app.core.throttle import check_lookup_allowance
from app.models import Branch, Membership, Role, StaffMember, UserProfile
from app.schemas.access import (
    AccessUserPage,
    AccessUserRead,
    AddonOption,
    AssignRequest,
    ChangeResult,
    HistoryItem,
    MembershipRead,
    ProfileLookupResult,
    RoleOption,
)
from app.services.audit_service import record_audit_event

LEGACY_ROLES = (
    RoleKey.RECEPTIONIST,
    RoleKey.FRONT_DESK,
)  # the Accountant is a current role again (Stage 3)
# Section 2: exactly one HR and one Accountant, both covering every branch (the database allows one active holder).
ORG_WIDE_ONLY = ("hr", RoleKey.ACCOUNTANT)


# --------------------------------------------------------------------------- helpers
def is_owner(ctx: AuthContext, org: uuid.UUID) -> bool:
    """Organization-wide user administration (the Owner)."""
    return ctx.has_permission(Perm.USER_MANAGE, org, None)


def manageable_branches(ctx: AuthContext, org: uuid.UUID) -> set[uuid.UUID]:
    """Branches where the caller holds Staff administration (the delegation)."""
    return {
        g.branch_id
        for g in ctx.grants
        if g.organization_id == org
        and g.branch_id is not None
        and Perm.USER_MANAGE_STAFF in g.permissions
    }


def require_access_admin(ctx: AuthContext, org: uuid.UUID) -> None:
    if not (is_owner(ctx, org) or manageable_branches(ctx, org)):
        raise ForbiddenError()


def kind_of(role: Role) -> str:
    if role.addon_base_role is not None:
        return "addon"
    if role.key == RoleKey.DELEGATE_STAFF_ADMIN:
        return "delegation"
    if role.key in LEGACY_ROLES or not role.is_assignable:
        return "legacy"
    return "business"


def label_of(role: Role) -> str:
    return f"{role.name} (retired)" if kind_of(role) == "legacy" else role.name


def translate(exc: DBAPIError) -> AppError:
    """Turn a database refusal into a clear API error. The messages raised by our triggers are authored by us."""
    orig = getattr(exc, "orig", None)
    state = getattr(orig, "sqlstate", None)
    message = str(orig).splitlines()[0] if orig is not None else ""
    if "row-level security" in message or state == "42501" and "permission denied" in message:
        return ForbiddenError("You do not have permission to make this access change.")
    if state == "42501":
        return ForbiddenError(message.capitalize())
    if state == "23514":
        return ConflictError(message.capitalize())
    if state == "23505":
        if message.lower().find("only one active") >= 0:
            return ConflictError(
                message.capitalize()
            )  # one HR, one Accountant, one Manager per branch (migration 0023)
        return ConflictError("That access already exists.")
    if state == "23503":
        return UnprocessableError("That person or branch does not exist.")
    return ConflictError("The access change could not be completed.")


def _flush(session: Session) -> None:
    try:
        session.flush()
    except DBAPIError as exc:
        raise translate(exc) from exc


def _role(session: Session, key: str) -> Role:
    role = session.scalars(select(Role).where(Role.key == key)).first()
    if role is None:
        raise NotFoundError("That role does not exist.")
    return role


def _check_branches(session: Session, org: uuid.UUID, branch_ids: list[uuid.UUID]) -> None:
    found = set(
        session.scalars(
            select(Branch.id).where(Branch.organization_id == org, Branch.id.in_(branch_ids))
        )
    )
    if found != set(branch_ids):
        raise UnprocessableError("One or more branches do not exist or are not available to you.")


# --------------------------------------------------------------------------- reads
def list_roles(session: Session, ctx: AuthContext, org: uuid.UUID) -> list[RoleOption]:
    require_access_admin(ctx, org)
    owner = is_owner(ctx, org)
    options: list[RoleOption] = []
    order = {"owner": 0, "branch_manager": 1, "staff": 2, "delegate_staff_admin": 3}
    # Technical add-ons are never business roles: they are listed by `list_addons`, not here.
    for role in session.scalars(
        select(Role).where(Role.key != "customer", Role.addon_base_role.is_(None))
    ):
        kind = kind_of(role)
        can = role.is_assignable and (owner or role.grantable_by_delegate)
        options.append(
            RoleOption(
                key=role.key,
                label=label_of(role),
                description=role.description,
                scope="organization"
                if role.allows_org_wide and not role.allows_branch_scoped
                else "branch",
                assignable=role.is_assignable,
                can_assign=can,
                kind=kind,
            )
        )
    options.sort(key=lambda o: (order.get(o.key, 9), o.key))
    return options


def _summary(statuses: list[str]) -> str:
    unique = set(statuses)
    return unique.pop() if len(unique) == 1 else "mixed"


def list_users(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    *,
    q: str | None = None,
    role: str | None = None,
    branch_id: uuid.UUID | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> AccessUserPage:
    require_access_admin(ctx, org)
    owner = is_owner(ctx, org)
    stmt = (
        select(Membership, Role, UserProfile, Branch.name)
        .join(Role, Role.id == Membership.role_id)
        .join(UserProfile, UserProfile.id == Membership.user_id)
        .outerjoin(Branch, Branch.id == Membership.branch_id)
        .where(Membership.organization_id == org, Role.key != "customer")
    )
    if not owner:  # delegates only ever see Staff memberships (and their own row)
        stmt = stmt.where(
            (Role.grantable_by_delegate.is_(True)) | (Membership.user_id == ctx.profile_id)
        )
    rows = session.execute(stmt).all()
    people: dict[uuid.UUID, dict[str, Any]] = {}
    for membership, role_row, profile, branch_name in rows:
        entry = people.setdefault(profile.id, {"profile": profile, "memberships": []})
        entry["memberships"].append(
            MembershipRead(
                id=membership.id,
                role_key=role_row.key,
                role_label=label_of(role_row),
                kind=kind_of(role_row),
                branch_id=membership.branch_id,
                branch_name=branch_name,
                status=membership.status,
            )
        )
    links = {
        m.user_profile_id: m.id
        for m in session.scalars(
            select(StaffMember).where(
                StaffMember.user_profile_id.in_(list(people) or [uuid.uuid4()])
            )
        )
        if m.user_profile_id is not None
    }
    needle = (q or "").strip().lower()
    items: list[AccessUserRead] = []
    for profile_id, entry in people.items():
        profile = entry["profile"]
        memberships: list[MembershipRead] = entry["memberships"]
        if (
            needle
            and needle not in (profile.full_name or "").lower()
            and needle not in (profile.email or "").lower()
        ):
            continue
        if role and not any(m.role_key == role for m in memberships):
            continue
        if branch_id and not any(m.branch_id == branch_id for m in memberships):
            continue
        if status and not any(m.status == status for m in memberships):
            continue
        items.append(
            AccessUserRead(
                profile_id=profile_id,
                full_name=profile.full_name,
                email=profile.email,
                staff_member_id=links.get(profile_id),
                memberships=sorted(memberships, key=lambda m: (m.role_key, m.branch_name or "")),
                summary_status=_summary([m.status for m in memberships]),
                is_self=profile_id == ctx.profile_id,
            )
        )
    items.sort(key=lambda i: (i.full_name or i.email or "").lower())
    return AccessUserPage(items=items[offset : offset + limit], total=len(items))


def get_user(
    session: Session, ctx: AuthContext, org: uuid.UUID, user_id: uuid.UUID
) -> AccessUserRead:
    page = list_users(session, ctx, org, limit=5000)
    for item in page.items:
        if item.profile_id == user_id:
            return item
    raise NotFoundError()


def lookup_profile(
    session: Session, ctx: AuthContext, org: uuid.UUID, email: str
) -> ProfileLookupResult:
    """Exact e-mail lookup of an account that has ALREADY signed in. Audited; nothing is created or sent."""
    require_access_admin(ctx, org)
    check_lookup_allowance(ctx.profile_id, "account-lookup")
    row = session.execute(
        text("SELECT profile_id, full_name FROM salonos_private.find_profile_by_email(:o, :e)"),
        {"o": org, "e": email},
    ).first()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="identity.lookup",
        resource_type="user_profile",
        organization_id=org,
        metadata={
            "email_sha256": hashlib.sha256(email.strip().lower().encode()).hexdigest(),
            "found": row is not None,
        },
    )
    note = (
        "No account with that e-mail has signed in yet. Ask the person to sign in once, or invite them through your "
        "identity provider (this product does not send invitations)."
    )
    if row is None:
        return ProfileLookupResult(found=False, note=note)
    held = session.scalar(
        select(Membership.id).where(Membership.organization_id == org, Membership.user_id == row[0])
    )
    return ProfileLookupResult(
        found=True,
        profile_id=row[0],
        full_name=row[1],
        already_has_access=held is not None,
        note="Account found.",
    )


# --------------------------------------------------------------------------- assignment
def assign(session: Session, ctx: AuthContext, org: uuid.UUID, data: AssignRequest) -> ChangeResult:
    require_access_admin(ctx, org)
    role = _role(session, data.role_key)
    if role.key == RoleKey.CUSTOMER:
        raise UnprocessableError(
            "Customers join through the customer portal, not through user management."
        )
    if role.addon_base_role is not None:
        raise UnprocessableError(
            "That is a technical add-on, not a role. An owner grants it from the add-on section."
        )
    if not role.is_assignable:
        raise UnprocessableError("That role is retired and can no longer be assigned.")
    if data.user_id == ctx.profile_id:
        raise ForbiddenError("You cannot change your own access.")
    owner = is_owner(ctx, org)
    if not owner:
        if not role.grantable_by_delegate:
            raise ForbiddenError("Only an owner can assign this role.")
        manageable = manageable_branches(ctx, org)
        if not data.branch_ids or not set(data.branch_ids) <= manageable:
            raise ForbiddenError(
                "You can only assign people to branches where you administer staff."
            )
    if (role.allows_org_wide and not role.allows_branch_scoped) or role.key in ORG_WIDE_ONLY:
        scopes: list[uuid.UUID | None] = [None]
        if data.branch_ids:
            raise UnprocessableError(
                "This role covers the whole organization; do not choose branches."
            )
    else:
        if not data.branch_ids:
            raise UnprocessableError("Choose at least one branch for this role.")
        _check_branches(session, org, data.branch_ids)
        scopes = list(dict.fromkeys(data.branch_ids))
    changed: list[uuid.UUID] = []
    unchanged: list[uuid.UUID] = []
    for branch in scopes:
        existing = session.scalars(
            select(Membership).where(
                Membership.organization_id == org,
                Membership.user_id == data.user_id,
                Membership.role_id == role.id,
                Membership.branch_id.is_(None)
                if branch is None
                else Membership.branch_id == branch,
            )
        ).first()
        if existing is not None and existing.status == "active":
            unchanged.append(existing.id)
            continue
        if existing is not None:
            existing.status = "active"  # re-assigning a suspended or revoked row (the unique index forbids a twin)
            _flush(session)
            changed.append(existing.id)
            continue
        membership = Membership(
            organization_id=org, branch_id=branch, user_id=data.user_id, role_id=role.id
        )
        session.add(membership)
        _flush(session)
        changed.append(membership.id)
    return ChangeResult(
        changed=changed, unchanged=unchanged, skipped=[], message=f"{role.name} access saved."
    )


# --------------------------------------------------------------------------- lifecycle (D-10)
_TRANSITIONS: dict[str, tuple[set[str], str]] = {
    "suspend": ({"active"}, "suspended"),
    "reactivate": ({"suspended"}, "active"),
    "revoke": ({"active", "suspended"}, "revoked"),
}


def _may_touch(session: Session, ctx: AuthContext, org: uuid.UUID, membership: Membership) -> bool:
    if is_owner(ctx, org):
        return True
    role = session.get(Role, membership.role_id)
    return bool(
        role is not None
        and role.grantable_by_delegate
        and membership.branch_id is not None
        and membership.branch_id in manageable_branches(ctx, org)
    )


def change_status(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    action: str,
    *,
    user_id: uuid.UUID | None = None,
    membership_id: uuid.UUID | None = None,
) -> ChangeResult:
    require_access_admin(ctx, org)
    allowed_from, target = _TRANSITIONS[action]
    stmt = select(Membership).where(Membership.organization_id == org)
    stmt = (
        stmt.where(Membership.id == membership_id)
        if membership_id
        else stmt.where(Membership.user_id == user_id)
    )
    rows = list(session.scalars(stmt))
    if not rows:
        raise NotFoundError()
    if any(m.user_id == ctx.profile_id for m in rows):
        raise ForbiddenError("You cannot change your own access.")
    changed: list[uuid.UUID] = []
    unchanged: list[uuid.UUID] = []
    skipped: list[uuid.UUID] = []
    # Parents before their delegations: the database cascades a parent's change to its delegations (migration 0009),
    # and a delegation can only be reactivated while its parent is active.
    delegation_role = _role(session, RoleKey.DELEGATE_STAFF_ADMIN).id
    addon_roles = set(session.scalars(select(Role.id).where(Role.addon_base_role.is_not(None))))
    rows.sort(key=lambda m: m.role_id == delegation_role or m.role_id in addon_roles)
    for membership in rows:
        session.refresh(membership)  # a cascade may already have changed this row
        if not _may_touch(session, ctx, org, membership):
            skipped.append(membership.id)
        elif membership.status in allowed_from:
            membership.status = target
            _flush(session)
            changed.append(membership.id)
        else:
            unchanged.append(membership.id)
    if not changed and skipped and not unchanged:
        raise ForbiddenError("You do not have permission to change this person's access.")
    verb = {"suspend": "suspended", "reactivate": "reactivated", "revoke": "revoked"}[action]
    note = f"Access {verb} on {len(changed)} membership(s)."
    if action == "suspend":
        note += " It is blocked on the person's next request; a signed-in session is not ended by this product."
    return ChangeResult(changed=changed, unchanged=unchanged, skipped=skipped, message=note)


# --------------------------------------------------------------------------- delegation (D-06): Owner only
def _delegation_membership(
    session: Session, org: uuid.UUID, user_id: uuid.UUID, branch_id: uuid.UUID, role: Role
) -> Membership | None:
    return session.scalars(
        select(Membership).where(
            Membership.organization_id == org,
            Membership.user_id == user_id,
            Membership.branch_id == branch_id,
            Membership.role_id == role.id,
        )
    ).first()


def grant_delegation(
    session: Session, ctx: AuthContext, org: uuid.UUID, user_id: uuid.UUID, branch_id: uuid.UUID
) -> ChangeResult:
    if not is_owner(ctx, org):
        raise ForbiddenError("Only an owner can grant Staff administration.")
    if user_id == ctx.profile_id:
        raise ForbiddenError("You cannot change your own access.")
    _check_branches(session, org, [branch_id])
    manager = _role(session, RoleKey.BRANCH_MANAGER)
    held = session.scalars(
        select(Membership).where(
            Membership.organization_id == org,
            Membership.user_id == user_id,
            Membership.branch_id == branch_id,
            Membership.role_id == manager.id,
            Membership.status == "active",
        )
    ).first()
    if held is None:
        raise UnprocessableError(
            "Staff administration can only be granted to an active Manager of that branch."
        )
    role = _role(session, RoleKey.DELEGATE_STAFF_ADMIN)
    existing = _delegation_membership(session, org, user_id, branch_id, role)
    if existing is not None and existing.status == "active":
        return ChangeResult(
            changed=[], unchanged=[existing.id], skipped=[], message="Already granted."
        )
    if existing is not None:
        existing.status = "active"
        _flush(session)
        return ChangeResult(
            changed=[existing.id], unchanged=[], skipped=[], message="Staff administration granted."
        )
    membership = Membership(
        organization_id=org, branch_id=branch_id, user_id=user_id, role_id=role.id
    )
    session.add(membership)
    _flush(session)
    return ChangeResult(
        changed=[membership.id], unchanged=[], skipped=[], message="Staff administration granted."
    )


def revoke_delegation(
    session: Session, ctx: AuthContext, org: uuid.UUID, user_id: uuid.UUID, branch_id: uuid.UUID
) -> ChangeResult:
    if not is_owner(ctx, org):
        raise ForbiddenError("Only an owner can revoke Staff administration.")
    role = _role(session, RoleKey.DELEGATE_STAFF_ADMIN)
    existing = _delegation_membership(session, org, user_id, branch_id, role)
    if existing is None or existing.status == "revoked":
        return ChangeResult(
            changed=[],
            unchanged=[existing.id] if existing else [],
            skipped=[],
            message="Nothing to revoke.",
        )
    existing.status = "revoked"
    _flush(session)
    return ChangeResult(
        changed=[existing.id], unchanged=[], skipped=[], message="Staff administration revoked."
    )


# --------------------------------------------------------------------------- technical add-ons: Owner only
def list_addons(session: Session, ctx: AuthContext, org: uuid.UUID) -> list[AddonOption]:
    """The technical add-ons an Owner can grant. They are permission sets, never business roles."""
    if not is_owner(ctx, org):
        raise ForbiddenError("Only an owner can see or grant add-ons.")
    out: list[AddonOption] = []
    for role in session.scalars(
        select(Role).where(Role.addon_base_role.is_not(None)).order_by(Role.key)
    ):
        assert role.addon_base_role is not None  # noqa: S101
        out.append(
            AddonOption(
                key=role.key,
                label=role.name,
                description=role.description,
                base_role_key=role.addon_base_role,
                permissions=sorted(p.key for p in role.permissions),
            )
        )
    return out


def _addon_role(session: Session, key: str) -> Role:
    role = _role(session, key)
    if role.addon_base_role is None:
        raise UnprocessableError("That is not a permission add-on.")
    return role


def grant_addon(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    user_id: uuid.UUID,
    branch_id: uuid.UUID,
    addon_key: str,
) -> ChangeResult:
    if not is_owner(ctx, org):
        raise ForbiddenError("Only an owner can grant add-ons.")
    if user_id == ctx.profile_id:
        raise ForbiddenError("You cannot change your own access.")
    role = _addon_role(session, addon_key)
    _check_branches(session, org, [branch_id])
    base = _role(session, str(role.addon_base_role))
    held = session.scalars(
        select(Membership).where(
            Membership.organization_id == org,
            Membership.user_id == user_id,
            Membership.branch_id == branch_id,
            Membership.role_id == base.id,
            Membership.status == "active",
        )
    ).first()
    if held is None:
        raise UnprocessableError(
            f"This add-on can only be granted to an active {base.name} of that branch."
        )
    existing = session.scalars(
        select(Membership).where(
            Membership.organization_id == org,
            Membership.user_id == user_id,
            Membership.branch_id == branch_id,
            Membership.role_id == role.id,
        )
    ).first()
    if existing is not None and existing.status == "active":
        return ChangeResult(
            changed=[], unchanged=[existing.id], skipped=[], message="Already granted."
        )
    if existing is not None:
        existing.status = "active"
        _flush(session)
        return ChangeResult(
            changed=[existing.id], unchanged=[], skipped=[], message=f"{role.name} granted."
        )
    membership = Membership(
        organization_id=org, branch_id=branch_id, user_id=user_id, role_id=role.id
    )
    session.add(membership)
    _flush(session)
    return ChangeResult(
        changed=[membership.id], unchanged=[], skipped=[], message=f"{role.name} granted."
    )


def revoke_addon(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    user_id: uuid.UUID,
    branch_id: uuid.UUID,
    addon_key: str,
) -> ChangeResult:
    if not is_owner(ctx, org):
        raise ForbiddenError("Only an owner can revoke add-ons.")
    role = _addon_role(session, addon_key)
    existing = session.scalars(
        select(Membership).where(
            Membership.organization_id == org,
            Membership.user_id == user_id,
            Membership.branch_id == branch_id,
            Membership.role_id == role.id,
        )
    ).first()
    if existing is None or existing.status == "revoked":
        return ChangeResult(
            changed=[],
            unchanged=[existing.id] if existing else [],
            skipped=[],
            message="Nothing to revoke.",
        )
    existing.status = "revoked"
    _flush(session)
    return ChangeResult(
        changed=[existing.id], unchanged=[], skipped=[], message=f"{role.name} revoked."
    )


# --------------------------------------------------------------------------- access history (D-12): Owner only
def history(
    session: Session, ctx: AuthContext, org: uuid.UUID, user_id: uuid.UUID
) -> list[HistoryItem]:
    if not is_owner(ctx, org):
        raise ForbiddenError("Access history is visible to owners only.")
    rows = session.execute(
        text(
            "SELECT occurred_at, action, actor_user_id, metadata FROM salonos.audit_logs "
            "WHERE organization_id = :o AND action LIKE 'access.%' AND metadata->>'target_user_id' = :u "
            "ORDER BY occurred_at DESC, id DESC LIMIT 300"
        ),
        {"o": org, "u": str(user_id)},
    ).all()
    actor_ids = {r[2] for r in rows if r[2] is not None}
    names = {
        p.id: p.full_name or p.email
        for p in session.scalars(
            select(UserProfile).where(UserProfile.id.in_(list(actor_ids) or [uuid.uuid4()]))
        )
    }

    def uid(value: Any) -> uuid.UUID | None:
        return uuid.UUID(value) if value else None

    return [
        HistoryItem(
            occurred_at=r[0],
            action=r[1],
            actor_profile_id=r[2],
            actor_name=names.get(r[2]) if r[2] else None,
            role_before=r[3].get("role_before"),
            role_after=r[3].get("role_after"),
            branch_before=uid(r[3].get("branch_before")),
            branch_after=uid(r[3].get("branch_after")),
            status_before=r[3].get("status_before"),
            status_after=r[3].get("status_after"),
            via=r[3].get("via"),
        )
        for r in rows
    ]
