"""C4 fixes, item 6: a customer message about a scenario case is queued only for an APPROVED agent proposal.

Before, `queue_complaint_followup` and `queue_booking_staff_change` checked only a branch right (and took a free text key),
so anyone holding that right could call them directly. Now:

* both functions take the proposal id instead of a key: the proposal must be approved, in the same organization, of the
  right action, and must name this very complaint / appointment. The idempotency key is derived from the proposal id, so
  one proposal queues at most one message.
* `proposal_approved_for(...)` is the one check. A BEFORE INSERT trigger on `notification_outbox` applies it as a backstop
  to the three agent-driven kinds (`complaint_followup`, `booking_staff_changed`, `winback_offer`) whenever a signed-in person
  (not the system worker) inserts the row, whichever function wrote it.

The executor is the only caller; it also checks the approval's age (a setting the database does not know).

Revision ID: 0037_queue_needs_proposal
Revises: 0036_reorder_limit
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0037_queue_needs_proposal"
down_revision: str | None = "0036_reorder_limit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRIV = "salonos_private"
APP_ROLE = "salonos_app"


def _x(sql: str) -> None:
    op.execute(sql)


def upgrade() -> None:
    _x(f"""
        CREATE FUNCTION {PRIV}.proposal_approved_for(
            p_org uuid, p_proposal uuid, p_action text, p_ref_key text, p_ref_value text) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT EXISTS (
                SELECT 1 FROM salonos.agent_proposals p
                 WHERE p.id = p_proposal AND p.organization_id = p_org AND p.status = 'approved'
                   AND p.action_key = p_action
                   AND (p.payload ->> p_ref_key = p_ref_value
                        OR (jsonb_typeof(p.payload -> p_ref_key) = 'array'
                            AND (p.payload -> p_ref_key) ? p_ref_value)))
        $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.proposal_approved_for(uuid, uuid, text, text, text) FROM PUBLIC")
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.proposal_approved_for(uuid, uuid, text, text, text) TO {APP_ROLE}")

    _x(f"DROP FUNCTION {PRIV}.queue_complaint_followup(uuid, text)")
    _x(f"""
        CREATE FUNCTION {PRIV}.queue_complaint_followup(p_complaint uuid, p_proposal uuid) RETURNS text
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE c record; v_phone text;
        BEGIN
            SELECT k.organization_id, k.branch_id, k.customer_id, k.status INTO c
              FROM salonos.complaints k WHERE k.id = p_complaint;
            IF NOT FOUND OR NOT {PRIV}.has_permission(c.organization_id, c.branch_id, 'complaint.manage') THEN
                RETURN 'not_found';
            END IF;
            IF NOT {PRIV}.proposal_approved_for(c.organization_id, p_proposal, 'cx.complaint_followup',
                                                'complaint_id', p_complaint::text) THEN
                RETURN 'no_approved_proposal';
            END IF;
            IF c.status NOT IN ('SUBMITTED','UNDER_REVIEW','ASSIGNED','IN_PROGRESS','REOPENED') THEN RETURN 'closed'; END IF;
            SELECT cu.phone_e164 INTO v_phone FROM salonos.customers cu
             WHERE cu.organization_id = c.organization_id AND cu.id = c.customer_id AND cu.status = 'active';
            IF v_phone IS NULL THEN RETURN 'no_phone'; END IF;
            INSERT INTO salonos.notification_outbox
                (organization_id, kind, category, template, customer_id, recipient_phone, payload, idempotency_key)
            VALUES (c.organization_id, 'complaint_followup', 'transactional', 'complaint_followup', c.customer_id, v_phone,
                    jsonb_build_object('complaint_id', p_complaint), 'complaint_followup:' || p_proposal::text)
            ON CONFLICT (organization_id, idempotency_key) WHERE idempotency_key IS NOT NULL DO NOTHING;
            RETURN 'queued';
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.queue_complaint_followup(uuid, uuid) FROM PUBLIC")
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.queue_complaint_followup(uuid, uuid) TO {APP_ROLE}")

    _x(f"DROP FUNCTION {PRIV}.queue_booking_staff_change(uuid, text)")
    _x(f"""
        CREATE FUNCTION {PRIV}.queue_booking_staff_change(p_appointment uuid, p_proposal uuid) RETURNS text
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE a record; v_phone text;
        BEGIN
            SELECT x.organization_id, x.branch_id, x.customer_id INTO a FROM salonos.appointments x WHERE x.id = p_appointment;
            IF NOT FOUND OR NOT {PRIV}.has_permission(a.organization_id, a.branch_id, 'appointment.assign') THEN
                RETURN 'not_found';
            END IF;
            IF NOT {PRIV}.proposal_approved_for(a.organization_id, p_proposal, 'scheduling.reassign_booking',
                                                'appointment_id', p_appointment::text) THEN
                RETURN 'no_approved_proposal';
            END IF;
            SELECT cu.phone_e164 INTO v_phone FROM salonos.customers cu
             WHERE cu.organization_id = a.organization_id AND cu.id = a.customer_id AND cu.status = 'active';
            IF v_phone IS NULL THEN RETURN 'no_phone'; END IF;
            INSERT INTO salonos.notification_outbox
                (organization_id, appointment_id, kind, category, template, customer_id, recipient_phone, payload,
                 idempotency_key)
            VALUES (a.organization_id, p_appointment, 'booking_staff_changed', 'transactional', 'booking_staff_changed',
                    a.customer_id, v_phone, jsonb_build_object('appointment_id', p_appointment),
                    'staff_change:' || p_proposal::text)
            ON CONFLICT (organization_id, idempotency_key) WHERE idempotency_key IS NOT NULL DO NOTHING;
            RETURN 'queued';
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.queue_booking_staff_change(uuid, uuid) FROM PUBLIC")
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.queue_booking_staff_change(uuid, uuid) TO {APP_ROLE}")

    # backstop: whichever function wrote the row, a signed-in person's agent-driven message needs an approved proposal
    _x(f"""
        CREATE FUNCTION {PRIV}.guard_outbox_agent_kinds() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE v_proposal uuid; v_ok boolean := false;
        BEGIN
            IF {PRIV}.auth_user_id() IS NULL
               OR NEW.kind NOT IN ('complaint_followup', 'booking_staff_changed', 'winback_offer') THEN
                RETURN NEW;  -- the system worker, and every other kind, are not the concern of this guard
            END IF;
            BEGIN
                v_proposal := nullif(split_part(coalesce(NEW.idempotency_key, ''), ':', 2), '')::uuid;
            EXCEPTION WHEN invalid_text_representation THEN
                v_proposal := NULL;
            END;
            IF v_proposal IS NOT NULL THEN
                v_ok := CASE NEW.kind
                    WHEN 'complaint_followup' THEN {PRIV}.proposal_approved_for(
                        NEW.organization_id, v_proposal, 'cx.complaint_followup', 'complaint_id',
                        coalesce(NEW.payload ->> 'complaint_id', ''))
                    WHEN 'booking_staff_changed' THEN {PRIV}.proposal_approved_for(
                        NEW.organization_id, v_proposal, 'scheduling.reassign_booking', 'appointment_id',
                        coalesce(NEW.appointment_id::text, ''))
                    ELSE {PRIV}.proposal_approved_for(
                        NEW.organization_id, v_proposal, 'cx.winback_offer', 'customer_ids',
                        coalesce(NEW.customer_id::text, ''))
                END;
            END IF;
            IF NOT v_ok THEN
                RAISE EXCEPTION 'this message needs an approved agent proposal' USING ERRCODE = 'insufficient_privilege';
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.guard_outbox_agent_kinds() FROM PUBLIC")
    _x(f"""CREATE TRIGGER trg_outbox_agent_kinds BEFORE INSERT ON salonos.notification_outbox
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_outbox_agent_kinds()""")


def downgrade() -> None:
    _x("DROP TRIGGER trg_outbox_agent_kinds ON salonos.notification_outbox")
    _x(f"DROP FUNCTION {PRIV}.guard_outbox_agent_kinds()")
    _x(f"DROP FUNCTION {PRIV}.queue_booking_staff_change(uuid, uuid)")
    _x(f"DROP FUNCTION {PRIV}.queue_complaint_followup(uuid, uuid)")
    _x(f"DROP FUNCTION {PRIV}.proposal_approved_for(uuid, uuid, text, text, text)")
    _x(f"""
        CREATE FUNCTION {PRIV}.queue_complaint_followup(p_complaint uuid, p_key text) RETURNS text
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE c record; v_phone text;
        BEGIN
            SELECT k.organization_id, k.branch_id, k.customer_id, k.status INTO c
              FROM salonos.complaints k WHERE k.id = p_complaint;
            IF NOT FOUND OR NOT {PRIV}.has_permission(c.organization_id, c.branch_id, 'complaint.manage') THEN
                RETURN 'not_found';
            END IF;
            IF c.status NOT IN ('SUBMITTED','UNDER_REVIEW','ASSIGNED','IN_PROGRESS','REOPENED') THEN RETURN 'closed'; END IF;
            SELECT cu.phone_e164 INTO v_phone FROM salonos.customers cu
             WHERE cu.organization_id = c.organization_id AND cu.id = c.customer_id AND cu.status = 'active';
            IF v_phone IS NULL THEN RETURN 'no_phone'; END IF;
            INSERT INTO salonos.notification_outbox
                (organization_id, kind, category, template, customer_id, recipient_phone, payload, idempotency_key)
            VALUES (c.organization_id, 'complaint_followup', 'transactional', 'complaint_followup', c.customer_id, v_phone,
                    jsonb_build_object('complaint_id', p_complaint), p_key)
            ON CONFLICT (organization_id, idempotency_key) WHERE idempotency_key IS NOT NULL DO NOTHING;
            RETURN 'queued';
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.queue_complaint_followup(uuid, text) FROM PUBLIC")
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.queue_complaint_followup(uuid, text) TO {APP_ROLE}")
    _x(f"""
        CREATE FUNCTION {PRIV}.queue_booking_staff_change(p_appointment uuid, p_key text) RETURNS text
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE a record; v_phone text;
        BEGIN
            SELECT x.organization_id, x.branch_id, x.customer_id INTO a FROM salonos.appointments x WHERE x.id = p_appointment;
            IF NOT FOUND OR NOT {PRIV}.has_permission(a.organization_id, a.branch_id, 'appointment.assign') THEN
                RETURN 'not_found';
            END IF;
            SELECT cu.phone_e164 INTO v_phone FROM salonos.customers cu
             WHERE cu.organization_id = a.organization_id AND cu.id = a.customer_id AND cu.status = 'active';
            IF v_phone IS NULL THEN RETURN 'no_phone'; END IF;
            INSERT INTO salonos.notification_outbox
                (organization_id, appointment_id, kind, category, template, customer_id, recipient_phone, payload,
                 idempotency_key)
            VALUES (a.organization_id, p_appointment, 'booking_staff_changed', 'transactional', 'booking_staff_changed',
                    a.customer_id, v_phone, jsonb_build_object('appointment_id', p_appointment), p_key)
            ON CONFLICT (organization_id, idempotency_key) WHERE idempotency_key IS NOT NULL DO NOTHING;
            RETURN 'queued';
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.queue_booking_staff_change(uuid, text) FROM PUBLIC")
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.queue_booking_staff_change(uuid, text) TO {APP_ROLE}")
