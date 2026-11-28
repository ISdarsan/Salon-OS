"""Phase 10: reports, business intelligence and staff performance.

Revision ID: 0013_reports
Revises: 0012_complaints_reviews
Create Date: 2026-11-28

Additive only: six permissions, one narrow SECURITY DEFINER function and one settings table. Permissions are ADDED to
existing roles; nothing is removed or weakened and no membership is changed. No existing table, policy or function is
touched.

  * `own_service_counts(org, from, to)` is the ONLY SECURITY DEFINER object of this phase. It takes no staff id: it
    resolves the caller's own staff row itself and returns only (branch, service, month, count) of the caller's own
    service lines, in branches where the caller holds `report.read_own`. No amounts, no invoice or customer
    identifiers, no payroll data, no other staff. Fixed search_path, no PUBLIC access, executable by the application
    role only.
  * `report_insight_settings` holds the Owner's insight thresholds. A rule can be enabled only when both thresholds
    are set (CHECK), so an unconfigured insight is disabled. Forced RLS; `report.insights` reads, `report.configure`
    writes.
  * No index is added: measured query plans on the synthetic dataset (tests/test_reports_performance.py) showed the
    existing indexes to be sufficient (see docs/development/PHASE_10_FINAL_ACCEPTANCE_REPORT.md).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0013_reports"
down_revision: str | None = "0012_complaints_reviews"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "salonos_app"
PRIV = "salonos_private"

NEW_PERMISSIONS = [
    ("report.operations", "View appointment and customer reports of a branch"),
    ("report.staff", "View the performance reports of the staff of a branch"),
    ("report.read_own", "View your own performance report"),
    ("report.export", "Export the reports you may view as CSV or PDF"),
    ("report.insights", "View the business insights of a branch"),
    ("report.configure", "Configure the business insight thresholds"),
]
_ALL = [p[0] for p in NEW_PERMISSIONS]
ROLE_GRANTS = {
    "owner": _ALL,
    # A manager is also an employee: report.read_own is included so that a delegated manager can still grant Staff
    # (nobody can grant permissions they do not hold). It only ever shows the caller's own data.
    "branch_manager": [
        "report.operations",
        "report.staff",
        "report.read_own",
        "report.export",
        "report.insights",
    ],
    "accountant": ["report.export"],
    "staff": ["report.read_own"],
}
RULE_KEYS = [
    "revenue_decline",
    "expense_increase",
    "cancellation_increase",
    "rating_decline",
    "complaint_increase",
    "wastage_increase",
    "expiry_loss_increase",
    "staff_productivity_change",
]
FUNCTIONS = ["own_service_counts(uuid, date, date)"]


def _x(sql: str) -> None:
    op.execute(sql)


def upgrade() -> None:
    rules = ", ".join(f"'{k}'" for k in RULE_KEYS)
    _x(f"""
        CREATE TABLE salonos.report_insight_settings (
            organization_id uuid NOT NULL,
            rule_key varchar(40) NOT NULL,
            enabled boolean NOT NULL DEFAULT false,
            change_percent numeric(6,2),
            min_sample integer,
            updated_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_report_insight_settings PRIMARY KEY (organization_id, rule_key),
            CONSTRAINT ck_report_insight_settings_rule CHECK (rule_key IN ({rules})),
            CONSTRAINT ck_report_insight_settings_change CHECK (change_percent IS NULL OR change_percent > 0),
            CONSTRAINT ck_report_insight_settings_sample CHECK (min_sample IS NULL OR min_sample >= 1),
            CONSTRAINT ck_report_insight_settings_enabled
                CHECK (NOT enabled OR (change_percent IS NOT NULL AND min_sample IS NOT NULL)),
            CONSTRAINT fk_report_insight_settings_organization_id_organizations FOREIGN KEY (organization_id)
                REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_report_insight_settings_updated_by_user_profiles FOREIGN KEY (updated_by)
                REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT
        )
    """)
    _x(f"""CREATE TRIGGER trg_report_insight_settings_updated_at BEFORE UPDATE ON salonos.report_insight_settings
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.set_updated_at()""")
    _x("ALTER TABLE salonos.report_insight_settings ENABLE ROW LEVEL SECURITY")
    _x("ALTER TABLE salonos.report_insight_settings FORCE ROW LEVEL SECURITY")
    _x(f"""CREATE POLICY report_insight_settings_select ON salonos.report_insight_settings FOR SELECT TO {APP_ROLE}
           USING ({PRIV}.has_permission_anywhere(organization_id, 'report.insights'))""")
    cfg = f"{PRIV}.has_permission(organization_id, NULL, 'report.configure')"
    _x(f"""CREATE POLICY report_insight_settings_insert ON salonos.report_insight_settings FOR INSERT TO {APP_ROLE}
           WITH CHECK ({cfg} AND updated_by = {PRIV}.current_profile_id())""")
    _x(f"""CREATE POLICY report_insight_settings_update ON salonos.report_insight_settings FOR UPDATE TO {APP_ROLE}
           USING ({cfg}) WITH CHECK ({cfg} AND updated_by = {PRIV}.current_profile_id())""")
    _x(f"GRANT SELECT, INSERT ON salonos.report_insight_settings TO {APP_ROLE}")
    _x(
        f"GRANT UPDATE (enabled, change_percent, min_sample, updated_by) "
        f"ON salonos.report_insight_settings TO {APP_ROLE}"
    )

    _x(f"""
        CREATE FUNCTION {PRIV}.own_service_counts(p_org uuid, p_from date, p_to date)
        RETURNS TABLE (branch_id uuid, service_id uuid, month date, line_count bigint)
        LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = '' AS $$
        BEGIN
            IF p_from IS NULL OR p_to IS NULL OR p_to < p_from OR p_to - p_from > 800 THEN
                RAISE EXCEPTION 'invalid period' USING ERRCODE = 'check_violation';
            END IF;
            RETURN QUERY
            SELECT l.branch_id, l.service_id,
                   date_trunc('month', (i.issued_at AT TIME ZONE b.timezone))::date,
                   count(*)::bigint
              FROM salonos.invoice_lines l
              JOIN salonos.invoices i ON i.organization_id = l.organization_id AND i.id = l.invoice_id
              JOIN salonos.branches b ON b.organization_id = i.organization_id AND b.id = i.branch_id
             WHERE l.organization_id = p_org
               AND l.line_type = 'service'
               AND i.status = 'issued'
               AND b.timezone IS NOT NULL
               AND {PRIV}.is_own_staff(p_org, l.staff_id)
               AND {PRIV}.has_permission(p_org, l.branch_id, 'report.read_own')
               AND (i.issued_at AT TIME ZONE b.timezone)::date BETWEEN p_from AND p_to
             GROUP BY 1, 2, 3;
        END $$
    """)
    for fn in FUNCTIONS:
        _x(f"REVOKE ALL ON FUNCTION {PRIV}.{fn} FROM PUBLIC")
        _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.{fn} TO {APP_ROLE}")
    _x("""
        DO $$
        DECLARE r text;
        BEGIN
            FOREACH r IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                    EXECUTE format('REVOKE ALL ON salonos.report_insight_settings FROM %I', r);
                    EXECUTE format('REVOKE ALL ON ALL FUNCTIONS IN SCHEMA salonos_private FROM %I', r);
                END IF;
            END LOOP;
        END $$
    """)

    for key, description in NEW_PERMISSIONS:
        _x(f"INSERT INTO salonos.permissions (key, description) VALUES ('{key}', '{description}')")
    for role, perms in ROLE_GRANTS.items():
        for perm in perms:
            _x(f"""INSERT INTO salonos.role_permissions (role_id, permission_id)
                   SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p
                    WHERE r.key = '{role}' AND p.key = '{perm}'""")


def downgrade() -> None:
    # Refuses when the Owner has saved insight thresholds: dropping them would silently discard configuration.
    _x("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM salonos.report_insight_settings) THEN
                RAISE EXCEPTION 'downgrade refused: report insight settings exist';
            END IF;
        END $$
    """)
    for fn in FUNCTIONS:
        _x(f"DROP FUNCTION IF EXISTS {PRIV}.{fn}")
    _x("DROP TABLE IF EXISTS salonos.report_insight_settings")
    keys = ", ".join(f"'{p[0]}'" for p in NEW_PERMISSIONS)
    _x(
        "DELETE FROM salonos.role_permissions WHERE permission_id IN "
        f"(SELECT id FROM salonos.permissions WHERE key IN ({keys}))"
    )
    _x(f"DELETE FROM salonos.permissions WHERE key IN ({keys})")
