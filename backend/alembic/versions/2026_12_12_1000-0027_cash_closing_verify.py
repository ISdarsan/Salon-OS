"""Daily cash closing verification (Stage 6, master prompt 3.4).

Revision ID: 0027_cash_closing_verify
Revises: 0026_usage_review
Create Date: 2026-12-12

* A closing with a difference between expected and counted cash must carry a reason. The CHECK is NOT VALID so rows
  recorded earlier stay untouched; every new row is checked.
* New permission `cash.verify` (Admin, Accountant): the Accountant verifies a branch day's closing.
* `cash_closing_checks`: append-only, one row per closing, forced RLS. A trigger refuses a verifier who
  recorded the closing themself (nobody checks their own count) and a closing that a newer count has replaced.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0027_cash_closing_verify"
down_revision: str | None = "0026_usage_review"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRIV = "salonos_private"
APP_ROLE = "salonos_app"
TABLE = "cash_closing_checks"


def _x(sql: str) -> None:
    op.execute(sql)


def upgrade() -> None:
    _x("""
        ALTER TABLE salonos.cash_reconciliations
            ADD CONSTRAINT ck_cash_reconciliations_reason
            CHECK (variance = 0 OR (note IS NOT NULL AND length(btrim(note)) > 0)) NOT VALID
    """)
    _x("INSERT INTO salonos.permissions (key, description) VALUES ('cash.verify', 'Verify the daily cash closing of a branch')")
    for role in ("owner", "accountant"):
        _x(f"""INSERT INTO salonos.role_permissions (role_id, permission_id)
               SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p
                WHERE r.key = '{role}' AND p.key = 'cash.verify' ON CONFLICT DO NOTHING""")
    _x(f"""
        CREATE TABLE salonos.{TABLE} (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            reconciliation_id uuid NOT NULL,
            verified_by uuid NOT NULL,
            verified_at timestamptz NOT NULL DEFAULT now(),
            note text,
            CONSTRAINT pk_{TABLE} PRIMARY KEY (id),
            CONSTRAINT uq_{TABLE}_reconciliation UNIQUE (reconciliation_id),
            CONSTRAINT fk_{TABLE}_organization_id_organizations FOREIGN KEY (organization_id)
                REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_{TABLE}_org_branch_id_branches FOREIGN KEY (organization_id, branch_id)
                REFERENCES salonos.branches (organization_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_{TABLE}_reconciliation_id_cash_reconciliations FOREIGN KEY (reconciliation_id)
                REFERENCES salonos.cash_reconciliations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_{TABLE}_verified_by_user_profiles FOREIGN KEY (verified_by)
                REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT
        )
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.guard_cash_verification() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE r record;
        BEGIN
            SELECT * INTO r FROM salonos.cash_reconciliations WHERE id = NEW.reconciliation_id;
            IF NOT FOUND OR r.organization_id <> NEW.organization_id OR r.branch_id <> NEW.branch_id THEN
                RAISE EXCEPTION 'the verification does not match a closing of this branch' USING ERRCODE = '23514';
            END IF;
            IF r.recorded_by = NEW.verified_by THEN
                RAISE EXCEPTION 'a closing cannot be verified by the person who recorded it' USING ERRCODE = '23514';
            END IF;
            IF EXISTS (SELECT 1 FROM salonos.cash_reconciliations n
                        WHERE n.organization_id = r.organization_id AND n.branch_id = r.branch_id
                          AND n.business_date = r.business_date
                          AND (n.recorded_at, n.id) > (r.recorded_at, r.id)) THEN
                RAISE EXCEPTION 'a newer count replaced this closing' USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.guard_cash_verification() FROM PUBLIC")
    _x(f"""CREATE TRIGGER trg_{TABLE}_guard BEFORE INSERT ON salonos.{TABLE}
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_cash_verification()""")
    _x(f"GRANT SELECT, INSERT ON salonos.{TABLE} TO {APP_ROLE}")
    _x(f"ALTER TABLE salonos.{TABLE} ENABLE ROW LEVEL SECURITY")
    _x(f"ALTER TABLE salonos.{TABLE} FORCE ROW LEVEL SECURITY")
    hp = f"{PRIV}.has_permission"
    _x(f"""CREATE POLICY {TABLE}_select ON salonos.{TABLE} FOR SELECT TO {APP_ROLE}
           USING ({hp}(organization_id, branch_id, 'cash.reconcile') OR {hp}(organization_id, branch_id, 'cash.verify')
                  OR {hp}(organization_id, branch_id, 'report.financial'))""")
    _x(f"""CREATE POLICY {TABLE}_insert ON salonos.{TABLE} FOR INSERT TO {APP_ROLE}
           WITH CHECK (verified_by = {PRIV}.current_profile_id() AND {hp}(organization_id, branch_id, 'cash.verify'))""")


def downgrade() -> None:
    _x(f"DROP TABLE salonos.{TABLE}")
    _x(f"DROP FUNCTION {PRIV}.guard_cash_verification()")
    _x("DELETE FROM salonos.role_permissions WHERE permission_id IN (SELECT id FROM salonos.permissions WHERE key = 'cash.verify')")
    _x("DELETE FROM salonos.permissions WHERE key = 'cash.verify'")
    _x("ALTER TABLE salonos.cash_reconciliations DROP CONSTRAINT ck_cash_reconciliations_reason")
