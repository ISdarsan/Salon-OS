import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models import UserProfile


class ProfileRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_auth_user_id(self, auth_user_id: uuid.UUID) -> UserProfile | None:
        return self._session.scalars(
            select(UserProfile).where(UserProfile.auth_user_id == auth_user_id)
        ).first()

    def insert_if_absent(
        self,
        *,
        auth_user_id: uuid.UUID,
        full_name: str | None,
        email: str | None,
        phone: str | None,
    ) -> UserProfile | None:
        """Insert a profile; returns None if one already exists (e.g. created by a concurrent request)."""
        statement = (
            pg_insert(UserProfile)
            .values(auth_user_id=auth_user_id, full_name=full_name, email=email, phone=phone)
            .on_conflict_do_nothing(index_elements=[UserProfile.auth_user_id])
            .returning(UserProfile)
        )
        return self._session.scalars(statement).first()
