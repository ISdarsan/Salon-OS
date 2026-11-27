"""Single-use review links, automatic complaints for low ratings and complaint SLA escalation (Stage 8, 3.8, F14, F15).

Revision ID: 0030_reviews_sla
Revises: 0029_expense_verification
Create Date: 2026-12-15

* `review_invites`: one signed, expiring, single-use link per completed and billed appointment. The customer needs no
  account. The link itself is HMAC-signed by the application (it carries the invite id and an expiry); the row records
  whether it was used. Staff with `review.invite` issue it; the anonymous role can only call two allow-listed functions.
* `public_review_view` / `public_review_submit` (definer, executable by `salonos_public` only): the submit locks the invite,
  rejects used, expired and unknown links alike, stores the review, marks the link used, and for a rating of 3 or below
  opens ONE complaint (unique per review, so a repeat can never open a second) and notifies the branch's complaint
  managers. The external review link is returned for every rating (no gating).
* Complaint SLA (F15): `first_response_due_at` (default 24 h) and `resolution_due_at` (default 72 h) are set by the
  database on creation and on reopening; `first_response_at` is stamped when staff first act; `escalation_level`
  (0 none, 1 first response overdue, 2 resolution overdue) and `escalated_at` are set by `escalate_overdue_complaints`,
  which also notifies the Admin (`complaint.escalation`). The clock is a parameter: only a caller without a user
  identity (the system or a worker) may pass a time later than now, so tests control the clock and people cannot.
  A complaint waiting for the customer does not escalate (the clock is the salon's, not the customer's).
* `submitted_via` may now be 'system' (the automatic complaint). The hours are settings (`feedback_settings`).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0030_reviews_sla"
down_revision: str | None = "0029_expense_verification"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRIV = "salonos_private"
APP_ROLE = "salonos_app"
PUBLIC_ROLE = "salonos_public"
OPEN = "'SUBMITTED','UNDER_REVIEW','ASSIGNED','IN_PROGRESS','REOPENED'"


def _x(sql: str) -> None:
    op.execute(sql)


def _grant_role(role: str, perm: str) -> None:
    _x(f"""INSERT INTO salonos.role_permissions (role_id, permission_id)
           SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p
            WHERE r.key = '{role}' AND p.key = '{perm}' ON CONFLICT DO NOTHING""")


def _lit(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def _swap_guard(old: str, new: str) -> None:
    """Replace one clause of the existing complaint guard (read from the database, so nothing else in it is retyped)."""
    _x(f"""
        DO $do$
        DECLARE d text;
        BEGIN
            d := pg_get_functiondef('{PRIV}.guard_complaint()'::regprocedure);
            IF position({_lit(old)} IN d) = 0 THEN
                RAISE EXCEPTION 'guard_complaint does not contain the expected clause';
            END IF;
            EXECUTE replace(d, {_lit(old)}, {_lit(new)});
        END $do$
    """)


def upgrade() -> None:
    _x("INSERT INTO salonos.permissions (key, description) VALUES ('review.invite', 'Issue a review link for a completed, billed visit')")
    _x("INSERT INTO salonos.permissions (key, description) VALUES ('complaint.escalation', 'Receive escalated, overdue complaints (Admin)')")
    for role in ("owner", "branch_manager"):
        _grant_role(role, "review.invite")
    _grant_role("owner", "complaint.escalation")

    # ---- settings
    _x("""
        ALTER TABLE salonos.feedback_settings
            ADD COLUMN complaint_first_response_hours smallint NOT NULL DEFAULT 24,
            ADD COLUMN complaint_resolution_hours smallint NOT NULL DEFAULT 72,
            ADD CONSTRAINT ck_feedback_settings_first_hours CHECK (complaint_first_response_hours BETWEEN 1 AND 720),
            ADD CONSTRAINT ck_feedback_settings_resolution_hours CHECK (
                complaint_resolution_hours BETWEEN 1 AND 2160
                AND complaint_resolution_hours >= complaint_first_response_hours)
    """)
    _x(f"GRANT UPDATE (complaint_first_response_hours, complaint_resolution_hours) ON salonos.feedback_settings TO {APP_ROLE}")

    # ---- complaints: SLA columns, one complaint per review, system origin
    _x("""
        ALTER TABLE salonos.complaints
            ADD COLUMN first_response_due_at timestamptz,
            ADD COLUMN resolution_due_at timestamptz,
            ADD COLUMN first_response_at timestamptz,
            ADD COLUMN escalation_level smallint NOT NULL DEFAULT 0,
            ADD COLUMN escalated_at timestamptz,
            ADD CONSTRAINT ck_complaints_escalation_level CHECK (escalation_level BETWEEN 0 AND 2)
    """)
    _x("ALTER TABLE salonos.complaints DROP CONSTRAINT ck_complaints_submitted_via")
    _x("ALTER TABLE salonos.complaints ADD CONSTRAINT ck_complaints_submitted_via CHECK (submitted_via IN ('customer','staff','system'))")
    _x("CREATE UNIQUE INDEX uq_complaints_review ON salonos.complaints (organization_id, review_id) WHERE review_id IS NOT NULL")
    _x("CREATE INDEX ix_complaints_sla ON salonos.complaints (organization_id, resolution_due_at) WHERE status IN (" + OPEN + ")")
    _x(f"GRANT UPDATE (first_response_at) ON salonos.complaints TO {APP_ROLE}")
    _swap_guard("NEW.submitted_via <> 'staff'", "NEW.submitted_via NOT IN ('staff', 'system')")
    _x(f"""
        CREATE FUNCTION {PRIV}.complaint_sla() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE v_first int; v_res int;
        BEGIN
            IF TG_OP = 'INSERT' OR (NEW.status = 'REOPENED' AND OLD.status <> 'REOPENED') THEN
                SELECT s.complaint_first_response_hours, s.complaint_resolution_hours INTO v_first, v_res
                  FROM salonos.feedback_settings s WHERE s.organization_id = NEW.organization_id;
                NEW.first_response_due_at := now() + make_interval(hours => coalesce(v_first, 24));
                NEW.resolution_due_at := now() + make_interval(hours => coalesce(v_res, 72));
                NEW.first_response_at := NULL;
                NEW.escalation_level := 0;
                NEW.escalated_at := NULL;
            ELSIF OLD.first_response_at IS NULL AND NEW.first_response_at IS NULL
                  AND OLD.status = 'SUBMITTED' AND NEW.status NOT IN ('SUBMITTED', 'REOPENED') THEN
                NEW.first_response_at := now();
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.complaint_sla() FROM PUBLIC")
    _x(f"""CREATE TRIGGER trg_complaints_sla BEFORE INSERT OR UPDATE ON salonos.complaints
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.complaint_sla()""")
    # existing rows: due times from their own submission, so nothing is wrongly overdue or escalated
    _x("""
        UPDATE salonos.complaints c SET
            first_response_due_at = c.submitted_at + make_interval(hours => coalesce(
                (SELECT s.complaint_first_response_hours FROM salonos.feedback_settings s WHERE s.organization_id = c.organization_id), 24)),
            resolution_due_at = c.submitted_at + make_interval(hours => coalesce(
                (SELECT s.complaint_resolution_hours FROM salonos.feedback_settings s WHERE s.organization_id = c.organization_id), 72)),
            first_response_at = CASE WHEN c.status = 'SUBMITTED' THEN NULL ELSE coalesce(c.assigned_at, c.updated_at) END
    """)

    # ---- review invites
    _x(f"""
        CREATE TABLE salonos.review_invites (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            appointment_id uuid NOT NULL,
            customer_id uuid NOT NULL,
            expires_at timestamptz NOT NULL,
            used_at timestamptz,
            review_id uuid,
            created_by uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_review_invites PRIMARY KEY (id),
            CONSTRAINT uq_review_invites_appointment UNIQUE (organization_id, appointment_id),
            CONSTRAINT ck_review_invites_used CHECK ((used_at IS NULL) = (review_id IS NULL)),
            CONSTRAINT fk_review_invites_organization_id_organizations FOREIGN KEY (organization_id)
                REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_review_invites_org_branch_id_branches FOREIGN KEY (organization_id, branch_id)
                REFERENCES salonos.branches (organization_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_review_invites_org_appointment_id_appointments FOREIGN KEY (organization_id, appointment_id)
                REFERENCES salonos.appointments (organization_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_review_invites_org_customer_id_customers FOREIGN KEY (organization_id, customer_id)
                REFERENCES salonos.customers (organization_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_review_invites_org_review_id_reviews FOREIGN KEY (organization_id, review_id)
                REFERENCES salonos.reviews (organization_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_review_invites_created_by_user_profiles FOREIGN KEY (created_by)
                REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT
        )
    """)
    _x(f"GRANT SELECT, INSERT ON salonos.review_invites TO {APP_ROLE}")
    _x(f"GRANT UPDATE (expires_at) ON salonos.review_invites TO {APP_ROLE}")
    _x("ALTER TABLE salonos.review_invites ENABLE ROW LEVEL SECURITY")
    _x("ALTER TABLE salonos.review_invites FORCE ROW LEVEL SECURITY")
    hp = f"{PRIV}.has_permission"
    me = f"{PRIV}.current_profile_id()"
    inv = f"{hp}(organization_id, branch_id, 'review.invite')"
    _x(f"""CREATE POLICY review_invites_select ON salonos.review_invites FOR SELECT TO {APP_ROLE}
           USING ({inv} OR {hp}(organization_id, branch_id, 'review.read'))""")
    _x(f"""CREATE POLICY review_invites_insert ON salonos.review_invites FOR INSERT TO {APP_ROLE}
           WITH CHECK (created_by = {me} AND used_at IS NULL AND {inv})""")
    _x(f"""CREATE POLICY review_invites_update ON salonos.review_invites FOR UPDATE TO {APP_ROLE}
           USING ({inv} AND used_at IS NULL) WITH CHECK ({inv} AND used_at IS NULL)""")
    _x(f"""
        CREATE FUNCTION {PRIV}.guard_review_invite() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF NOT EXISTS (
                    SELECT 1 FROM salonos.appointments a
                     WHERE a.organization_id = NEW.organization_id AND a.id = NEW.appointment_id
                       AND a.branch_id = NEW.branch_id AND a.customer_id = NEW.customer_id AND a.status = 'COMPLETED')
                   OR NOT EXISTS (
                    SELECT 1 FROM salonos.invoices i
                     WHERE i.organization_id = NEW.organization_id AND i.appointment_id = NEW.appointment_id
                       AND i.status = 'issued') THEN
                    RAISE EXCEPTION 'a review link is only for a completed and billed visit'
                        USING ERRCODE = 'check_violation';
                END IF;
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.guard_review_invite() FROM PUBLIC")
    _x(f"""CREATE TRIGGER trg_review_invites_guard BEFORE INSERT ON salonos.review_invites
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_review_invite()""")

    # ---- who to tell (internal: used by the definer functions below only, never by a caller)
    _x(f"""
        CREATE FUNCTION {PRIV}.notify_profiles(p_org uuid, p_branch uuid, p_permission text) RETURNS SETOF uuid
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT DISTINCT m.user_id
              FROM salonos.memberships m
              JOIN salonos.user_profiles up ON up.id = m.user_id AND up.status = 'active'
              JOIN salonos.role_permissions rp ON rp.role_id = m.role_id
              JOIN salonos.permissions p ON p.id = rp.permission_id
             WHERE m.organization_id = p_org AND m.status = 'active' AND p.key = p_permission
               AND (m.branch_id IS NULL OR m.branch_id = p_branch)
        $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.notify_profiles(uuid, uuid, text) FROM PUBLIC")

    # ---- one complaint per low-rated review, whoever submitted the review (customer account or public link)
    _x(f"""
        CREATE FUNCTION {PRIV}.auto_complaint_for_review(p_review uuid) RETURNS uuid
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            r salonos.reviews%ROWTYPE;
            v_complaint uuid;
            v_category uuid;
        BEGIN
            SELECT * INTO r FROM salonos.reviews x WHERE x.id = p_review;
            IF NOT FOUND OR r.rating > 3 THEN
                RETURN NULL;
            END IF;
            IF {PRIV}.auth_user_id() IS NOT NULL
               AND NOT ({PRIV}.is_own_customer(r.organization_id, r.customer_id)
                        OR {PRIV}.has_permission(r.organization_id, r.branch_id, 'review.read')) THEN
                RAISE EXCEPTION 'not allowed' USING ERRCODE = 'insufficient_privilege';
            END IF;
            SELECT c.id INTO v_complaint FROM salonos.complaints c
             WHERE c.organization_id = r.organization_id AND c.review_id = r.id;
            IF v_complaint IS NOT NULL THEN
                RETURN v_complaint;
            END IF;
            SELECT c.id INTO v_category FROM salonos.complaint_categories c
             WHERE c.organization_id = r.organization_id AND c.is_active
             ORDER BY (c.name = 'Customer experience') DESC, c.name LIMIT 1;
            IF v_category IS NULL THEN
                INSERT INTO salonos.complaint_categories (organization_id, name, description)
                VALUES (r.organization_id, 'Low rating follow-up', 'Opened automatically from a low rating')
                RETURNING id INTO v_category;
            END IF;
            INSERT INTO salonos.complaints (id, organization_id, branch_id, customer_id, appointment_id, review_id,
                                            category_id, subject, description, priority, status, submitted_via)
            VALUES (gen_random_uuid(), r.organization_id, r.branch_id, r.customer_id, r.appointment_id, r.id,
                    v_category, 'Low rating: ' || r.rating || ' out of 5',
                    coalesce(nullif(btrim(coalesce(r.feedback, '')), ''),
                             'The customer rated the visit ' || r.rating || ' out of 5 and wrote no comment.'),
                    'normal', 'SUBMITTED', 'system')
            ON CONFLICT (organization_id, review_id) WHERE review_id IS NOT NULL DO NOTHING
            RETURNING id INTO v_complaint;
            IF v_complaint IS NULL THEN  -- a concurrent request opened it first: still exactly one
                SELECT c.id INTO v_complaint FROM salonos.complaints c
                 WHERE c.organization_id = r.organization_id AND c.review_id = r.id;
            ELSE
                INSERT INTO salonos.notifications
                    (organization_id, branch_id, recipient_profile_id, kind, title, resource_type, resource_id)
                SELECT r.organization_id, r.branch_id, pid, 'complaint_submitted',
                       'A low rating opened a complaint', 'complaint', v_complaint
                  FROM {PRIV}.notify_profiles(r.organization_id, r.branch_id, 'complaint.manage') AS pid;
            END IF;
            RETURN v_complaint;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.auto_complaint_for_review(uuid) FROM PUBLIC")
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.auto_complaint_for_review(uuid) TO {APP_ROLE}")

    # ---- anonymous path
    _x(f"""
        CREATE FUNCTION {PRIV}.public_review_view(p_invite uuid)
        RETURNS TABLE (branch_name text, services text[], stylist_name text, visit_date date, expires_at timestamptz,
                       usable boolean, review_url text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT b.name::text,
                   ARRAY(SELECT sv.name::text FROM salonos.appointment_services x
                           JOIN salonos.services sv ON sv.id = x.service_id
                          WHERE x.appointment_id = a.id ORDER BY x.sort_order),
                   coalesce(nullif(s.display_name, ''), split_part(s.full_name, ' ', 1))::text,
                   (a.starts_at AT TIME ZONE b.timezone)::date,
                   i.expires_at,
                   i.used_at IS NULL AND i.expires_at > now(),
                   coalesce(
                       (SELECT fb.public_review_url FROM salonos.feedback_branch_settings fb
                         WHERE fb.organization_id = i.organization_id AND fb.branch_id = i.branch_id),
                       (SELECT fs.public_review_url FROM salonos.feedback_settings fs
                         WHERE fs.organization_id = i.organization_id))::text
              FROM salonos.review_invites i
              JOIN salonos.appointments a ON a.organization_id = i.organization_id AND a.id = i.appointment_id
              JOIN salonos.branches b ON b.organization_id = i.organization_id AND b.id = i.branch_id
              LEFT JOIN salonos.staff_members s ON s.id = a.staff_id
             WHERE i.id = p_invite
        $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.public_review_submit(p_invite uuid, p_rating integer, p_feedback text)
        RETURNS TABLE (o_outcome text, o_review uuid, o_complaint uuid, o_url text)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            v salonos.review_invites%ROWTYPE;
            v_review uuid := gen_random_uuid();
            v_complaint uuid;
            v_category uuid;
            v_text text := nullif(btrim(coalesce(p_feedback, '')), '');
            v_url text;
        BEGIN
            SELECT * INTO v FROM salonos.review_invites i WHERE i.id = p_invite FOR UPDATE;
            IF NOT FOUND THEN
                RETURN QUERY SELECT 'invalid'::text, NULL::uuid, NULL::uuid, NULL::text; RETURN;
            END IF;
            IF v.used_at IS NOT NULL THEN
                RETURN QUERY SELECT 'used'::text, NULL::uuid, NULL::uuid, NULL::text; RETURN;
            END IF;
            IF v.expires_at <= now() THEN
                RETURN QUERY SELECT 'expired'::text, NULL::uuid, NULL::uuid, NULL::text; RETURN;
            END IF;
            IF p_rating IS NULL OR p_rating NOT BETWEEN 1 AND 5 OR length(coalesce(v_text, '')) > 4000 THEN
                RETURN QUERY SELECT 'bad_input'::text, NULL::uuid, NULL::uuid, NULL::text; RETURN;
            END IF;
            BEGIN
                INSERT INTO salonos.reviews (id, organization_id, branch_id, customer_id, appointment_id, rating, feedback,
                                             original_rating, original_feedback, status)
                VALUES (v_review, v.organization_id, v.branch_id, v.customer_id, v.appointment_id, p_rating, v_text,
                        p_rating, v_text, 'PENDING');
            EXCEPTION WHEN unique_violation THEN
                RETURN QUERY SELECT 'used'::text, NULL::uuid, NULL::uuid, NULL::text; RETURN;
            END;
            UPDATE salonos.review_invites SET used_at = now(), review_id = v_review WHERE id = v.id;
            IF p_rating <= 3 THEN
                v_complaint := {PRIV}.auto_complaint_for_review(v_review);
            END IF;
            INSERT INTO salonos.notifications
                (organization_id, branch_id, recipient_profile_id, kind, title, resource_type, resource_id)
            SELECT v.organization_id, v.branch_id, pid, 'review_submitted',
                   CASE WHEN p_rating <= 3 THEN 'A customer left a low rating' ELSE 'A customer left a review' END,
                   'review', v_review
              FROM {PRIV}.notify_profiles(v.organization_id, v.branch_id, 'review.read') AS pid;
            SELECT coalesce(
                (SELECT fb.public_review_url FROM salonos.feedback_branch_settings fb
                  WHERE fb.organization_id = v.organization_id AND fb.branch_id = v.branch_id),
                (SELECT fs.public_review_url FROM salonos.feedback_settings fs
                  WHERE fs.organization_id = v.organization_id)) INTO v_url;
            RETURN QUERY SELECT 'ok'::text, v_review, v_complaint, v_url;
        END $$
    """)
    for sig in ("public_review_view(uuid)", "public_review_submit(uuid, integer, text)"):
        _x(f"REVOKE ALL ON FUNCTION {PRIV}.{sig} FROM PUBLIC")
        _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.{sig} TO {PUBLIC_ROLE}")

    # ---- escalation (the clock is a parameter)
    _x(f"""
        CREATE FUNCTION {PRIV}.escalate_overdue_complaints(p_org uuid, p_now timestamptz)
        RETURNS TABLE (o_complaint uuid, o_branch uuid, o_level smallint)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE r record;
        BEGIN
            IF {PRIV}.auth_user_id() IS NOT NULL THEN
                IF NOT {PRIV}.has_permission(p_org, NULL, 'complaint.escalation') THEN
                    RAISE EXCEPTION 'only the Admin can run escalation' USING ERRCODE = 'insufficient_privilege';
                END IF;
                IF p_now > now() + interval '1 minute' THEN
                    RAISE EXCEPTION 'the escalation clock cannot be set ahead' USING ERRCODE = 'insufficient_privilege';
                END IF;
            END IF;
            FOR r IN
                SELECT c.id, c.branch_id,
                       CASE WHEN c.resolution_due_at <= p_now THEN 2
                            WHEN c.first_response_at IS NULL AND c.first_response_due_at <= p_now THEN 1 END AS lvl
                  FROM salonos.complaints c
                 WHERE c.organization_id = p_org AND c.status IN ({OPEN}) AND c.escalation_level < 2
                 ORDER BY c.id
            LOOP
                CONTINUE WHEN r.lvl IS NULL OR r.lvl <= (SELECT c2.escalation_level FROM salonos.complaints c2 WHERE c2.id = r.id);
                UPDATE salonos.complaints SET escalation_level = r.lvl, escalated_at = p_now WHERE id = r.id;
                INSERT INTO salonos.notifications
                    (organization_id, branch_id, recipient_profile_id, kind, title, resource_type, resource_id)
                SELECT p_org, r.branch_id, pid, 'complaint_escalated',
                       CASE WHEN r.lvl = 2 THEN 'A complaint is overdue for resolution'
                            ELSE 'A complaint has had no first response in time' END,
                       'complaint', r.id
                  FROM {PRIV}.notify_profiles(p_org, r.branch_id, 'complaint.escalation') AS pid;
                o_complaint := r.id; o_branch := r.branch_id; o_level := r.lvl;
                RETURN NEXT;
            END LOOP;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.escalate_overdue_complaints(uuid, timestamptz) FROM PUBLIC")
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.escalate_overdue_complaints(uuid, timestamptz) TO {APP_ROLE}")
    _x(f"GRANT UPDATE (escalation_level, escalated_at) ON salonos.complaints TO {APP_ROLE}")


def downgrade() -> None:
    _x(f"REVOKE UPDATE (escalation_level, escalated_at, first_response_at) ON salonos.complaints FROM {APP_ROLE}")
    _x(f"DROP FUNCTION {PRIV}.escalate_overdue_complaints(uuid, timestamptz)")
    _x(f"DROP FUNCTION {PRIV}.public_review_submit(uuid, integer, text)")
    _x(f"DROP FUNCTION {PRIV}.public_review_view(uuid)")
    _x(f"DROP FUNCTION {PRIV}.auto_complaint_for_review(uuid)")
    _x(f"DROP FUNCTION {PRIV}.notify_profiles(uuid, uuid, text)")
    _x("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM salonos.complaints WHERE submitted_via = 'system') THEN
                RAISE EXCEPTION 'downgrade refused: automatic complaints exist';
            END IF;
        END $$
    """)
    _x("DROP TABLE salonos.review_invites")
    _x(f"DROP FUNCTION {PRIV}.guard_review_invite()")
    _x("DROP TRIGGER trg_complaints_sla ON salonos.complaints")
    _x(f"DROP FUNCTION {PRIV}.complaint_sla()")
    _swap_guard("NEW.submitted_via NOT IN ('staff', 'system')", "NEW.submitted_via <> 'staff'")
    _x("DROP INDEX salonos.ix_complaints_sla")
    _x("DROP INDEX salonos.uq_complaints_review")
    _x("ALTER TABLE salonos.complaints DROP CONSTRAINT ck_complaints_submitted_via")
    _x("ALTER TABLE salonos.complaints ADD CONSTRAINT ck_complaints_submitted_via CHECK (submitted_via IN ('customer','staff'))")
    _x("""
        ALTER TABLE salonos.complaints
            DROP CONSTRAINT ck_complaints_escalation_level,
            DROP COLUMN escalated_at, DROP COLUMN escalation_level, DROP COLUMN first_response_at,
            DROP COLUMN resolution_due_at, DROP COLUMN first_response_due_at
    """)
    _x("""
        ALTER TABLE salonos.feedback_settings
            DROP CONSTRAINT ck_feedback_settings_resolution_hours, DROP CONSTRAINT ck_feedback_settings_first_hours,
            DROP COLUMN complaint_resolution_hours, DROP COLUMN complaint_first_response_hours
    """)
    _x("""DELETE FROM salonos.role_permissions WHERE permission_id IN
           (SELECT id FROM salonos.permissions WHERE key IN ('review.invite', 'complaint.escalation'))""")
    _x("DELETE FROM salonos.permissions WHERE key IN ('review.invite', 'complaint.escalation')")
