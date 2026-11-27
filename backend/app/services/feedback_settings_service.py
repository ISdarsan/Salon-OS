"""Phase 9: the external public-review link and the complaint reopen window (Owner only)."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ForbiddenError, NotFoundError, UnprocessableError
from app.core.permissions import Perm
from app.models import Branch, FeedbackBranchSettings, FeedbackSettings
from app.schemas.feedback import (
    BranchLink,
    BranchLinkWrite,
    FeedbackSettingsRead,
    FeedbackSettingsWrite,
)
from app.services.feedback_common import audit, flush


def _require(ctx: AuthContext, org: uuid.UUID) -> None:
    if not ctx.has_permission(Perm.FEEDBACK_CONFIGURE, org, None):
        raise ForbiddenError()


def _read(session: Session, org: uuid.UUID) -> FeedbackSettingsRead:
    row = session.get(FeedbackSettings, org)
    links = {
        r.branch_id: r.public_review_url
        for r in session.scalars(
            select(FeedbackBranchSettings).where(FeedbackBranchSettings.organization_id == org)
        )
    }
    branches = session.execute(
        select(Branch.id, Branch.name)
        .where(Branch.organization_id == org, Branch.status != "archived")
        .order_by(Branch.name)
    ).all()
    return FeedbackSettingsRead(
        public_review_url=row.public_review_url if row else None,
        complaint_reopen_days=row.complaint_reopen_days if row else 14,
        complaint_first_response_hours=row.complaint_first_response_hours if row else 24,
        complaint_resolution_hours=row.complaint_resolution_hours if row else 72,
        branches=[
            BranchLink(branch_id=b[0], branch_name=b[1], public_review_url=links.get(b[0]))
            for b in branches
        ],
    )


def get_settings(session: Session, ctx: AuthContext, org: uuid.UUID) -> FeedbackSettingsRead:
    _require(ctx, org)
    return _read(session, org)


def put_settings(
    session: Session, ctx: AuthContext, org: uuid.UUID, data: FeedbackSettingsWrite
) -> FeedbackSettingsRead:
    _require(ctx, org)
    row = session.get(FeedbackSettings, org)
    if row is None:
        row = FeedbackSettings(organization_id=org)
        session.add(row)
    row.public_review_url = data.public_review_url
    row.complaint_reopen_days = data.complaint_reopen_days
    first = data.complaint_first_response_hours or row.complaint_first_response_hours or 24
    resolution = data.complaint_resolution_hours or row.complaint_resolution_hours or 72
    if resolution < first:
        raise UnprocessableError("Resolution time cannot be shorter than the first-response time.")
    row.complaint_first_response_hours, row.complaint_resolution_hours = first, resolution
    row.updated_by = ctx.profile_id
    flush(session)
    audit(
        session,
        ctx,
        org,
        "feedback.settings_updated",
        "feedback_settings",
        None,
        link_set=data.public_review_url is not None,
        reopen_days=data.complaint_reopen_days,
        first_response_hours=first,
        resolution_hours=resolution,
    )
    return _read(session, org)


def put_branch_link(
    session: Session, ctx: AuthContext, org: uuid.UUID, branch_id: uuid.UUID, data: BranchLinkWrite
) -> FeedbackSettingsRead:
    _require(ctx, org)
    if (
        session.scalar(
            select(Branch.id).where(Branch.organization_id == org, Branch.id == branch_id)
        )
        is None
    ):
        raise NotFoundError("Branch not found.")
    row = session.get(FeedbackBranchSettings, (org, branch_id))
    if row is None:
        row = FeedbackBranchSettings(organization_id=org, branch_id=branch_id)
        session.add(row)
    row.public_review_url = data.public_review_url
    row.updated_by = ctx.profile_id
    flush(session)
    audit(
        session,
        ctx,
        org,
        "feedback.branch_link_updated",
        "feedback_branch_settings",
        None,
        branch_id,
        link_set=data.public_review_url is not None,
    )
    return _read(session, org)
