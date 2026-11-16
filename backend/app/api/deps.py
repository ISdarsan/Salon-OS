"""Shared FastAPI dependencies: authentication, database session, authorization, request scope.

Dependency chain for a protected endpoint:
    bearer token -> verified claims -> RLS-enforced DB transaction -> AuthContext -> permission check
Authorization is therefore enforced twice: here (clear 403s, business rules) and in PostgreSQL
(Row Level Security), which still holds if an application-level check is ever missed.
"""

import uuid
from collections.abc import Callable, Iterator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.context import AuthContext, Scope
from app.core.errors import ForbiddenError, NotAuthenticatedError, NotFoundError
from app.core.security import JWTVerifier, TokenClaims
from app.db.session import Database, get_database
from app.repositories.branches import BranchRepository
from app.services.auth_service import resolve_auth_context

bearer_scheme = HTTPBearer(auto_error=False, description="Supabase access token (JWT)")


@lru_cache
def get_verifier() -> JWTVerifier:
    return JWTVerifier.from_settings(get_settings())


def get_claims(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    verifier: Annotated[JWTVerifier, Depends(get_verifier)],
) -> TokenClaims:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise NotAuthenticatedError()
    return verifier.verify(credentials.credentials)


def get_session(
    claims: Annotated[TokenClaims, Depends(get_claims)],
    database: Annotated[Database, Depends(get_database)],
) -> Iterator[Session]:
    """One RLS-enforced transaction per request, bound to the verified caller."""
    with database.transaction(claims.sub) as session:
        yield session


def get_auth_context(
    claims: Annotated[TokenClaims, Depends(get_claims)],
    session: Annotated[Session, Depends(get_session)],
) -> AuthContext:
    return resolve_auth_context(session, claims)


def require_org_member(
    organization_id: uuid.UUID, ctx: Annotated[AuthContext, Depends(get_auth_context)]
) -> AuthContext:
    if not ctx.is_member_of(organization_id):
        raise ForbiddenError()
    return ctx


def require_org_permission(permission: str) -> Callable[..., AuthContext]:
    """Organization-level permission: needs an organization-wide grant carrying `permission`."""

    def dependency(
        organization_id: uuid.UUID, ctx: Annotated[AuthContext, Depends(get_auth_context)]
    ) -> AuthContext:
        if not ctx.has_permission(permission, organization_id, None):
            raise ForbiddenError()
        return ctx

    return dependency


def require_any_org_permission(permission: str) -> Callable[..., AuthContext]:
    """Needs `permission` through any grant (org-wide or branch-scoped) in the organization.

    Used for list endpoints where PostgreSQL RLS then narrows the rows to the branches allowed.
    """

    def dependency(
        organization_id: uuid.UUID, ctx: Annotated[AuthContext, Depends(get_auth_context)]
    ) -> AuthContext:
        if not ctx.has_permission_anywhere_in(permission, organization_id):
            raise ForbiddenError()
        return ctx

    return dependency


def get_scope(
    ctx: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[Session, Depends(get_session)],
    x_organization_id: Annotated[uuid.UUID | None, Header()] = None,
    x_branch_id: Annotated[uuid.UUID | None, Header()] = None,
) -> Scope:
    """Validate the organization/branch the client says it is working in.

    The headers are requests, not facts: the organization must be one the caller belongs to, and the
    branch must be visible to the caller (RLS) and permitted by their grants. Anything else is a 403,
    and the response never reveals whether a branch exists.
    """
    organization_id = x_organization_id
    if x_branch_id is not None:
        branch = BranchRepository(session).get_visible(x_branch_id)
        if branch is None or (
            organization_id is not None and branch.organization_id != organization_id
        ):
            raise ForbiddenError("You cannot work in the requested branch.")
        if not ctx.has_permission("branch.read", branch.organization_id, branch.id):
            raise ForbiddenError("You cannot work in the requested branch.")
        return Scope(organization_id=branch.organization_id, branch_id=branch.id)
    if organization_id is not None:
        if not ctx.is_member_of(organization_id):
            raise ForbiddenError("You cannot work in the requested organization.")
        return Scope(organization_id=organization_id, branch_id=None)
    return Scope(organization_id=None, branch_id=None)


def require_branch_permission(permission: str) -> Callable[..., AuthContext]:
    """Branch-level permission: an organization-wide grant or a grant for exactly that branch.

    Also confirms the branch really belongs to the organization in the path (a foreign or unknown branch id
    is a 404), so a valid grant can never be used against another tenant's branch.
    """

    def dependency(
        organization_id: uuid.UUID,
        branch_id: uuid.UUID,
        ctx: Annotated[AuthContext, Depends(get_auth_context)],
        session: Annotated[Session, Depends(get_session)],
    ) -> AuthContext:
        if not ctx.has_permission(permission, organization_id, branch_id):
            raise ForbiddenError()
        if not BranchRepository(session).belongs_to_organization(organization_id, branch_id):
            raise NotFoundError()
        return ctx

    return dependency


def require_any_org_permission_of(*permissions: str) -> Callable[..., AuthContext]:
    """Needs at least one of `permissions` through any grant in the organization (RLS then narrows the rows)."""

    def dependency(
        organization_id: uuid.UUID, ctx: Annotated[AuthContext, Depends(get_auth_context)]
    ) -> AuthContext:
        if not any(ctx.has_permission_anywhere_in(p, organization_id) for p in permissions):
            raise ForbiddenError()
        return ctx

    return dependency
