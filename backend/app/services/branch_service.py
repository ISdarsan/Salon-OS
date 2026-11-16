import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ConflictError
from app.models import Branch
from app.repositories.branches import BranchRepository
from app.schemas.branch import BranchCreate
from app.services.audit_service import AuditAction, record_audit_event


def list_branches(
    session: Session, organization_id: uuid.UUID, *, limit: int, offset: int
) -> tuple[list[Branch], int]:
    return BranchRepository(session).list_page(organization_id, limit=limit, offset=offset)


def create_branch(
    session: Session, ctx: AuthContext, organization_id: uuid.UUID, data: BranchCreate
) -> Branch:
    try:
        # SAVEPOINT: a unique violation must not abort the whole request transaction.
        with session.begin_nested():
            branch = BranchRepository(session).create(
                organization_id=organization_id,
                name=data.name,
                branch_code=data.branch_code,
                address=data.address,
                city=data.city,
                state=data.state,
                country=data.country,
            )
    except IntegrityError as exc:
        raise ConflictError("A branch with this code already exists in the organization.") from exc

    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action=AuditAction.BRANCH_CREATED,
        resource_type="branch",
        resource_id=branch.id,
        organization_id=organization_id,
        branch_id=branch.id,
        metadata={"branch_code": branch.branch_code, "name": branch.name},
    )
    return branch
