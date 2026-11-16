import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import BranchVariantOverride, Service, ServiceCategory, ServiceVariant


class CatalogueRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    # categories
    def list_categories(self, organization_id: uuid.UUID) -> list[ServiceCategory]:
        statement = (
            select(ServiceCategory)
            .where(ServiceCategory.organization_id == organization_id)
            .order_by(ServiceCategory.sort_order, ServiceCategory.name)
        )
        return list(self._session.scalars(statement))

    def get_category(
        self, organization_id: uuid.UUID, category_id: uuid.UUID
    ) -> ServiceCategory | None:
        return self._session.scalars(
            select(ServiceCategory).where(
                ServiceCategory.organization_id == organization_id,
                ServiceCategory.id == category_id,
            )
        ).first()

    # services
    def list_services(
        self,
        organization_id: uuid.UUID,
        *,
        category_id: uuid.UUID | None,
        status: str | None,
        audience: str | None,
        query: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[Service], int]:
        base = select(Service).where(Service.organization_id == organization_id)
        if category_id is not None:
            base = base.where(Service.category_id == category_id)
        if status is not None:
            base = base.where(Service.status == status)
        if audience is not None:
            base = base.where(Service.audience == audience)
        if query:
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            base = base.where(Service.name.ilike(f"%{escaped}%", escape="\\"))
        total = self._session.scalar(select(func.count()).select_from(base.subquery())) or 0
        items = self._session.scalars(
            base.options(selectinload(Service.variants))
            .order_by(Service.name, Service.audience, Service.id)
            .limit(limit)
            .offset(offset)
        )
        return list(items), total

    def get_service(self, organization_id: uuid.UUID, service_id: uuid.UUID) -> Service | None:
        return self._session.scalars(
            select(Service)
            .options(selectinload(Service.variants))
            .where(Service.organization_id == organization_id, Service.id == service_id)
        ).first()

    def get_variant(
        self, organization_id: uuid.UUID, variant_id: uuid.UUID
    ) -> ServiceVariant | None:
        return self._session.scalars(
            select(ServiceVariant).where(
                ServiceVariant.organization_id == organization_id, ServiceVariant.id == variant_id
            )
        ).first()

    def active_services_with_variants(self, organization_id: uuid.UUID) -> list[Service]:
        statement = (
            select(Service)
            .options(selectinload(Service.variants))
            .where(Service.organization_id == organization_id, Service.status == "active")
            .order_by(Service.name, Service.audience)
        )
        return list(self._session.scalars(statement))

    # branch overrides
    def get_override(
        self, branch_id: uuid.UUID, variant_id: uuid.UUID
    ) -> BranchVariantOverride | None:
        return self._session.scalars(
            select(BranchVariantOverride).where(
                BranchVariantOverride.branch_id == branch_id,
                BranchVariantOverride.variant_id == variant_id,
            )
        ).first()

    def overrides_for_branch(self, branch_id: uuid.UUID) -> list[BranchVariantOverride]:
        return list(
            self._session.scalars(
                select(BranchVariantOverride).where(
                    BranchVariantOverride.branch_id == branch_id,
                    BranchVariantOverride.status == "active",
                )
            )
        )
