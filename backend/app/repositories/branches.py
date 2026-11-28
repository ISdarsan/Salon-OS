import uuid

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models import Branch


class BranchRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def list_page(
        self, organization_id: uuid.UUID, *, limit: int, offset: int
    ) -> tuple[list[Branch], int]:
        base = select(Branch).where(Branch.organization_id == organization_id)
        total = self._session.scalar(select(func.count()).select_from(base.subquery())) or 0
        items = self._session.scalars(
            base.order_by(Branch.name, Branch.id).limit(limit).offset(offset)
        )
        return list(items), total

    def belongs_to_organization(self, organization_id: uuid.UUID, branch_id: uuid.UUID) -> bool:
        """True if the branch is part of the organization (no branch.read needed; callers verify a grant first)."""
        return bool(
            self._session.scalar(
                text("SELECT salonos_private.branch_belongs_to_org(:org, :branch)"),
                {"org": organization_id, "branch": branch_id},
            )
        )

    def get_visible(self, branch_id: uuid.UUID) -> Branch | None:
        """Fetch a branch if (and only if) RLS lets the caller see it."""
        return self._session.get(Branch, branch_id)

    def create(
        self,
        *,
        organization_id: uuid.UUID,
        name: str,
        branch_code: str,
        address: str | None,
        city: str | None,
        state: str | None,
        country: str | None,
        timezone: str | None = None,
    ) -> Branch:
        statement = (
            pg_insert(Branch)
            .values(
                organization_id=organization_id,
                name=name,
                branch_code=branch_code,
                address=address,
                city=city,
                state=state,
                country=country,
                timezone=timezone,
            )
            .returning(Branch)
        )
        return self._session.scalars(statement).one()
