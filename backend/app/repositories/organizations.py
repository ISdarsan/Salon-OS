from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Organization


class OrganizationRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def list_visible(self) -> list[Organization]:
        """Organizations the caller belongs to (RLS filters everything else)."""
        return list(self._session.scalars(select(Organization).order_by(Organization.name)))
