"""Branch-limited customer directory: minimal exact lookup across the organization, and explicit association."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_session, require_any_org_permission
from app.core.context import AuthContext
from app.core.permissions import Perm
from app.schemas.access import (
    CustomerAssociateRequest,
    CustomerLookupMatch,
    CustomerLookupRequest,
    CustomerLookupResult,
)
from app.services import customer_directory_service as svc

router = APIRouter(prefix="/organizations/{organization_id}", tags=["customer directory"])
Creator = Annotated[AuthContext, Depends(require_any_org_permission(Perm.APPOINTMENT_CREATE))]
DbSession = Annotated[Session, Depends(get_session)]


@router.post(
    "/customers/lookup",
    response_model=CustomerLookupResult,
    summary="Exact phone/e-mail lookup (minimal result)",
)
def lookup(
    organization_id: uuid.UUID, body: CustomerLookupRequest, ctx: Creator, session: DbSession
) -> CustomerLookupResult:
    return svc.lookup(session, ctx, organization_id, body)


@router.post(
    "/customers/{customer_id}/associate",
    response_model=CustomerLookupMatch,
    summary="Link an existing customer to a branch",
)
def associate(
    organization_id: uuid.UUID,
    customer_id: uuid.UUID,
    body: CustomerAssociateRequest,
    ctx: Creator,
    session: DbSession,
) -> CustomerLookupMatch:
    return svc.associate(session, ctx, organization_id, customer_id, body)
