"""Branch scope of a report: what the caller may see, narrowed (never widened) by the request.

Layer one of two. The permitted branches are those where the caller holds EVERY permission the report needs (an
organization-wide grant covers all branches). A requested branch list can only narrow that set; naming a branch the
caller may not see answers 403 and reveals nothing about it. Layer two is forced row-level security on every table the
report reads, which does not trust this module.

Branches without a usable time zone are excluded and reported: a local business date cannot be derived for them, and
this product never assumes UTC or any other zone.
"""

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ForbiddenError
from app.models import Branch
from app.schemas.reports import BranchRef, ExcludedBranch


@dataclass(frozen=True)
class BranchInfo:
    id: uuid.UUID
    name: str
    timezone: str | None


@dataclass(frozen=True)
class ReportScope:
    organization_id: uuid.UUID
    branches: tuple[BranchInfo, ...]  # in scope and with a usable time zone (or zones not required)
    excluded: tuple[tuple[BranchInfo, str], ...]

    @property
    def ids(self) -> list[str]:
        return [str(b.id) for b in self.branches]

    @property
    def empty(self) -> bool:
        return not self.branches

    def refs(self) -> list[BranchRef]:
        return [BranchRef(id=b.id, name=b.name) for b in self.branches]

    def excluded_refs(self) -> list[ExcludedBranch]:
        return [ExcludedBranch(id=b.id, name=b.name, reason=r) for b, r in self.excluded]

    def names(self) -> dict[uuid.UUID, str]:
        return {b.id: b.name for b in self.branches}


def _valid_zone(name: str | None) -> bool:
    if not name:
        return False
    try:
        ZoneInfo(name)
    except Exception:
        return False
    return True


def permitted_branches(
    session: Session, ctx: AuthContext, org: uuid.UUID, permissions: Iterable[str]
) -> list[BranchInfo]:
    needed = list(permissions)
    rows = session.execute(
        select(Branch.id, Branch.name, Branch.timezone)
        .where(Branch.organization_id == org)
        .order_by(Branch.name)
    ).all()
    return [
        BranchInfo(id=r[0], name=r[1], timezone=r[2])
        for r in rows
        if all(ctx.has_permission(p, org, r[0]) for p in needed)
    ]


def resolve_scope(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    permissions: str | Sequence[str],
    requested: Sequence[uuid.UUID] | None = None,
    *,
    need_timezone: bool = True,
) -> ReportScope:
    """The branches a report may read. Raises 403 when a requested branch is outside the caller's permitted set."""
    needed = (permissions,) if isinstance(permissions, str) else tuple(permissions)
    allowed = permitted_branches(session, ctx, org, needed)
    if requested:
        by_id = {b.id: b for b in allowed}
        for branch_id in requested:
            if branch_id not in by_id:
                raise ForbiddenError("You cannot report on that branch.")
        chosen = [by_id[b] for b in dict.fromkeys(requested)]
    else:
        chosen = allowed
    return _split(org, chosen, need_timezone)


def _split(org: uuid.UUID, chosen: Sequence[BranchInfo], need_timezone: bool) -> ReportScope:
    usable: list[BranchInfo] = []
    excluded: list[tuple[BranchInfo, str]] = []
    for branch in chosen:
        if need_timezone and not _valid_zone(branch.timezone):
            reason = "time zone not set" if not branch.timezone else "time zone invalid"
            excluded.append((branch, reason))
        else:
            usable.append(branch)
    return ReportScope(org, tuple(usable), tuple(excluded))


def sub_scope(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    permission: str,
    base: ReportScope,
    *,
    need_timezone: bool = False,
) -> ReportScope:
    """The part of `base` where the caller also holds `permission` (a section of a larger report).

    Never widens: only branches already in `base` (usable or excluded) can appear, and only where the caller holds
    the extra permission.
    """
    allowed = {b.id for b in permitted_branches(session, ctx, org, [permission])}
    pool = [*base.branches, *[b for b, _ in base.excluded]]
    return _split(org, [b for b in pool if b.id in allowed], need_timezone)
