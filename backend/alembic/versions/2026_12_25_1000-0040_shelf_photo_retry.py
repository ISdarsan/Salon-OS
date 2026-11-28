"""Allow a person with inventory adjustment rights to retry a failed shelf photo."""

from alembic import op

revision = "0040_shelf_photo_retry"
down_revision = "0039_payroll_period_integrity"
branch_labels = None
depends_on = None

APP_ROLE = "salonos_app"
HP = "salonos_private.has_permission"


def upgrade() -> None:
    op.execute(
        f"""
        GRANT UPDATE (status, reject_reason, error_code, processed_at, quality, model_version)
        ON salonos.shelf_photos TO {APP_ROLE}
        """
    )
    op.execute(
        f"""
        CREATE POLICY shelf_photos_update ON salonos.shelf_photos FOR UPDATE TO {APP_ROLE}
        USING ({HP}(organization_id, branch_id, 'inventory.adjust'))
        WITH CHECK ({HP}(organization_id, branch_id, 'inventory.adjust'))
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY shelf_photos_update ON salonos.shelf_photos")
    op.execute(
        f"""
        REVOKE UPDATE (status, reject_reason, error_code, processed_at, quality, model_version)
        ON salonos.shelf_photos FROM {APP_ROLE}
        """
    )
