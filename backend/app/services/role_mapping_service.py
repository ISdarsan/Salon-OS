"""Section 2 role mapping: a DRY-RUN report only (Stage 3).

It lists every membership with the role the new model would give it and the permissions gained and lost. It never
changes a membership: applying a role migration needs the Admin's confirmation (and, on real data, the owner's
approval), so no apply step exists here. Conflicts the model forbids (several managers for one branch, several HR or
Accountant holders, staff in several branches) are listed so the Admin settles them first.
"""

import uuid
from collections import defaultdict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Branch, Membership, Role, StaffBranchAssignment, UserProfile
from app.schemas.access import RoleMappingReport, RoleMappingRow

_FOLDED = "Reception work is folded into Manager; only one Manager per branch is allowed."

# current role key -> (target role in the section 2 model or None when retired, note)
TARGETS: dict[str, tuple[str | None, str]] = {
    "owner": ("admin", "Admin. Unchanged."),
    "branch_manager": ("manager", "Manager of this branch (also does reception)."),
    "receptionist": ("manager", _FOLDED),
    "front_desk": ("manager", _FOLDED),
    "addon_billing_desk": ("manager", "A desk add-on is folded into Manager."),
    "addon_booking_desk": ("manager", "A desk add-on is folded into Manager."),
    "addon_hr": ("hr", "Becomes the organization-wide HR (exactly one is allowed)."),
    "addon_accountant": (
        "accountant",
        "Becomes the organization-wide Accountant (exactly one is allowed).",
    ),
    "accountant": ("accountant", "Organization-wide Accountant (exactly one is allowed)."),
    "hr": ("hr", "HR. Unchanged."),
    "staff": ("staff", "Staff, fixed to one branch."),
    "customer": (None, "Retired once public booking works; the customer record and history stay."),
    "delegate_staff_admin": (
        None,
        "Retired: user and staff administration belongs to the Admin.",
    ),
    "addon_financial_reports": (None, "Retired: covered by the Accountant's view rights."),
}
UNKNOWN: tuple[str | None, str] = (None, "Not in the mapping: review by hand.")
BUNDLE_KEY = {
    "admin": "owner",
    "manager": "branch_manager",
    "hr": "hr",
    "accountant": "accountant",
    "staff": "staff",
}


def report(session: Session, org: uuid.UUID) -> RoleMappingReport:
    bundles: dict[str, set[str]] = {
        r.key: {p.key for p in r.permissions} for r in session.scalars(select(Role))
    }
    rows = session.execute(
        select(Membership, Role.key, UserProfile, Branch.name)
        .join(Role, Role.id == Membership.role_id)
        .join(UserProfile, UserProfile.id == Membership.user_id)
        .outerjoin(Branch, Branch.id == Membership.branch_id)
        .where(Membership.organization_id == org, Membership.status != "revoked")
    ).all()

    # Organization-level conflicts the model forbids.
    managers: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    holders: dict[str, set[uuid.UUID]] = defaultdict(set)
    for membership, role_key, profile, _branch_name in rows:
        if membership.status != "active":
            continue
        target = TARGETS.get(role_key, UNKNOWN)[0]
        if target == "manager" and membership.branch_id is not None:
            managers[membership.branch_id].add(profile.id)
        if target in ("hr", "accountant"):
            holders[target].add(profile.id)
    problems: list[str] = []
    for branch_id, people in sorted(managers.items(), key=lambda kv: str(kv[0])):
        if len(people) > 1:
            problems.append(f"Branch {branch_id} would have {len(people)} Managers; choose one.")
    for target, people in holders.items():
        if len(people) > 1:
            problems.append(f"{len(people)} people would be the {target}; exactly one is allowed.")

    several = list(
        session.scalars(
            select(StaffBranchAssignment.staff_id)
            .where(
                StaffBranchAssignment.organization_id == org,
                StaffBranchAssignment.status == "active",
            )
            .group_by(StaffBranchAssignment.staff_id)
            .having(func.count() > 1)
        )
    )

    out: list[RoleMappingRow] = []
    for membership, role_key, profile, branch_name in rows:
        target, note = TARGETS.get(role_key, UNKNOWN)
        before = bundles.get(role_key, set())
        after = bundles.get(BUNDLE_KEY[target], set()) if target else set()
        conflicts: list[str] = []
        if target == "manager" and membership.branch_id is None:
            conflicts.append("Organization-wide: choose the branch this Manager runs.")
        if (
            target == "manager"
            and membership.branch_id is not None
            and len(managers[membership.branch_id]) > 1
        ):
            conflicts.append("Several Managers at this branch.")
        if target in ("hr", "accountant") and len(holders[target]) > 1:
            conflicts.append(f"Several {target} holders.")
        if membership.status != "active":
            conflicts.append("Suspended: not mapped until it is reactivated or revoked.")
        out.append(
            RoleMappingRow(
                membership_id=membership.id,
                user_id=profile.id,
                full_name=profile.full_name,
                email=profile.email,
                role_key=role_key,
                branch_id=membership.branch_id,
                branch_name=branch_name,
                status=membership.status,
                target_role=target,
                note=note,
                conflicts=conflicts,
                permissions_added=sorted(after - before),
                permissions_lost=sorted(before - after),
            )
        )
    out.sort(key=lambda r: ((r.full_name or r.email or "").lower(), r.role_key))
    return RoleMappingReport(rows=out, conflicts=problems, staff_with_several_branches=several)
