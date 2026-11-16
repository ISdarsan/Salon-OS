import uuid
from collections import defaultdict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import StaffBranchAssignment, StaffDesignation, StaffMember, StaffServiceSkill


class StaffRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def list_designations(self, organization_id: uuid.UUID) -> list[StaffDesignation]:
        return list(
            self._session.scalars(
                select(StaffDesignation)
                .where(StaffDesignation.organization_id == organization_id)
                .order_by(StaffDesignation.sort_order, StaffDesignation.name)
            )
        )

    def get_designation(
        self, organization_id: uuid.UUID, designation_id: uuid.UUID
    ) -> StaffDesignation | None:
        return self._session.scalars(
            select(StaffDesignation).where(
                StaffDesignation.organization_id == organization_id,
                StaffDesignation.id == designation_id,
            )
        ).first()

    def get_staff(self, organization_id: uuid.UUID, staff_id: uuid.UUID) -> StaffMember | None:
        return self._session.scalars(
            select(StaffMember).where(
                StaffMember.organization_id == organization_id, StaffMember.id == staff_id
            )
        ).first()

    def list_staff(
        self,
        organization_id: uuid.UUID,
        *,
        branch_id: uuid.UUID | None,
        status: str | None,
        designation_id: uuid.UUID | None,
        query: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[StaffMember], int]:
        base = select(StaffMember).where(StaffMember.organization_id == organization_id)
        if branch_id is not None:
            assigned = select(StaffBranchAssignment.staff_id).where(
                StaffBranchAssignment.branch_id == branch_id,
                StaffBranchAssignment.status == "active",
            )
            base = base.where(StaffMember.id.in_(assigned))
        if status is not None:
            base = base.where(StaffMember.status == status)
        if designation_id is not None:
            base = base.where(StaffMember.designation_id == designation_id)
        if query:
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            base = base.where(StaffMember.full_name.ilike(f"%{escaped}%", escape="\\"))
        total = self._session.scalar(select(func.count()).select_from(base.subquery())) or 0
        items = self._session.scalars(
            base.order_by(StaffMember.full_name, StaffMember.id).limit(limit).offset(offset)
        )
        return list(items), total

    def assignments(
        self, staff_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, list[StaffBranchAssignment]]:
        grouped: dict[uuid.UUID, list[StaffBranchAssignment]] = defaultdict(list)
        if not staff_ids:
            return grouped
        rows = self._session.scalars(
            select(StaffBranchAssignment).where(
                StaffBranchAssignment.staff_id.in_(staff_ids),
                StaffBranchAssignment.status == "active",
            )
        )
        for row in rows:
            grouped[row.staff_id].append(row)
        return grouped

    def all_assignments(self, staff_id: uuid.UUID) -> list[StaffBranchAssignment]:
        return list(
            self._session.scalars(
                select(StaffBranchAssignment).where(StaffBranchAssignment.staff_id == staff_id)
            )
        )

    def skills(self, staff_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[uuid.UUID]]:
        grouped: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
        if not staff_ids:
            return grouped
        rows = self._session.scalars(
            select(StaffServiceSkill).where(
                StaffServiceSkill.staff_id.in_(staff_ids), StaffServiceSkill.is_active
            )
        )
        for row in rows:
            grouped[row.staff_id].append(row.service_id)
        return grouped

    def all_skills(self, staff_id: uuid.UUID) -> list[StaffServiceSkill]:
        return list(
            self._session.scalars(
                select(StaffServiceSkill).where(StaffServiceSkill.staff_id == staff_id)
            )
        )
