"""Usage entry and review (Stage 5, master prompt 3.3 and 2.1): staff enter usage for their own appointments, managers review.

Revision ID: 0026_usage_review
Revises: 0025_public_booking
Create Date: 2026-12-11

* New permission `inventory.consume.own` (Staff): confirm the usage of a service done by the person themself. The database
  checks the ownership (`salonos_private.is_own_service_target`), not only the application.
* New permission `inventory.consume.review` (Admin, Manager; the Accountant by switch): look at usage that went over the
  tolerance and mark it reviewed.
* `service_consumptions.review_status` ('none', 'pending', 'reviewed') with who and when. A consumption whose actual
  amount went over the standard plus the tolerance (default 20 percent when the Admin set none) starts as 'pending'.
* Nothing is deleted or rewritten: existing consumptions get review_status 'none'.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0026_usage_review"
down_revision: str | None = "0025_public_booking"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRIV = "salonos_private"
APP_ROLE = "salonos_app"
NEW_PERMISSIONS = [
    ("inventory.consume.own", "Confirm the usage of the services you did yourself"),
    ("inventory.consume.review", "Review usage that went over the tolerance"),
]
GRANTS = {
    "staff": ["inventory.consume.own"],
    "owner": ["inventory.consume.own", "inventory.consume.review"],
    "branch_manager": ["inventory.consume.own", "inventory.consume.review"],
}


def _x(sql: str) -> None:
    op.execute(sql)


def _p(perm: str) -> str:
    return f"{PRIV}.has_permission(organization_id, branch_id, '{perm}')"


OWN = f"({_p('inventory.consume.own')} AND {PRIV}.is_own_consumption(organization_id, appointment_service_id))"
OWN_LINE = (
    f"({_p('inventory.consume.own')} AND EXISTS (SELECT 1 FROM salonos.service_consumptions c "
    f"WHERE c.id = service_consumption_lines.consumption_id AND c.confirmed_by = {PRIV}.current_profile_id() "
    f"AND {PRIV}.is_own_consumption(c.organization_id, c.appointment_service_id)))"
)
OWN_MOVE = (
    f"({_p('inventory.consume.own')} AND reference_type = 'service_consumption' AND EXISTS "
    f"(SELECT 1 FROM salonos.service_consumptions c WHERE c.id = stock_movements.reference_id "
    f"AND c.confirmed_by = {PRIV}.current_profile_id() "
    f"AND {PRIV}.is_own_consumption(c.organization_id, c.appointment_service_id)))"
)


def upgrade() -> None:
    for key, description in NEW_PERMISSIONS:
        _x(f"INSERT INTO salonos.permissions (key, description) VALUES ('{key}', '{description}')")
    for role, perms in GRANTS.items():
        for perm in perms:
            _x(f"""INSERT INTO salonos.role_permissions (role_id, permission_id)
                   SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p
                    WHERE r.key = '{role}' AND p.key = '{perm}' ON CONFLICT DO NOTHING""")

    _x("""
        ALTER TABLE salonos.service_consumptions
            ADD COLUMN review_status varchar(10) NOT NULL DEFAULT 'none',
            ADD COLUMN review_reason text,
            ADD COLUMN reviewed_by uuid REFERENCES salonos.user_profiles(id) ON DELETE RESTRICT,
            ADD COLUMN reviewed_at timestamptz,
            ADD COLUMN review_note text,
            ADD CONSTRAINT ck_service_consumptions_review_status CHECK (review_status IN ('none','pending','reviewed')),
            ADD CONSTRAINT ck_service_consumptions_reviewed CHECK (
                (review_status = 'reviewed') = (reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL))
    """)
    _x(f"GRANT UPDATE (review_status, reviewed_by, reviewed_at, review_note) ON salonos.service_consumptions TO {APP_ROLE}")
    _x("CREATE INDEX ix_service_consumptions_review ON salonos.service_consumptions (organization_id, branch_id) "
       "WHERE review_status = 'pending'")

    _x(f"""
        CREATE FUNCTION {PRIV}.is_own_consumption(p_org uuid, p_appointment_service uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT p_appointment_service IS NOT NULL AND EXISTS (
                SELECT 1
                  FROM salonos.appointment_services s
                  JOIN salonos.appointments a ON a.id = s.appointment_id AND a.organization_id = s.organization_id
                  JOIN salonos.staff_members sm ON sm.id = a.staff_id AND sm.organization_id = a.organization_id
                 WHERE s.id = p_appointment_service AND s.organization_id = p_org
                   AND sm.user_profile_id = {PRIV}.current_profile_id())
        $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.is_own_consumption(uuid, uuid) FROM PUBLIC")
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.is_own_consumption(uuid, uuid) TO {APP_ROLE}")

    # a person who may enter their own usage sees only what is needed to do it
    for table, op_name, using, check in (
        ("service_consumptions", "select", f"{_p('inventory.read')} OR {_p('inventory.consume')} OR {_p('inventory.report')} OR {OWN}", None),
        ("service_consumptions", "insert", None, f"confirmed_by = {PRIV}.current_profile_id() AND ({_p('inventory.consume')} OR {OWN})"),
        ("service_consumption_lines", "select", f"{_p('inventory.read')} OR {_p('inventory.consume')} OR {_p('inventory.report')} OR {OWN_LINE}", None),
        ("service_consumption_lines", "insert", None, f"{_p('inventory.consume')} OR {OWN_LINE}"),
        ("stock_movements", "select", f"{_p('inventory.read')} OR {_p('inventory.report')} OR {_p('inventory.consume')} OR {_p('inventory.transfer')} OR {OWN_MOVE}", None),
    ):
        _x(f"DROP POLICY {table}_{op_name} ON salonos.{table}")
        clause = f"FOR {op_name.upper()} TO {APP_ROLE}"
        if using:
            clause += f" USING ({using})"
        if check:
            clause += f" WITH CHECK ({check})"
        _x(f"CREATE POLICY {table}_{op_name} ON salonos.{table} {clause}")
    # ledger insert: add the own-usage case to the 'consumption' rule
    _x("DROP POLICY stock_movements_insert ON salonos.stock_movements")
    me = f"{PRIV}.current_profile_id()"
    _x(f"""CREATE POLICY stock_movements_insert ON salonos.stock_movements FOR INSERT TO {APP_ROLE} WITH CHECK (
        actor_id = {me} AND (
          (movement_type = 'inward' AND {_p('inventory.receive')})
          OR (movement_type IN ('opening','outward','wastage','damage','expiry_writeoff','adjustment')
              AND ({_p('inventory.adjust')} OR (movement_type = 'opening' AND {_p('inventory.import.approve')})))
          OR (movement_type = 'consumption' AND ({_p('inventory.consume')} OR {OWN_MOVE}))
          OR (movement_type IN ('transfer_out','transfer_in') AND {_p('inventory.transfer')})
          OR (movement_type = 'sale' AND {_p('invoice.create')})
          OR (movement_type = 'reversal' AND ({_p('inventory.adjust')} OR {_p('inventory.consume')}
              OR {_p('invoice.cancel')} OR {_p('invoice.create')}))))""")


def downgrade() -> None:
    me = f"{PRIV}.current_profile_id()"
    _x("DROP POLICY stock_movements_insert ON salonos.stock_movements")
    _x(f"""CREATE POLICY stock_movements_insert ON salonos.stock_movements FOR INSERT TO {APP_ROLE} WITH CHECK (
        actor_id = {me} AND (
          (movement_type = 'inward' AND {_p('inventory.receive')})
          OR (movement_type IN ('opening','outward','wastage','damage','expiry_writeoff','adjustment')
              AND ({_p('inventory.adjust')} OR (movement_type = 'opening' AND {_p('inventory.import.approve')})))
          OR (movement_type = 'consumption' AND {_p('inventory.consume')})
          OR (movement_type IN ('transfer_out','transfer_in') AND {_p('inventory.transfer')})
          OR (movement_type = 'sale' AND {_p('invoice.create')})
          OR (movement_type = 'reversal' AND ({_p('inventory.adjust')} OR {_p('inventory.consume')}
              OR {_p('invoice.cancel')} OR {_p('invoice.create')}))))""")
    plain = {
        ("service_consumptions", "select"): (f"{_p('inventory.read')} OR {_p('inventory.consume')} OR {_p('inventory.report')}", None),
        ("service_consumptions", "insert"): (None, f"confirmed_by = {me} AND {_p('inventory.consume')}"),
        ("service_consumption_lines", "select"): (f"{_p('inventory.read')} OR {_p('inventory.consume')} OR {_p('inventory.report')}", None),
        ("service_consumption_lines", "insert"): (None, _p("inventory.consume")),
        ("stock_movements", "select"): (f"{_p('inventory.read')} OR {_p('inventory.report')} OR {_p('inventory.consume')} OR {_p('inventory.transfer')}", None),
    }
    for (table, op_name), (using, check) in plain.items():
        _x(f"DROP POLICY {table}_{op_name} ON salonos.{table}")
        clause = f"FOR {op_name.upper()} TO {APP_ROLE}"
        if using:
            clause += f" USING ({using})"
        if check:
            clause += f" WITH CHECK ({check})"
        _x(f"CREATE POLICY {table}_{op_name} ON salonos.{table} {clause}")
    _x(f"DROP FUNCTION {PRIV}.is_own_consumption(uuid, uuid)")
    _x("DROP INDEX salonos.ix_service_consumptions_review")
    _x("""
        ALTER TABLE salonos.service_consumptions
            DROP CONSTRAINT ck_service_consumptions_reviewed,
            DROP CONSTRAINT ck_service_consumptions_review_status,
            DROP COLUMN review_note, DROP COLUMN reviewed_at, DROP COLUMN reviewed_by,
            DROP COLUMN review_reason, DROP COLUMN review_status
    """)
    _x("""DELETE FROM salonos.role_permissions WHERE permission_id IN
          (SELECT id FROM salonos.permissions WHERE key IN ('inventory.consume.own','inventory.consume.review'))""")
    _x("DELETE FROM salonos.permissions WHERE key IN ('inventory.consume.own','inventory.consume.review')")
