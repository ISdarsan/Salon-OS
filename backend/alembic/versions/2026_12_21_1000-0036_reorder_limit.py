"""C4 fixes, item 5: a reorder limit the Admin sets; while it is unset, only the Admin approves a reorder.

`finance_settings.reorder_manager_limit` (NULL = not set). A branch Manager may approve and execute an
`inventory.reorder_review` proposal only when the Admin has set a limit and the order value (quantity x unit cost) is not
above it. No default is invented: the business has not decided the amount (recorded, D-077).

Revision ID: 0036_reorder_limit
Revises: 0035_c4_hr_separation
Create Date: 2026-12-21
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0036_reorder_limit"
down_revision: str | None = "0035_c4_hr_separation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "salonos_app"


def upgrade() -> None:
    op.execute("ALTER TABLE salonos.finance_settings ADD COLUMN reorder_manager_limit numeric(12,2)")
    op.execute(
        "ALTER TABLE salonos.finance_settings ADD CONSTRAINT ck_finance_settings_reorder_limit "
        "CHECK (reorder_manager_limit IS NULL OR reorder_manager_limit >= 0)"
    )
    op.execute(f"GRANT UPDATE (reorder_manager_limit) ON salonos.finance_settings TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("ALTER TABLE salonos.finance_settings DROP CONSTRAINT ck_finance_settings_reorder_limit")
    op.execute("ALTER TABLE salonos.finance_settings DROP COLUMN reorder_manager_limit")
