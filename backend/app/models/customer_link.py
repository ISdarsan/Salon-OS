import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, ForeignKeyConstraint, Index, PrimaryKeyConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import APP_SCHEMA, Base


class CustomerBranchLink(Base):
    """An explicit, audited association of an existing customer with a branch (after an exact lookup), so the branch's
    managers can see and serve a customer who first visited another branch. Branch-limited directory rule D-07."""

    __tablename__ = "customer_branch_links"
    __table_args__ = (
        PrimaryKeyConstraint("customer_id", "branch_id", name="pk_customer_branch_links"),
        ForeignKeyConstraint(
            ["organization_id", "branch_id"],
            [f"{APP_SCHEMA}.branches.organization_id", f"{APP_SCHEMA}.branches.id"],
            name="fk_customer_branch_links_org_branch_branches",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["organization_id", "customer_id"],
            [f"{APP_SCHEMA}.customers.organization_id", f"{APP_SCHEMA}.customers.id"],
            name="fk_customer_branch_links_org_customer_composite",
            ondelete="RESTRICT",
        ),
        Index("ix_customer_branch_links_branch", "organization_id", "branch_id"),
    )

    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            f"{APP_SCHEMA}.customers.id",
            name="fk_customer_branch_links_org_customer_customers",
            ondelete="RESTRICT",
        ),
    )
    branch_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            f"{APP_SCHEMA}.user_profiles.id",
            name="fk_customer_branch_links_created_by_user_profiles",
            ondelete="RESTRICT",
        ),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
