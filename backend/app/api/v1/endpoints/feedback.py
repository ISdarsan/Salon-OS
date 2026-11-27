"""Phase 9: complaints, reviews and the feedback settings.

Route guards check the permission in the organization; the services re-check it at the record's branch, and
row-level security plus database triggers enforce it a third time. Customer routes (`/portal/...`) act only on the
signed-in customer's own records.
"""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import (
    get_session,
    require_any_org_permission,
    require_any_org_permission_of,
)
from app.core.config import Settings
from app.core.config import get_settings as get_app_settings
from app.core.context import AuthContext
from app.core.permissions import Perm
from app.schemas.common import Page, PageParams, page_params
from app.schemas.feedback import (
    BranchLinkWrite,
    CategoryCreate,
    CategoryRead,
    CategoryUpdate,
    ComplaintAssign,
    ComplaintDetail,
    ComplaintLog,
    ComplaintMessageCreate,
    ComplaintMessageRead,
    ComplaintRead,
    ComplaintStatus,
    ComplaintStatusChange,
    ComplaintSummary,
    ComplaintUpdate,
    EligibleAppointment,
    EscalationResult,
    FeedbackSettingsRead,
    FeedbackSettingsWrite,
    ManagementMessageCreate,
    PortalComplaint,
    PortalComplaintCreate,
    PortalComplaintReopen,
    PortalReview,
    Priority,
    ReviewComplaintOpen,
    ReviewCreate,
    ReviewEdit,
    ReviewInviteRead,
    ReviewLink,
    ReviewModerate,
    ReviewRead,
    ReviewResponseCreate,
    ReviewStatus,
)
from app.services import complaint_service as complaints
from app.services import feedback_settings_service as settings
from app.services import review_link_service as review_links
from app.services import review_service as reviews

router = APIRouter(prefix="/organizations/{organization_id}", tags=["complaints and reviews"])
Db = Annotated[Session, Depends(get_session)]
Paging = Annotated[PageParams, Depends(page_params)]

# customers
Submitter = Annotated[AuthContext, Depends(require_any_org_permission(Perm.COMPLAINT_SUBMIT))]
OwnComplaints = Annotated[AuthContext, Depends(require_any_org_permission(Perm.COMPLAINT_READ_OWN))]
ReviewSubmitter = Annotated[AuthContext, Depends(require_any_org_permission(Perm.REVIEW_SUBMIT))]
OwnReviews = Annotated[AuthContext, Depends(require_any_org_permission(Perm.REVIEW_READ_OWN))]
# staff and management
ComplaintViewer = Annotated[
    AuthContext,
    Depends(require_any_org_permission_of(Perm.COMPLAINT_READ, Perm.COMPLAINT_READ_INVOLVED)),
]
ComplaintReader = Annotated[AuthContext, Depends(require_any_org_permission(Perm.COMPLAINT_READ))]
ComplaintLogger = Annotated[AuthContext, Depends(require_any_org_permission(Perm.COMPLAINT_LOG))]
ComplaintManager = Annotated[
    AuthContext, Depends(require_any_org_permission(Perm.COMPLAINT_MANAGE))
]
ComplaintResolver = Annotated[
    AuthContext,
    Depends(require_any_org_permission_of(Perm.COMPLAINT_MANAGE, Perm.COMPLAINT_RESOLVE)),
]
ComplaintNoter = Annotated[
    AuthContext, Depends(require_any_org_permission_of(Perm.COMPLAINT_MANAGE, Perm.COMPLAINT_NOTE))
]
CategoryReader = Annotated[
    AuthContext,
    Depends(
        require_any_org_permission_of(
            Perm.COMPLAINT_READ, Perm.COMPLAINT_LOG, Perm.COMPLAINT_CATEGORY_MANAGE
        )
    ),
]
CategoryManager = Annotated[
    AuthContext, Depends(require_any_org_permission(Perm.COMPLAINT_CATEGORY_MANAGE))
]
ReviewViewer = Annotated[
    AuthContext,
    Depends(require_any_org_permission_of(Perm.REVIEW_READ, Perm.REVIEW_READ_ABOUT_ME)),
]
ReviewReader = Annotated[AuthContext, Depends(require_any_org_permission(Perm.REVIEW_READ))]
Moderator = Annotated[AuthContext, Depends(require_any_org_permission(Perm.REVIEW_MODERATE))]
Responder = Annotated[AuthContext, Depends(require_any_org_permission(Perm.REVIEW_RESPOND))]
Inviter = Annotated[AuthContext, Depends(require_any_org_permission(Perm.REVIEW_INVITE))]
Escalator = Annotated[AuthContext, Depends(require_any_org_permission(Perm.COMPLAINT_ESCALATION))]
AppCfg = Annotated[Settings, Depends(get_app_settings)]
Configurer = Annotated[AuthContext, Depends(require_any_org_permission(Perm.FEEDBACK_CONFIGURE))]


# ================================================================================ customer: complaints
@router.get("/portal/complaint-categories", response_model=list[CategoryRead])
def portal_categories(
    organization_id: uuid.UUID, ctx: Submitter, session: Db
) -> list[CategoryRead]:
    return complaints.list_categories(session, organization_id, include_inactive=False)


@router.post(
    "/portal/complaints", response_model=PortalComplaint, status_code=status.HTTP_201_CREATED
)
def portal_create_complaint(
    organization_id: uuid.UUID, body: PortalComplaintCreate, ctx: Submitter, session: Db
) -> PortalComplaint:
    return complaints.portal_create(session, ctx, organization_id, body)


@router.get("/portal/complaints", response_model=list[PortalComplaint])
def portal_list_complaints(
    organization_id: uuid.UUID, ctx: OwnComplaints, session: Db
) -> list[PortalComplaint]:
    return complaints.portal_list(session, ctx, organization_id)


@router.get("/portal/complaints/{complaint_id}", response_model=PortalComplaint)
def portal_get_complaint(
    organization_id: uuid.UUID, complaint_id: uuid.UUID, ctx: OwnComplaints, session: Db
) -> PortalComplaint:
    return complaints.portal_get(session, ctx, organization_id, complaint_id)


@router.post("/portal/complaints/{complaint_id}/messages", response_model=PortalComplaint)
def portal_complaint_message(
    organization_id: uuid.UUID,
    complaint_id: uuid.UUID,
    body: ComplaintMessageCreate,
    ctx: OwnComplaints,
    session: Db,
) -> PortalComplaint:
    return complaints.portal_message(session, ctx, organization_id, complaint_id, body.body)


@router.post("/portal/complaints/{complaint_id}/reopen", response_model=PortalComplaint)
def portal_reopen_complaint(
    organization_id: uuid.UUID,
    complaint_id: uuid.UUID,
    body: PortalComplaintReopen,
    ctx: OwnComplaints,
    session: Db,
) -> PortalComplaint:
    return complaints.portal_reopen(session, ctx, organization_id, complaint_id, body.reason)


# =================================================================================== customer: reviews
@router.get("/portal/reviews/eligible", response_model=list[EligibleAppointment])
def portal_eligible(
    organization_id: uuid.UUID, ctx: ReviewSubmitter, session: Db
) -> list[EligibleAppointment]:
    return reviews.eligible_appointments(session, ctx, organization_id)


@router.get("/portal/review-link", response_model=ReviewLink)
def portal_review_link(
    organization_id: uuid.UUID,
    ctx: ReviewSubmitter,
    session: Db,
    branch_id: uuid.UUID | None = None,
) -> ReviewLink:
    """The same external review link for every customer, whatever their rating."""
    return reviews.review_link(session, organization_id, branch_id)


@router.get("/portal/reviews", response_model=list[PortalReview])
def portal_my_reviews(
    organization_id: uuid.UUID, ctx: OwnReviews, session: Db
) -> list[PortalReview]:
    return reviews.my_reviews(session, ctx, organization_id)


@router.post("/portal/reviews", response_model=PortalReview, status_code=status.HTTP_201_CREATED)
def portal_create_review(
    organization_id: uuid.UUID, body: ReviewCreate, ctx: ReviewSubmitter, session: Db
) -> PortalReview:
    return reviews.create_review(session, ctx, organization_id, body)


@router.patch("/portal/reviews/{review_id}", response_model=PortalReview)
def portal_edit_review(
    organization_id: uuid.UUID,
    review_id: uuid.UUID,
    body: ReviewEdit,
    ctx: ReviewSubmitter,
    session: Db,
) -> PortalReview:
    return reviews.edit_review(session, ctx, organization_id, review_id, body)


@router.post("/portal/reviews/{review_id}/withdraw", response_model=PortalReview)
def portal_withdraw_review(
    organization_id: uuid.UUID, review_id: uuid.UUID, ctx: ReviewSubmitter, session: Db
) -> PortalReview:
    return reviews.withdraw_review(session, ctx, organization_id, review_id)


# ================================================================================== management: complaints
@router.get("/complaint-categories", response_model=list[CategoryRead])
def list_categories(
    organization_id: uuid.UUID, ctx: CategoryReader, session: Db
) -> list[CategoryRead]:
    return complaints.list_categories(session, organization_id, include_inactive=True)


@router.post(
    "/complaint-categories", response_model=CategoryRead, status_code=status.HTTP_201_CREATED
)
def create_category(
    organization_id: uuid.UUID, body: CategoryCreate, ctx: CategoryManager, session: Db
) -> CategoryRead:
    return complaints.create_category(session, ctx, organization_id, body)


@router.patch("/complaint-categories/{category_id}", response_model=CategoryRead)
def update_category(
    organization_id: uuid.UUID,
    category_id: uuid.UUID,
    body: CategoryUpdate,
    ctx: CategoryManager,
    session: Db,
) -> CategoryRead:
    return complaints.update_category(session, ctx, organization_id, category_id, body)


@router.get("/complaints/summary", response_model=ComplaintSummary)
def complaint_summary(
    organization_id: uuid.UUID,
    ctx: ComplaintReader,
    session: Db,
    branch_id: uuid.UUID | None = None,
) -> ComplaintSummary:
    return complaints.summary(session, ctx, organization_id, branch_id)


@router.get(
    "/complaints", response_model=Page[ComplaintRead], summary="Complaints (branch-limited)"
)
def list_complaints(
    organization_id: uuid.UUID,
    ctx: ComplaintViewer,
    session: Db,
    paging: Paging,
    branch_id: uuid.UUID | None = None,
    status_in: Annotated[list[ComplaintStatus] | None, Query(alias="status")] = None,
    priority: Priority | None = None,
    category_id: uuid.UUID | None = None,
    assigned_staff_id: uuid.UUID | None = None,
    unassigned: bool = False,
    overdue: bool = False,
    q: Annotated[str | None, Query(max_length=100)] = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Page[ComplaintRead]:
    return complaints.list_complaints(
        session,
        ctx,
        organization_id,
        branch_id=branch_id,
        statuses=list(status_in) if status_in else None,
        priority=priority,
        category_id=category_id,
        assigned_staff_id=assigned_staff_id,
        unassigned=unassigned,
        overdue=overdue,
        q=q,
        date_from=date_from,
        date_to=date_to,
        limit=paging.limit,
        offset=paging.offset,
    )


@router.post("/complaints", response_model=ComplaintDetail, status_code=status.HTTP_201_CREATED)
def log_complaint(
    organization_id: uuid.UUID, body: ComplaintLog, ctx: ComplaintLogger, session: Db
) -> ComplaintDetail:
    return complaints.log_complaint(session, ctx, organization_id, body)


@router.get("/complaints/{complaint_id}", response_model=ComplaintDetail)
def get_complaint(
    organization_id: uuid.UUID, complaint_id: uuid.UUID, ctx: ComplaintViewer, session: Db
) -> ComplaintDetail:
    return complaints.get_complaint(session, ctx, organization_id, complaint_id)


@router.patch("/complaints/{complaint_id}", response_model=ComplaintDetail)
def update_complaint(
    organization_id: uuid.UUID,
    complaint_id: uuid.UUID,
    body: ComplaintUpdate,
    ctx: ComplaintManager,
    session: Db,
) -> ComplaintDetail:
    return complaints.update_complaint(session, ctx, organization_id, complaint_id, body)


@router.post("/complaints/{complaint_id}/assign", response_model=ComplaintDetail)
def assign_complaint(
    organization_id: uuid.UUID,
    complaint_id: uuid.UUID,
    body: ComplaintAssign,
    ctx: ComplaintManager,
    session: Db,
) -> ComplaintDetail:
    return complaints.assign_complaint(session, ctx, organization_id, complaint_id, body)


@router.post("/complaints/{complaint_id}/status", response_model=ComplaintDetail)
def change_complaint_status(
    organization_id: uuid.UUID,
    complaint_id: uuid.UUID,
    body: ComplaintStatusChange,
    ctx: ComplaintResolver,
    session: Db,
) -> ComplaintDetail:
    return complaints.change_status(session, ctx, organization_id, complaint_id, body)


@router.post(
    "/complaints/{complaint_id}/messages",
    response_model=ComplaintMessageRead,
    status_code=status.HTTP_201_CREATED,
)
def add_complaint_message(
    organization_id: uuid.UUID,
    complaint_id: uuid.UUID,
    body: ManagementMessageCreate,
    ctx: ComplaintNoter,
    session: Db,
) -> ComplaintMessageRead:
    return complaints.add_message(session, ctx, organization_id, complaint_id, body)


@router.post(
    "/complaints/escalate-overdue",
    response_model=EscalationResult,
    summary="Escalate complaints past their first-response or resolution time to the Admin",
)
def escalate_overdue(organization_id: uuid.UUID, ctx: Escalator, session: Db) -> EscalationResult:
    return review_links.escalate_overdue(session, ctx, organization_id)


# =================================================================================== management: reviews
@router.post(
    "/appointments/{appointment_id}/review-invite",
    response_model=ReviewInviteRead,
    summary="Issue (or fetch) the single-use review link for a completed, billed visit",
)
def issue_review_invite(
    organization_id: uuid.UUID,
    appointment_id: uuid.UUID,
    ctx: Inviter,
    session: Db,
    app_settings: AppCfg,
) -> ReviewInviteRead:
    return review_links.issue_invite(session, app_settings, ctx, organization_id, appointment_id)


@router.get("/reviews", response_model=Page[ReviewRead], summary="Reviews (branch-limited)")
def list_reviews(
    organization_id: uuid.UUID,
    ctx: ReviewViewer,
    session: Db,
    paging: Paging,
    branch_id: uuid.UUID | None = None,
    rating_min: Annotated[int | None, Query(ge=1, le=5)] = None,
    rating_max: Annotated[int | None, Query(ge=1, le=5)] = None,
    service_id: uuid.UUID | None = None,
    staff_id: uuid.UUID | None = None,
    status_in: Annotated[ReviewStatus | None, Query(alias="status")] = None,
    low_only: bool = False,
    q: Annotated[str | None, Query(max_length=100)] = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Page[ReviewRead]:
    return reviews.list_reviews(
        session,
        ctx,
        organization_id,
        branch_id=branch_id,
        rating_min=rating_min,
        rating_max=rating_max,
        service_id=service_id,
        staff_id=staff_id,
        status=status_in,
        low_only=low_only,
        q=q,
        date_from=date_from,
        date_to=date_to,
        limit=paging.limit,
        offset=paging.offset,
    )


@router.get("/reviews/{review_id}", response_model=ReviewRead)
def get_review(
    organization_id: uuid.UUID, review_id: uuid.UUID, ctx: ReviewViewer, session: Db
) -> ReviewRead:
    return reviews.get_review(session, ctx, organization_id, review_id)


@router.post("/reviews/{review_id}/moderate", response_model=ReviewRead)
def moderate_review(
    organization_id: uuid.UUID,
    review_id: uuid.UUID,
    body: ReviewModerate,
    ctx: Moderator,
    session: Db,
) -> ReviewRead:
    return reviews.moderate(session, ctx, organization_id, review_id, body)


@router.post(
    "/reviews/{review_id}/responses", response_model=ReviewRead, status_code=status.HTTP_201_CREATED
)
def respond_to_review(
    organization_id: uuid.UUID,
    review_id: uuid.UUID,
    body: ReviewResponseCreate,
    ctx: Responder,
    session: Db,
) -> ReviewRead:
    return reviews.respond(session, ctx, organization_id, review_id, body)


@router.post(
    "/reviews/{review_id}/complaint",
    response_model=ComplaintDetail,
    status_code=status.HTTP_201_CREATED,
)
def open_complaint_from_review(
    organization_id: uuid.UUID,
    review_id: uuid.UUID,
    body: ReviewComplaintOpen,
    ctx: ComplaintLogger,
    session: Db,
) -> ComplaintDetail:
    return reviews.open_complaint(session, ctx, organization_id, review_id, body)


# ============================================================================================== settings
@router.get("/feedback-settings", response_model=FeedbackSettingsRead)
def get_feedback_settings(
    organization_id: uuid.UUID, ctx: Configurer, session: Db
) -> FeedbackSettingsRead:
    return settings.get_settings(session, ctx, organization_id)


@router.put("/feedback-settings", response_model=FeedbackSettingsRead)
def put_feedback_settings(
    organization_id: uuid.UUID, body: FeedbackSettingsWrite, ctx: Configurer, session: Db
) -> FeedbackSettingsRead:
    return settings.put_settings(session, ctx, organization_id, body)


@router.put("/feedback-settings/branches/{branch_id}", response_model=FeedbackSettingsRead)
def put_feedback_branch_link(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: BranchLinkWrite,
    ctx: Configurer,
    session: Db,
) -> FeedbackSettingsRead:
    return settings.put_branch_link(session, ctx, organization_id, branch_id, body)
