from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ForbiddenError
from app.core.security import TokenClaims
from app.repositories.memberships import MembershipRepository
from app.repositories.profiles import ProfileRepository
from app.services.audit_service import AuditAction, record_audit_event


def resolve_auth_context(session: Session, claims: TokenClaims) -> AuthContext:
    """Turn a verified token into an AuthContext.

    * Creates the application profile on first sight of a Supabase identity (profile sync).
    * Keeps the profile e-mail in step with the identity provider.
    * Loads the caller's memberships and permissions from the database.
    """
    profiles = ProfileRepository(session)
    profile = profiles.get_by_auth_user_id(claims.sub)

    if profile is None:
        profile = profiles.insert_if_absent(
            auth_user_id=claims.sub,
            full_name=claims.full_name,
            email=claims.email,
            phone=claims.phone,
        )
        if profile is None:  # lost a race with a concurrent first request
            profile = profiles.get_by_auth_user_id(claims.sub)
        else:
            record_audit_event(
                session,
                actor_user_id=profile.id,
                action=AuditAction.PROFILE_CREATED,
                resource_type="user_profile",
                resource_id=profile.id,
            )
    if profile is None:  # pragma: no cover - would indicate a policy/migration fault
        raise ForbiddenError("Your account could not be loaded.")

    if profile.status != "active":
        raise ForbiddenError("This account is not active.")

    if claims.email and profile.email != claims.email:
        profile.email = claims.email
        session.flush()

    grants = MembershipRepository(session).list_grants(profile.id)
    return AuthContext(
        profile_id=profile.id,
        auth_user_id=claims.sub,
        email=profile.email,
        full_name=profile.full_name,
        grants=tuple(grants),
    )
