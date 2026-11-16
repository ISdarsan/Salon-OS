import uuid
from collections import defaultdict
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Product, ProductGroup, ProductGroupMember, ServiceProductMapping


class ProductRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get_product(self, org: uuid.UUID, product_id: uuid.UUID) -> Product | None:
        return self._session.scalars(
            select(Product).where(Product.organization_id == org, Product.id == product_id)
        ).first()

    def products_by_ids(self, org: uuid.UUID, ids: list[uuid.UUID]) -> list[Product]:
        if not ids:
            return []
        return list(
            self._session.scalars(
                select(Product).where(Product.organization_id == org, Product.id.in_(ids))
            )
        )

    def list_products(
        self,
        org: uuid.UUID,
        *,
        kind: str | None,
        status: str | None,
        query: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[Product], int]:
        base = select(Product).where(Product.organization_id == org)
        if kind:
            base = base.where(Product.kind == kind)
        if status:
            base = base.where(Product.status == status)
        if query:
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            like = f"%{escaped}%"
            base = base.where(
                Product.name.ilike(like, escape="\\") | Product.brand.ilike(like, escape="\\")
            )
        total = self._session.scalar(select(func.count()).select_from(base.subquery())) or 0
        items = self._session.scalars(
            base.order_by(Product.brand, Product.name, Product.id).limit(limit).offset(offset)
        )
        return list(items), total

    def get_group(self, org: uuid.UUID, group_id: uuid.UUID) -> ProductGroup | None:
        return self._session.scalars(
            select(ProductGroup).where(
                ProductGroup.organization_id == org, ProductGroup.id == group_id
            )
        ).first()

    def list_groups(self, org: uuid.UUID) -> list[ProductGroup]:
        return list(
            self._session.scalars(
                select(ProductGroup)
                .where(ProductGroup.organization_id == org)
                .order_by(ProductGroup.name)
            )
        )

    def members(self, group_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[uuid.UUID]]:
        grouped: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
        if not group_ids:
            return grouped
        rows = self._session.scalars(
            select(ProductGroupMember).where(
                ProductGroupMember.group_id.in_(group_ids), ProductGroupMember.is_active
            )
        )
        for row in rows:
            grouped[row.group_id].append(row.product_id)
        return grouped

    def all_members(self, group_id: uuid.UUID) -> list[ProductGroupMember]:
        return list(
            self._session.scalars(
                select(ProductGroupMember).where(ProductGroupMember.group_id == group_id)
            )
        )

    def product_is_referenced(self, product_id: uuid.UUID) -> bool:
        used = self._session.scalar(
            select(func.count())
            .select_from(ServiceProductMapping)
            .where(
                ServiceProductMapping.product_id == product_id,
                ServiceProductMapping.status != "archived",
            )
        )
        member = self._session.scalar(
            select(func.count())
            .select_from(ProductGroupMember)
            .where(ProductGroupMember.product_id == product_id, ProductGroupMember.is_active)
        )
        return bool(used or member)


class MappingRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, org: uuid.UUID, mapping_id: uuid.UUID) -> ServiceProductMapping | None:
        return self._session.scalars(
            select(ServiceProductMapping).where(
                ServiceProductMapping.organization_id == org, ServiceProductMapping.id == mapping_id
            )
        ).first()

    def search(
        self,
        org: uuid.UUID,
        *,
        service_id: uuid.UUID | None,
        branch_id: uuid.UUID | None,
        scope: str,
        status: str | None,
        product_id: uuid.UUID | None,
        group_id: uuid.UUID | None,
        limit: int,
        offset: int,
    ) -> tuple[list[ServiceProductMapping], int]:
        model = ServiceProductMapping
        base = select(model).where(model.organization_id == org)
        if service_id:
            base = base.where(model.service_id == service_id)
        if branch_id:
            base = base.where(model.branch_id == branch_id)
        if scope == "default":
            base = base.where(model.branch_id.is_(None))
        elif scope == "branch":
            base = base.where(model.branch_id.is_not(None))
        if status:
            base = base.where(model.status == status)
        if product_id:
            base = base.where(model.product_id == product_id)
        if group_id:
            base = base.where(model.product_group_id == group_id)
        total = self._session.scalar(select(func.count()).select_from(base.subquery())) or 0
        items = self._session.scalars(
            base.order_by(model.service_id, model.effective_from.desc(), model.id)
            .limit(limit)
            .offset(offset)
        )
        return list(items), total

    def for_service(self, org: uuid.UUID, service_id: uuid.UUID) -> list[ServiceProductMapping]:
        model = ServiceProductMapping
        return list(
            self._session.scalars(
                select(model).where(
                    model.organization_id == org,
                    model.service_id == service_id,
                    model.status == "active",
                )
            )
        )

    def overlapping_active(self, line: ServiceProductMapping) -> list[ServiceProductMapping]:
        model = ServiceProductMapping
        statement = select(model).where(
            model.organization_id == line.organization_id,
            model.service_id == line.service_id,
            model.status == "active",
            model.id != line.id,
            (
                model.branch_id.is_(None)
                if line.branch_id is None
                else model.branch_id == line.branch_id
            ),
            (
                model.variant_id.is_(None)
                if line.variant_id is None
                else model.variant_id == line.variant_id
            ),
            (
                model.product_id.is_(None)
                if line.product_id is None
                else model.product_id == line.product_id
            ),
            (
                model.product_group_id.is_(None)
                if line.product_group_id is None
                else model.product_group_id == line.product_group_id
            ),
        )
        far = date.max
        return [
            other
            for other in self._session.scalars(statement)
            if other.effective_from <= (line.effective_to or far)
            and line.effective_from <= (other.effective_to or far)
        ]
