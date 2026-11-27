"""Stage 11 (master section 6): shelf zones, private shelf photos and the human verdict on a vision count.

* `shelf_zones`: a rectangle (fractions of the image) on a fixed reference view; each zone belongs to ONE branch and ONE
  product. The detector finds "product units" only, so a zone is what ties a count to a product.
* `shelf_photos`: metadata of a private photo (the file lives outside the web root; only a generated key is stored),
  quality verdict, status and a retention date.
* `shelf_observations` gains the evidence of a vision count (photo, zone, score, boxes) and the person's verdict.
* `record_shelf_verdict`: a person with `inventory.adjust` records how many units they really saw, once.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0033_vision"
down_revision: str | None = "0032_scenarios"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRIV = "salonos_private"
APP_ROLE = "salonos_app"


def _x(sql: str) -> None:
    op.execute(sql)


def upgrade() -> None:
    hp = f"{PRIV}.has_permission"
    _x("""
        CREATE TABLE salonos.shelf_zones (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            product_id uuid NOT NULL,
            name varchar(80) NOT NULL,
            x0 numeric(6,5) NOT NULL,
            y0 numeric(6,5) NOT NULL,
            x1 numeric(6,5) NOT NULL,
            y1 numeric(6,5) NOT NULL,
            status varchar(10) NOT NULL DEFAULT 'active',
            created_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_shelf_zones PRIMARY KEY (id),
            CONSTRAINT uq_shelf_zones_org_id UNIQUE (organization_id, id),
            CONSTRAINT ck_shelf_zones_box CHECK (x0 >= 0 AND y0 >= 0 AND x1 <= 1 AND y1 <= 1 AND x0 < x1 AND y0 < y1),
            CONSTRAINT ck_shelf_zones_status CHECK (status IN ('active','retired')),
            CONSTRAINT fk_shelf_zones_organization_id_organizations FOREIGN KEY (organization_id)
                REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_shelf_zones_org_branch_id_branches FOREIGN KEY (organization_id, branch_id)
                REFERENCES salonos.branches (organization_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_shelf_zones_org_product_id_products FOREIGN KEY (organization_id, product_id)
                REFERENCES salonos.products (organization_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_shelf_zones_created_by_user_profiles FOREIGN KEY (created_by)
                REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT
        )
    """)
    _x("CREATE UNIQUE INDEX uq_shelf_zones_active_name ON salonos.shelf_zones (organization_id, branch_id, name) WHERE status = 'active'")
    _x("""
        CREATE TABLE salonos.shelf_photos (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            storage_key varchar(80) NOT NULL,
            sha256 char(64) NOT NULL,
            width integer NOT NULL,
            height integer NOT NULL,
            byte_size integer NOT NULL,
            quality jsonb NOT NULL DEFAULT '{}'::jsonb,
            status varchar(12) NOT NULL DEFAULT 'queued',
            reject_reason varchar(40),
            error_code varchar(60),
            model_version varchar(80),
            uploaded_by uuid NOT NULL,
            uploaded_at timestamptz NOT NULL DEFAULT now(),
            processed_at timestamptz,
            retain_until timestamptz NOT NULL,
            deleted_at timestamptz,
            CONSTRAINT pk_shelf_photos PRIMARY KEY (id),
            CONSTRAINT uq_shelf_photos_org_id UNIQUE (organization_id, id),
            CONSTRAINT ck_shelf_photos_status CHECK (status IN ('queued','processing','done','rejected','failed')),
            CONSTRAINT ck_shelf_photos_size CHECK (width > 0 AND height > 0 AND byte_size > 0),
            CONSTRAINT fk_shelf_photos_organization_id_organizations FOREIGN KEY (organization_id)
                REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_shelf_photos_org_branch_id_branches FOREIGN KEY (organization_id, branch_id)
                REFERENCES salonos.branches (organization_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_shelf_photos_uploaded_by_user_profiles FOREIGN KEY (uploaded_by)
                REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT
        )
    """)
    _x("CREATE INDEX ix_shelf_photos_queue ON salonos.shelf_photos (uploaded_at) WHERE status = 'queued'")
    _x("CREATE INDEX ix_shelf_photos_retention ON salonos.shelf_photos (retain_until) WHERE deleted_at IS NULL")
    for table in ("shelf_zones", "shelf_photos"):
        _x(f"ALTER TABLE salonos.{table} ENABLE ROW LEVEL SECURITY")
        _x(f"ALTER TABLE salonos.{table} FORCE ROW LEVEL SECURITY")
        _x(f"GRANT SELECT ON salonos.{table} TO {APP_ROLE}")
        _x(f"""CREATE POLICY {table}_select ON salonos.{table} FOR SELECT TO {APP_ROLE}
               USING ({hp}(organization_id, branch_id, 'inventory.read'))""")
    _x(f"GRANT INSERT, UPDATE (status) ON salonos.shelf_zones TO {APP_ROLE}")
    _x(f"""CREATE POLICY shelf_zones_insert ON salonos.shelf_zones FOR INSERT TO {APP_ROLE}
           WITH CHECK ({hp}(organization_id, branch_id, 'inventory.adjust'))""")
    _x(f"""CREATE POLICY shelf_zones_update ON salonos.shelf_zones FOR UPDATE TO {APP_ROLE}
           USING ({hp}(organization_id, branch_id, 'inventory.adjust'))
           WITH CHECK ({hp}(organization_id, branch_id, 'inventory.adjust'))""")
    _x(f"GRANT INSERT ON salonos.shelf_photos TO {APP_ROLE}")
    _x(f"""CREATE POLICY shelf_photos_insert ON salonos.shelf_photos FOR INSERT TO {APP_ROLE}
           WITH CHECK ({hp}(organization_id, branch_id, 'inventory.adjust')
                       AND uploaded_by = {PRIV}.current_profile_id() AND status = 'queued')""")

    _x("""
        ALTER TABLE salonos.shelf_observations
            ADD COLUMN photo_id uuid,
            ADD COLUMN zone_id uuid,
            ADD COLUMN mean_score numeric(4,3),
            ADD COLUMN boxes jsonb,
            ADD COLUMN verified_units integer,
            ADD COLUMN verified_by uuid,
            ADD COLUMN verified_at timestamptz,
            ADD CONSTRAINT ck_shelf_observations_verified CHECK (verified_units IS NULL OR verified_units >= 0),
            ADD CONSTRAINT fk_shelf_observations_org_photo_id_shelf_photos FOREIGN KEY (organization_id, photo_id)
                REFERENCES salonos.shelf_photos (organization_id, id) ON DELETE RESTRICT,
            ADD CONSTRAINT fk_shelf_observations_org_zone_id_shelf_zones FOREIGN KEY (organization_id, zone_id)
                REFERENCES salonos.shelf_zones (organization_id, id) ON DELETE RESTRICT,
            ADD CONSTRAINT fk_shelf_observations_verified_by_user_profiles FOREIGN KEY (verified_by)
                REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.record_shelf_verdict(p_observation uuid, p_units integer) RETURNS text
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE o record; me uuid := {PRIV}.current_profile_id();
        BEGIN
            SELECT organization_id, branch_id, verified_at INTO o FROM salonos.shelf_observations WHERE id = p_observation FOR UPDATE;
            IF NOT FOUND OR me IS NULL OR p_units < 0
               OR NOT {PRIV}.has_permission(o.organization_id, o.branch_id, 'inventory.adjust') THEN
                RETURN 'not_found';
            END IF;
            IF o.verified_at IS NOT NULL THEN RETURN 'already_recorded'; END IF;
            UPDATE salonos.shelf_observations SET verified_units = p_units, verified_by = me, verified_at = now()
             WHERE id = p_observation;
            RETURN 'recorded';
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.record_shelf_verdict(uuid, integer) FROM PUBLIC")
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.record_shelf_verdict(uuid, integer) TO {APP_ROLE}")


def downgrade() -> None:
    _x(f"DROP FUNCTION {PRIV}.record_shelf_verdict(uuid, integer)")
    _x("""
        ALTER TABLE salonos.shelf_observations
            DROP CONSTRAINT fk_shelf_observations_verified_by_user_profiles,
            DROP CONSTRAINT fk_shelf_observations_org_zone_id_shelf_zones,
            DROP CONSTRAINT fk_shelf_observations_org_photo_id_shelf_photos,
            DROP CONSTRAINT ck_shelf_observations_verified,
            DROP COLUMN verified_at, DROP COLUMN verified_by, DROP COLUMN verified_units, DROP COLUMN boxes,
            DROP COLUMN mean_score, DROP COLUMN zone_id, DROP COLUMN photo_id
    """)
    _x("DROP TABLE salonos.shelf_photos")
    _x("DROP TABLE salonos.shelf_zones")
