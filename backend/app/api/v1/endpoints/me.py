from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_auth_context, get_scope, get_session
from app.core.context import AuthContext, Scope
from app.repositories.organizations import OrganizationRepository
from app.schemas.me import MembershipRead, MeResponse, OrganizationRead, ProfileRead, ScopeResponse

router = APIRouter(tags=["session"])


@router.get("/me", response_model=MeResponse, summary="Current user, organizations and permissions")
def get_me(
    ctx: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[Session, Depends(get_session)],
) -> MeResponse:
    organizations = OrganizationRepository(session).list_visible()
    return MeResponse(
        profile=ProfileRead(id=ctx.profile_id, full_name=ctx.full_name, email=ctx.email),
        organizations=[OrganizationRead.model_validate(org) for org in organizations],
        memberships=[
            MembershipRead(
                organization_id=grant.organization_id,
                branch_id=grant.branch_id,
                role_key=grant.role_key,
                permissions=sorted(grant.permissions),
            )
            for grant in ctx.grants
        ],
    )


@router.get(
    "/context", response_model=ScopeResponse, summary="Validate the requested organization/branch"
)
def get_context(scope: Annotated[Scope, Depends(get_scope)]) -> ScopeResponse:
    """Echo the organization/branch after server-side validation of X-Organization-Id / X-Branch-Id."""
    return ScopeResponse(organization_id=scope.organization_id, branch_id=scope.branch_id)
