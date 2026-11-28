"""Phase 9: complaints.

Customers act only on their own complaints (ownership comes from the signed-in account, never from an id the client
sends). Staff act through permissions at the complaint's branch. The service checks the permission first for a clear
error; row-level security and the database triggers (state machine, field rules, history) enforce it again, so a
route that forgot a check still cannot bypass the rules. Notifications never carry complaint text.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnprocessableError
from app.core.permissions import Perm
from app.models import (
    Appointment,
    Branch,
    Complaint,
    ComplaintCategory,
    ComplaintMessage,
    ComplaintStatusHistory,
    Customer,
    FeedbackSettings,
)
from app.repositories.scheduling import NotificationRepository
from app.schemas.common import Page
from app.schemas.feedback import (
    CategoryCreate,
    CategoryRead,
    CategoryUpdate,
    ComplaintAssign,
    ComplaintDetail,
    ComplaintHistoryRead,
    ComplaintLog,
    ComplaintMessageRead,
    ComplaintRead,
    ComplaintStatusChange,
    ComplaintSummary,
    ComplaintUpdate,
    ManagementMessageCreate,
    PortalComplaint,
    PortalComplaintCreate,
)
from app.services import feedback_common as common
from app.services.customer_identity import ensure_customer, linked_customer
from app.services.feedback_common import audit, flush, set_reason
from app.services.notification_service import Kind, notify

OPEN_STATES = (
    "SUBMITTED",
    "UNDER_REVIEW",
    "ASSIGNED",
    "IN_PROGRESS",
    "WAITING_FOR_CUSTOMER",
    "REOPENED",
)
CUSTOMER_SEES_RESOLUTION = ("RESOLVED", "REJECTED", "CLOSED")


def _require(ctx: AuthContext, org: uuid.UUID, *permissions: str) -> None:
    if not any(ctx.has_permission_anywhere_in(p, org) for p in permissions):
        raise ForbiddenError()


def _require_at(ctx: AuthContext, org: uuid.UUID, branch: uuid.UUID, *permissions: str) -> None:
    if not any(ctx.has_permission(p, org, branch) for p in permissions):
        raise ForbiddenError()


def _get(session: Session, org: uuid.UUID, complaint_id: uuid.UUID) -> Complaint:
    """The complaint if row-level security lets the caller see it; otherwise a plain 404 (no existence leak)."""
    row = session.scalars(
        select(Complaint)
        .where(Complaint.organization_id == org, Complaint.id == complaint_id)
        .execution_options(populate_existing=True)  # trigger-managed columns must be current
    ).first()
    if row is None:
        raise NotFoundError("Complaint not found.")
    return row


def _reopen_days(session: Session, org: uuid.UUID) -> int:
    value = session.scalar(
        select(FeedbackSettings.complaint_reopen_days).where(
            FeedbackSettings.organization_id == org
        )
    )
    return int(value) if value else 14


def _day_start(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=UTC)


# =============================================================================================== categories
def list_categories(
    session: Session, org: uuid.UUID, *, include_inactive: bool
) -> list[CategoryRead]:
    stmt = select(ComplaintCategory).where(ComplaintCategory.organization_id == org)
    if not include_inactive:
        stmt = stmt.where(ComplaintCategory.is_active.is_(True))
    rows = session.scalars(stmt.order_by(func.lower(ComplaintCategory.name))).all()
    return [
        CategoryRead(id=r.id, name=r.name, description=r.description, is_active=r.is_active)
        for r in rows
    ]


def create_category(
    session: Session, ctx: AuthContext, org: uuid.UUID, data: CategoryCreate
) -> CategoryRead:
    if not ctx.has_permission(Perm.COMPLAINT_CATEGORY_MANAGE, org, None):
        raise ForbiddenError()
    row = ComplaintCategory(
        id=uuid.uuid4(),
        organization_id=org,
        name=data.name,
        description=data.description,
        created_by=ctx.profile_id,
    )
    session.add(row)
    flush(session, duplicate="A category with that name already exists.")
    audit(session, ctx, org, "complaint_category.created", "complaint_category", row.id)
    return CategoryRead(id=row.id, name=row.name, description=row.description, is_active=True)


def update_category(
    session: Session, ctx: AuthContext, org: uuid.UUID, category_id: uuid.UUID, data: CategoryUpdate
) -> CategoryRead:
    if not ctx.has_permission(Perm.COMPLAINT_CATEGORY_MANAGE, org, None):
        raise ForbiddenError()
    row = session.scalars(
        select(ComplaintCategory).where(
            ComplaintCategory.organization_id == org, ComplaintCategory.id == category_id
        )
    ).first()
    if row is None:
        raise NotFoundError("Category not found.")
    changed = data.model_dump(exclude_unset=True, exclude_none=True)
    for key, value in changed.items():
        setattr(row, key, value)
    flush(session, duplicate="A category with that name already exists.")
    audit(
        session,
        ctx,
        org,
        "complaint_category.updated",
        "complaint_category",
        row.id,
        fields=sorted(changed),
    )
    return CategoryRead(
        id=row.id, name=row.name, description=row.description, is_active=row.is_active
    )


# ================================================================================================== customer
def _portal_views(
    session: Session, ctx: AuthContext, org: uuid.UUID, rows: list[Complaint]
) -> list[PortalComplaint]:
    if not rows:
        return []
    ids = [r.id for r in rows]
    messages: dict[uuid.UUID, list[ComplaintMessageRead]] = {}
    for m in session.scalars(
        select(ComplaintMessage)
        .where(
            ComplaintMessage.organization_id == org,
            ComplaintMessage.complaint_id.in_(ids),
            ComplaintMessage.visibility == "customer",  # internal notes never reach the customer
        )
        .order_by(ComplaintMessage.created_at, ComplaintMessage.id)
    ):
        messages.setdefault(m.complaint_id, []).append(
            ComplaintMessageRead(
                id=m.id,
                visibility="customer",
                author_role=m.author_role,
                mine=m.author_profile_id == ctx.profile_id,
                body=m.body,
                created_at=m.created_at,
            )
        )
    branches = common.branch_names(session, org, [r.branch_id for r in rows])
    services = common.service_names(session, org, [r.service_id for r in rows])
    categories = {
        c.id: c.name
        for c in session.scalars(
            select(ComplaintCategory).where(
                ComplaintCategory.organization_id == org,
                ComplaintCategory.id.in_({r.category_id for r in rows}),
            )
        )
    }
    days = _reopen_days(session, org)
    now = datetime.now(UTC)
    views = []
    for r in rows:
        until = (
            r.resolved_at + timedelta(days=days)
            if r.status == "RESOLVED" and r.resolved_at
            else None
        )
        views.append(
            PortalComplaint(
                id=r.id,
                branch_name=branches.get(r.branch_id, ""),
                category_name=categories.get(r.category_id, ""),
                subject=r.subject,
                description=r.description,
                status=r.status,
                submitted_at=r.submitted_at,
                resolved_at=r.resolved_at,
                resolution_notes=r.resolution_notes
                if r.status in CUSTOMER_SEES_RESOLUTION
                else None,
                appointment_id=r.appointment_id,
                service_name=services.get(r.service_id) if r.service_id else None,
                can_reply=r.status != "CLOSED",
                can_reopen=until is not None and now <= until,
                reopen_until=until,
                messages=messages.get(r.id, []),
            )
        )
    return views


def portal_create(
    session: Session, ctx: AuthContext, org: uuid.UUID, data: PortalComplaintCreate
) -> PortalComplaint:
    _require(ctx, org, Perm.COMPLAINT_SUBMIT)
    customer = ensure_customer(session, ctx, org)
    branch_id = data.branch_id
    if data.appointment_id is not None:
        appointment = session.scalars(
            select(Appointment).where(
                Appointment.organization_id == org,
                Appointment.id == data.appointment_id,
                Appointment.customer_id == customer.id,
            )
        ).first()
        if appointment is None:
            raise NotFoundError("We could not find that appointment.")
        branch_id = appointment.branch_id  # an appointment decides its branch
    if branch_id is None:
        raise UnprocessableError("Choose the branch this is about.")
    branch = session.scalars(
        select(Branch).where(
            Branch.organization_id == org, Branch.id == branch_id, Branch.status == "active"
        )
    ).first()
    if branch is None:
        raise NotFoundError("We could not find that branch.")
    complaint = Complaint(
        id=uuid.uuid4(),
        organization_id=org,
        branch_id=branch_id,
        customer_id=customer.id,
        appointment_id=data.appointment_id,
        service_id=data.service_id,
        category_id=data.category_id,
        subject=data.subject,
        description=data.description,
        status="SUBMITTED",
        submitted_via="customer",
        created_by=ctx.profile_id,
    )
    session.add(complaint)
    flush(session)
    audit(
        session,
        ctx,
        org,
        "complaint.submitted",
        "complaint",
        complaint.id,
        branch_id,
        via="customer",
    )
    notify(
        session,
        actor=ctx.profile_id,
        org=org,
        branch_id=branch_id,
        recipients=NotificationRepository(session).recipients(
            org, branch_id, Perm.COMPLAINT_MANAGE
        ),
        kind=Kind.COMPLAINT_SUBMITTED,
        title="A customer submitted a complaint",
        resource_type="complaint",
        resource_id=complaint.id,
    )
    return _portal_views(session, ctx, org, [complaint])[0]


def portal_list(session: Session, ctx: AuthContext, org: uuid.UUID) -> list[PortalComplaint]:
    _require(ctx, org, Perm.COMPLAINT_READ_OWN)
    customer = linked_customer(session, ctx, org)
    if customer is None:
        return []
    rows = session.scalars(
        select(Complaint)
        .where(Complaint.organization_id == org, Complaint.customer_id == customer.id)
        .order_by(Complaint.submitted_at.desc())
        .limit(200)
    ).all()
    return _portal_views(session, ctx, org, list(rows))


def _own(session: Session, ctx: AuthContext, org: uuid.UUID, complaint_id: uuid.UUID) -> Complaint:
    _require(ctx, org, Perm.COMPLAINT_READ_OWN)
    customer = linked_customer(session, ctx, org)
    row = (
        session.scalars(
            select(Complaint).where(
                Complaint.organization_id == org,
                Complaint.id == complaint_id,
                Complaint.customer_id == customer.id,
            )
        ).first()
        if customer
        else None
    )
    if row is None:
        raise NotFoundError("Complaint not found.")
    return row


def portal_get(
    session: Session, ctx: AuthContext, org: uuid.UUID, complaint_id: uuid.UUID
) -> PortalComplaint:
    return _portal_views(session, ctx, org, [_own(session, ctx, org, complaint_id)])[0]


def portal_message(
    session: Session, ctx: AuthContext, org: uuid.UUID, complaint_id: uuid.UUID, body: str
) -> PortalComplaint:
    """The customer adds information. A complaint that was waiting for them goes back under review."""
    complaint = _own(session, ctx, org, complaint_id)
    if complaint.status == "CLOSED":
        raise ConflictError("This complaint is closed. Please submit a new complaint.")
    session.add(
        ComplaintMessage(
            id=uuid.uuid4(),
            organization_id=org,
            branch_id=complaint.branch_id,
            complaint_id=complaint.id,
            visibility="customer",
            author_role="customer",
            author_profile_id=ctx.profile_id,
            body=body,
        )
    )
    flush(session)
    if complaint.status == "WAITING_FOR_CUSTOMER":
        set_reason(session, "The customer replied")
        complaint.status = "UNDER_REVIEW"
        flush(session)
        session.refresh(complaint)
    audit(
        session,
        ctx,
        org,
        "complaint.message_added",
        "complaint",
        complaint.id,
        complaint.branch_id,
        visibility="customer",
    )
    recipients = set(
        NotificationRepository(session).recipients(org, complaint.branch_id, Perm.COMPLAINT_MANAGE)
    )
    assigned = common.staff_profile_id(session, org, complaint.assigned_staff_id)
    if assigned:
        recipients.add(assigned)
    notify(
        session,
        actor=ctx.profile_id,
        org=org,
        branch_id=complaint.branch_id,
        recipients=recipients,
        kind=Kind.COMPLAINT_MESSAGE,
        title="A customer replied to a complaint",
        resource_type="complaint",
        resource_id=complaint.id,
    )
    return _portal_views(session, ctx, org, [complaint])[0]


def portal_reopen(
    session: Session, ctx: AuthContext, org: uuid.UUID, complaint_id: uuid.UUID, reason: str
) -> PortalComplaint:
    """Within the reopen window only (the database enforces the window as well)."""
    complaint = _own(session, ctx, org, complaint_id)
    if complaint.status != "RESOLVED":
        raise ConflictError("Only a resolved complaint can be reopened.")
    days = _reopen_days(session, org)
    if complaint.resolved_at is None or datetime.now(UTC) > complaint.resolved_at + timedelta(
        days=days
    ):
        raise ConflictError(
            f"A complaint can be reopened within {days} days of its resolution. Please submit a new complaint."
        )
    set_reason(session, reason)
    complaint.status = "REOPENED"
    flush(session)
    session.refresh(complaint)  # the trigger clears resolved_at and counts the reopening
    audit(
        session,
        ctx,
        org,
        "complaint.reopened",
        "complaint",
        complaint.id,
        complaint.branch_id,
        by="customer",
    )
    notify(
        session,
        actor=ctx.profile_id,
        org=org,
        branch_id=complaint.branch_id,
        recipients=NotificationRepository(session).recipients(
            org, complaint.branch_id, Perm.COMPLAINT_MANAGE
        ),
        kind=Kind.COMPLAINT_STATUS,
        title="A customer reopened a complaint",
        resource_type="complaint",
        resource_id=complaint.id,
    )
    return _portal_views(session, ctx, org, [complaint])[0]


# ============================================================================================== management
def _views(session: Session, org: uuid.UUID, rows: list[Complaint]) -> list[ComplaintRead]:
    if not rows:
        return []
    branches = common.branch_names(session, org, [r.branch_id for r in rows])
    services = common.service_names(session, org, [r.service_id for r in rows])
    staff = common.staff_names(session, org, [r.assigned_staff_id for r in rows])
    customers = common.customer_names(session, "complaint", org, [r.id for r in rows])
    categories = {
        c.id: c.name
        for c in session.scalars(
            select(ComplaintCategory).where(
                ComplaintCategory.organization_id == org,
                ComplaintCategory.id.in_({r.category_id for r in rows}),
            )
        )
    }
    return [
        ComplaintRead(
            id=r.id,
            branch_id=r.branch_id,
            branch_name=branches.get(r.branch_id, ""),
            customer_id=r.customer_id,
            customer_name=customers.get(r.id),
            appointment_id=r.appointment_id,
            service_id=r.service_id,
            service_name=services.get(r.service_id) if r.service_id else None,
            assigned_staff_id=r.assigned_staff_id,
            assigned_staff_name=staff.get(r.assigned_staff_id) if r.assigned_staff_id else None,
            category_id=r.category_id,
            category_name=categories.get(r.category_id, ""),
            review_id=r.review_id,
            subject=r.subject,
            priority=r.priority,
            status=r.status,
            submitted_via=r.submitted_via,
            due_at=r.due_at,
            submitted_at=r.submitted_at,
            assigned_at=r.assigned_at,
            resolved_at=r.resolved_at,
            reopen_count=r.reopen_count,
            first_response_due_at=r.first_response_due_at,
            resolution_due_at=r.resolution_due_at,
            first_response_at=r.first_response_at,
            escalation_level=r.escalation_level,
            escalated_at=r.escalated_at,
        )
        for r in rows
    ]


def list_complaints(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    *,
    branch_id: uuid.UUID | None,
    statuses: list[str] | None,
    priority: str | None,
    category_id: uuid.UUID | None,
    assigned_staff_id: uuid.UUID | None,
    unassigned: bool,
    overdue: bool,
    q: str | None,
    date_from: date | None,
    date_to: date | None,
    limit: int,
    offset: int,
) -> Page[ComplaintRead]:
    """Row-level security narrows the rows to the branches (and, for staff, the involvement) the caller may see."""
    _require(ctx, org, Perm.COMPLAINT_READ, Perm.COMPLAINT_READ_INVOLVED)
    stmt = select(Complaint).where(Complaint.organization_id == org)
    if branch_id:
        stmt = stmt.where(Complaint.branch_id == branch_id)
    if statuses:
        stmt = stmt.where(Complaint.status.in_(statuses))
    if priority:
        stmt = stmt.where(Complaint.priority == priority)
    if category_id:
        stmt = stmt.where(Complaint.category_id == category_id)
    if assigned_staff_id:
        stmt = stmt.where(Complaint.assigned_staff_id == assigned_staff_id)
    if unassigned:
        stmt = stmt.where(Complaint.assigned_staff_id.is_(None), Complaint.status.in_(OPEN_STATES))
    if overdue:
        stmt = stmt.where(Complaint.due_at < func.now(), Complaint.status.in_(OPEN_STATES))
    if date_from:
        stmt = stmt.where(Complaint.submitted_at >= _day_start(date_from))
    if date_to:
        stmt = stmt.where(Complaint.submitted_at < _day_start(date_to) + timedelta(days=1))
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Complaint.subject.ilike(like),
                Complaint.customer_id.in_(
                    select(Customer.id).where(
                        Customer.organization_id == org, Customer.full_name.ilike(like)
                    )
                ),
            )
        )
    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = session.scalars(
        stmt.order_by(Complaint.submitted_at.desc(), Complaint.id).limit(limit).offset(offset)
    ).all()
    return Page(items=_views(session, org, list(rows)), total=total, limit=limit, offset=offset)


def summary(
    session: Session, ctx: AuthContext, org: uuid.UUID, branch_id: uuid.UUID | None
) -> ComplaintSummary:
    _require(ctx, org, Perm.COMPLAINT_READ)
    base = select(
        Complaint.status, Complaint.priority, Complaint.assigned_staff_id, Complaint.due_at
    ).where(Complaint.organization_id == org)
    if branch_id:
        base = base.where(Complaint.branch_id == branch_id)
    by_status: dict[str, int] = {}
    by_priority: dict[str, int] = {}
    unassigned = overdue = open_total = 0
    now = datetime.now(UTC)
    for status, priority, assigned, due in session.execute(base).all():
        by_status[status] = by_status.get(status, 0) + 1
        if status in OPEN_STATES:
            open_total += 1
            by_priority[priority] = by_priority.get(priority, 0) + 1
            unassigned += assigned is None
            overdue += due is not None and due < now
    return ComplaintSummary(
        by_status=by_status,
        by_priority=by_priority,
        open_total=open_total,
        unassigned=unassigned,
        overdue=overdue,
    )


def get_complaint(
    session: Session, ctx: AuthContext, org: uuid.UUID, complaint_id: uuid.UUID
) -> ComplaintDetail:
    _require(ctx, org, Perm.COMPLAINT_READ, Perm.COMPLAINT_READ_INVOLVED)
    row = _get(session, org, complaint_id)
    base = _views(session, org, [row])[0]
    messages = (
        session.scalars(  # row-level security removes the internal notes the caller may not read
            select(ComplaintMessage)
            .where(ComplaintMessage.organization_id == org, ComplaintMessage.complaint_id == row.id)
            .order_by(ComplaintMessage.created_at, ComplaintMessage.id)
        ).all()
    )
    history = session.scalars(
        select(ComplaintStatusHistory)
        .where(
            ComplaintStatusHistory.organization_id == org,
            ComplaintStatusHistory.complaint_id == row.id,
        )
        .order_by(ComplaintStatusHistory.created_at, ComplaintStatusHistory.id)
    ).all()
    names = common.profile_names(
        session, [m.author_profile_id for m in messages] + [h.actor for h in history]
    )
    return ComplaintDetail(
        **base.model_dump(),
        description=row.description,
        resolution_notes=row.resolution_notes,
        messages=[
            ComplaintMessageRead(
                id=m.id,
                visibility=m.visibility,
                author_role=m.author_role,
                author_name=names.get(m.author_profile_id),
                mine=m.author_profile_id == ctx.profile_id,
                body=m.body,
                created_at=m.created_at,
            )
            for m in messages
        ],
        history=[
            ComplaintHistoryRead(
                from_status=h.from_status,
                to_status=h.to_status,
                actor_name=names.get(h.actor) if h.actor else None,
                reason=h.reason,
                created_at=h.created_at,
            )
            for h in history
        ],
        can_manage=ctx.has_permission(Perm.COMPLAINT_MANAGE, org, row.branch_id),
        can_resolve=ctx.has_permission(Perm.COMPLAINT_RESOLVE, org, row.branch_id),
        can_note=ctx.has_permission(Perm.COMPLAINT_NOTE, org, row.branch_id),
    )


def log_complaint(
    session: Session, ctx: AuthContext, org: uuid.UUID, data: ComplaintLog
) -> ComplaintDetail:
    """Front desk or a manager records a complaint for a customer who is not signed in (submitted_via = 'staff')."""
    _require_at(ctx, org, data.branch_id, Perm.COMPLAINT_LOG)
    if not common.customer_exists(session, org, data.customer_id):
        raise NotFoundError("Customer not found.")
    complaint = Complaint(
        id=uuid.uuid4(),
        organization_id=org,
        branch_id=data.branch_id,
        customer_id=data.customer_id,
        appointment_id=data.appointment_id,
        service_id=data.service_id,
        review_id=data.review_id,
        category_id=data.category_id,
        subject=data.subject,
        description=data.description,
        priority=data.priority,
        status="SUBMITTED",
        submitted_via="staff",
        created_by=ctx.profile_id,
    )
    session.add(complaint)
    flush(session)
    audit(
        session,
        ctx,
        org,
        "complaint.submitted",
        "complaint",
        complaint.id,
        data.branch_id,
        via="staff",
    )
    notify(
        session,
        actor=ctx.profile_id,
        org=org,
        branch_id=data.branch_id,
        recipients=NotificationRepository(session).recipients(
            org, data.branch_id, Perm.COMPLAINT_MANAGE
        ),
        kind=Kind.COMPLAINT_SUBMITTED,
        title="A complaint was logged for a customer",
        resource_type="complaint",
        resource_id=complaint.id,
    )
    return get_complaint(session, ctx, org, complaint.id)


def update_complaint(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    complaint_id: uuid.UUID,
    data: ComplaintUpdate,
) -> ComplaintDetail:
    row = _get(session, org, complaint_id)
    _require_at(ctx, org, row.branch_id, Perm.COMPLAINT_MANAGE)
    if row.status == "CLOSED":
        raise ConflictError("A closed complaint cannot be changed.")
    changed: list[str] = []
    if data.priority is not None and data.priority != row.priority:
        row.priority = data.priority
        changed.append("priority")
    if data.clear_due_at:
        row.due_at = None
        changed.append("due_at")
    elif data.due_at is not None and data.due_at != row.due_at:
        row.due_at = data.due_at
        changed.append("due_at")
    if data.category_id is not None and data.category_id != row.category_id:
        row.category_id = data.category_id
        changed.append("category")
    if changed:
        flush(session)
        audit(
            session,
            ctx,
            org,
            "complaint.updated",
            "complaint",
            row.id,
            row.branch_id,
            fields=changed,
        )
    return get_complaint(session, ctx, org, row.id)


def _notify_customer(
    session: Session, ctx: AuthContext, org: uuid.UUID, row: Complaint, kind: str, title: str
) -> None:
    login = common.customer_profile_id(session, org, row.customer_id)
    notify(
        session,
        actor=ctx.profile_id,
        org=org,
        branch_id=row.branch_id,
        recipients=[login],
        kind=kind,
        title=title,
        resource_type="complaint",
        resource_id=row.id,
    )


def assign_complaint(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    complaint_id: uuid.UUID,
    data: ComplaintAssign,
) -> ComplaintDetail:
    row = _get(session, org, complaint_id)
    _require_at(ctx, org, row.branch_id, Perm.COMPLAINT_MANAGE)
    if row.status in ("RESOLVED", "REJECTED", "CLOSED"):
        raise ConflictError("This complaint can no longer be assigned. Reopen it first.")
    was = row.status
    set_reason(session, data.note or "Assigned")
    row.assigned_staff_id = data.staff_id
    if row.status in ("SUBMITTED", "UNDER_REVIEW", "REOPENED"):
        row.status = "ASSIGNED"
    flush(session)
    audit(
        session,
        ctx,
        org,
        "complaint.assigned",
        "complaint",
        row.id,
        row.branch_id,
        staff_id=data.staff_id,
        from_status=was,
        to_status=row.status,
    )
    notify(
        session,
        actor=ctx.profile_id,
        org=org,
        branch_id=row.branch_id,
        recipients=[common.staff_profile_id(session, org, data.staff_id)],
        kind=Kind.COMPLAINT_ASSIGNED,
        title="A complaint was assigned to you",
        resource_type="complaint",
        resource_id=row.id,
    )
    if row.status != was:
        _notify_customer(
            session, ctx, org, row, Kind.COMPLAINT_STATUS, "Your complaint is being handled"
        )
    return get_complaint(session, ctx, org, row.id)


def change_status(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    complaint_id: uuid.UUID,
    data: ComplaintStatusChange,
) -> ComplaintDetail:
    row = _get(session, org, complaint_id)
    target = data.to_status
    if target == row.status:
        raise ConflictError("The complaint already has that status.")
    if target in ("RESOLVED", "REJECTED"):
        _require_at(ctx, org, row.branch_id, Perm.COMPLAINT_RESOLVE)
        if not data.resolution_notes:
            raise UnprocessableError("Write the resolution or the reason for rejecting it.")
    else:
        _require_at(ctx, org, row.branch_id, Perm.COMPLAINT_MANAGE)
        if data.resolution_notes:
            raise UnprocessableError("Resolution notes belong only to resolving or rejecting.")
    if target == "WAITING_FOR_CUSTOMER" and not data.reason:
        raise UnprocessableError("Say what information you need from the customer.")
    was = row.status
    set_reason(session, data.reason)
    row.status = target
    if data.resolution_notes:
        row.resolution_notes = data.resolution_notes
    flush(session)
    action = "complaint.reopened" if target == "REOPENED" else "complaint.status_changed"
    audit(
        session,
        ctx,
        org,
        action,
        "complaint",
        row.id,
        row.branch_id,
        from_status=was,
        to_status=target,
        by="staff",
    )
    if target == "WAITING_FOR_CUSTOMER":
        # The reason is the question for the customer: it is shown to them as a customer-visible message.
        session.add(
            ComplaintMessage(
                id=uuid.uuid4(),
                organization_id=org,
                branch_id=row.branch_id,
                complaint_id=row.id,
                visibility="customer",
                author_role="staff",
                author_profile_id=ctx.profile_id,
                body=data.reason or "",
            )
        )
        flush(session)
        _notify_customer(
            session, ctx, org, row, Kind.COMPLAINT_INFO_REQUESTED, "We need more information"
        )
    elif target == "RESOLVED":
        _notify_customer(
            session, ctx, org, row, Kind.COMPLAINT_RESOLVED, "Your complaint was resolved"
        )
    else:
        _notify_customer(
            session, ctx, org, row, Kind.COMPLAINT_STATUS, "Your complaint was updated"
        )
    return get_complaint(session, ctx, org, row.id)


def add_message(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    complaint_id: uuid.UUID,
    data: ManagementMessageCreate,
) -> ComplaintMessageRead:
    row = _get(session, org, complaint_id)
    if data.visibility == "customer":
        _require_at(ctx, org, row.branch_id, Perm.COMPLAINT_MANAGE)
    else:
        _require_at(ctx, org, row.branch_id, Perm.COMPLAINT_MANAGE, Perm.COMPLAINT_NOTE)
    if row.status == "CLOSED":
        raise ConflictError("A closed complaint cannot receive messages.")
    message = ComplaintMessage(
        id=uuid.uuid4(),
        organization_id=org,
        branch_id=row.branch_id,
        complaint_id=row.id,
        visibility=data.visibility,
        author_role="staff",
        author_profile_id=ctx.profile_id,
        body=data.body,
    )
    session.add(message)
    if data.visibility == "customer" and row.first_response_at is None:
        row.first_response_at = datetime.now(
            UTC
        )  # the first answer the customer can read stops that clock
    flush(session)
    audit(
        session,
        ctx,
        org,
        "complaint.message_added",
        "complaint",
        row.id,
        row.branch_id,
        visibility=data.visibility,
    )
    if data.visibility == "customer":
        _notify_customer(
            session, ctx, org, row, Kind.COMPLAINT_MESSAGE, "You have a reply about your complaint"
        )
    return ComplaintMessageRead(
        id=message.id,
        visibility=data.visibility,
        author_role="staff",
        author_name=ctx.full_name,
        mine=True,
        body=message.body,
        created_at=message.created_at,
    )
