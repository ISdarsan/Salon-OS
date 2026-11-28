"""Stage 9 (master 3.9, F16): the notification outbox grows up, and churn is computed by a fixed rule.

* `notification_outbox` gains `category` (transactional or marketing), `template` (a key; the provider owns the wording),
  `customer_id`, `idempotency_key` (unique per organization), `last_error` and `suppressed_reason`. Status `suppressed`
  means "deliberately not sent" (no consent, consent withdrawn, no phone). Old rows keep working: the template defaults to
  the kind and the category to transactional.
* `marketing_consent_ok(org, customer)`: the customer's LATEST consent record for the purpose `marketing` is `granted`.
  Consent texts are written by the owner (nothing is seeded), so marketing stays off until one is published.
* `enqueue_notification(...)`: the one way to queue a message. Idempotent by key. A marketing message without consent is
  stored as `suppressed`, never as pending; the worker checks consent AGAIN at send time (an opt-out between queueing and
  sending wins). A person may only queue marketing, and only with `marketing.send` (Admin).
* `churn_status` + `refresh_churn(org, now)`: one row per customer with at least one completed visit, with the verdict,
  the numbers behind it and the reason shown to the user. People read it with `churn.view` at the branch of the last visit;
  only the function writes it.
* A trigger queues a transactional message when staff confirm, reject or cancel a booking (idempotent per history row).
* `review_invites.created_by` may be empty: the worker, not a person, issues the automatic review link.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0031_notifications_churn"
down_revision: str | None = "0030_reviews_sla"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRIV = "salonos_private"
APP_ROLE = "salonos_app"


def _x(sql: str) -> None:
    op.execute(sql)


def upgrade() -> None:
    # ------------------------------------------------------------------ permissions
    _x("INSERT INTO salonos.permissions (key, description) VALUES ('churn.view', 'See customers at risk of churn and why')")
    _x("INSERT INTO salonos.permissions (key, description) VALUES ('marketing.send', 'Queue marketing messages and record marketing consent for a customer (Admin)')")
    for role in ("owner", "branch_manager"):
        _x(f"""INSERT INTO salonos.role_permissions (role_id, permission_id)
               SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p
                WHERE r.key = '{role}' AND p.key = 'churn.view' ON CONFLICT DO NOTHING""")
    _x("""INSERT INTO salonos.role_permissions (role_id, permission_id)
           SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p
            WHERE r.key = 'owner' AND p.key = 'marketing.send' ON CONFLICT DO NOTHING""")

    # ------------------------------------------------------------------ the outbox
    _x("""
        ALTER TABLE salonos.notification_outbox
            ADD COLUMN category varchar(16) NOT NULL DEFAULT 'transactional',
            ADD COLUMN template varchar(60),
            ADD COLUMN customer_id uuid,
            ADD COLUMN idempotency_key varchar(120),
            ADD COLUMN last_error varchar(200),
            ADD COLUMN suppressed_reason varchar(40)
    """)
    _x("UPDATE salonos.notification_outbox SET template = kind")
    _x("ALTER TABLE salonos.notification_outbox ALTER COLUMN template SET NOT NULL")
    _x("ALTER TABLE salonos.notification_outbox DROP CONSTRAINT ck_notification_outbox_status")
    _x("""
        ALTER TABLE salonos.notification_outbox
            ADD CONSTRAINT ck_notification_outbox_status
                CHECK (status IN ('pending','sent','failed','suppressed')),
            ADD CONSTRAINT ck_notification_outbox_category CHECK (category IN ('transactional','marketing')),
            ADD CONSTRAINT ck_notification_outbox_marketing_customer
                CHECK (category = 'transactional' OR customer_id IS NOT NULL),
            ADD CONSTRAINT ck_notification_outbox_suppressed
                CHECK ((status = 'suppressed') = (suppressed_reason IS NOT NULL)),
            ADD CONSTRAINT fk_notification_outbox_org_customer_id_customers FOREIGN KEY (organization_id, customer_id)
                REFERENCES salonos.customers (organization_id, id) ON DELETE RESTRICT
    """)
    _x("""
        CREATE UNIQUE INDEX uq_notification_outbox_key
            ON salonos.notification_outbox (organization_id, idempotency_key)
            WHERE idempotency_key IS NOT NULL
    """)
    _x("""
        CREATE FUNCTION salonos_private.outbox_defaults() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        BEGIN
            NEW.template := coalesce(NEW.template, NEW.kind);
            RETURN NEW;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.outbox_defaults() FROM PUBLIC")
    _x("""CREATE TRIGGER trg_notification_outbox_defaults BEFORE INSERT ON salonos.notification_outbox
          FOR EACH ROW EXECUTE FUNCTION salonos_private.outbox_defaults()""")

    # ------------------------------------------------------------------ consent
    _x(f"""
        CREATE FUNCTION {PRIV}.marketing_consent_ok(p_org uuid, p_customer uuid) RETURNS boolean
        LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = '' AS $$
        BEGIN
            IF {PRIV}.auth_user_id() IS NOT NULL AND NOT {PRIV}.is_org_member(p_org) THEN
                RAISE EXCEPTION 'not a member of this organization' USING ERRCODE = 'insufficient_privilege';
            END IF;
            RETURN coalesce((
                SELECT cc.decision = 'granted'
                  FROM salonos.customer_consents cc
                  JOIN salonos.consent_versions cv
                    ON cv.organization_id = cc.organization_id AND cv.id = cc.version_id
                 WHERE cc.organization_id = p_org AND cc.customer_id = p_customer AND cv.purpose = 'marketing'
                 ORDER BY cc.recorded_at DESC, cc.id DESC
                 LIMIT 1), false);
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.marketing_consent_ok(uuid, uuid) FROM PUBLIC")
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.marketing_consent_ok(uuid, uuid) TO {APP_ROLE}")

    # ------------------------------------------------------------------ enqueue
    _x(f"""
        CREATE FUNCTION {PRIV}.enqueue_notification(
            p_org uuid, p_kind text, p_category text, p_template text, p_customer uuid, p_phone text,
            p_payload jsonb, p_key text, p_appointment uuid DEFAULT NULL, p_not_before timestamptz DEFAULT NULL)
        RETURNS TABLE (o_id uuid, o_outcome text)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE v_id uuid; v_phone text := p_phone; v_status text := 'pending'; v_reason text; v_old text;
        BEGIN
            IF p_category NOT IN ('transactional', 'marketing') THEN
                RAISE EXCEPTION 'unknown message category' USING ERRCODE = 'check_violation';
            END IF;
            IF {PRIV}.auth_user_id() IS NOT NULL THEN
                IF p_category <> 'marketing' OR NOT {PRIV}.has_permission(p_org, NULL, 'marketing.send') THEN
                    RAISE EXCEPTION 'not allowed to queue this message' USING ERRCODE = 'insufficient_privilege';
                END IF;
            END IF;
            IF p_category = 'marketing' THEN
                IF p_customer IS NULL THEN
                    RAISE EXCEPTION 'a marketing message needs a customer' USING ERRCODE = 'check_violation';
                END IF;
                SELECT c.phone_e164 INTO v_phone FROM salonos.customers c
                 WHERE c.organization_id = p_org AND c.id = p_customer AND c.status = 'active';
                IF NOT FOUND THEN
                    v_phone := NULL; v_status := 'suppressed'; v_reason := 'no_customer';
                ELSIF v_phone IS NULL THEN
                    v_status := 'suppressed'; v_reason := 'no_phone';
                ELSIF NOT coalesce((
                        SELECT cc.decision = 'granted'
                          FROM salonos.customer_consents cc
                          JOIN salonos.consent_versions cv
                            ON cv.organization_id = cc.organization_id AND cv.id = cc.version_id
                         WHERE cc.organization_id = p_org AND cc.customer_id = p_customer AND cv.purpose = 'marketing'
                         ORDER BY cc.recorded_at DESC, cc.id DESC LIMIT 1), false) THEN
                    v_status := 'suppressed'; v_reason := 'no_consent';
                END IF;
            END IF;
            IF p_key IS NOT NULL THEN
                SELECT n.id, n.status INTO v_id, v_old FROM salonos.notification_outbox n
                 WHERE n.organization_id = p_org AND n.idempotency_key = p_key;
                IF FOUND THEN
                    -- a message that was only suppressed (no consent yet) is given another chance once it would pass
                    IF v_old = 'suppressed' AND p_category = 'marketing' AND v_status = 'pending' THEN
                        UPDATE salonos.notification_outbox
                           SET status = 'pending', suppressed_reason = NULL, recipient_phone = v_phone,
                               available_at = coalesce(p_not_before, now())
                         WHERE id = v_id;
                        RETURN QUERY SELECT v_id, 'queued'::text;
                        RETURN;
                    END IF;
                    RETURN QUERY SELECT v_id, 'duplicate'::text;
                    RETURN;
                END IF;
            END IF;
            INSERT INTO salonos.notification_outbox
                (organization_id, appointment_id, kind, category, template, customer_id, recipient_phone, payload,
                 idempotency_key, status, suppressed_reason, available_at)
            VALUES (p_org, p_appointment, p_kind, p_category, p_template, p_customer, v_phone,
                    coalesce(p_payload, '{{}}'::jsonb), p_key, v_status, v_reason, coalesce(p_not_before, now()))
            ON CONFLICT (organization_id, idempotency_key) WHERE idempotency_key IS NOT NULL DO NOTHING
            RETURNING id INTO v_id;
            IF v_id IS NULL THEN
                SELECT n.id INTO v_id FROM salonos.notification_outbox n
                 WHERE n.organization_id = p_org AND n.idempotency_key = p_key;
                RETURN QUERY SELECT v_id, 'duplicate'::text;
                RETURN;
            END IF;
            RETURN QUERY SELECT v_id, CASE WHEN v_status = 'pending' THEN 'queued' ELSE 'suppressed' END;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.enqueue_notification(uuid, text, text, text, uuid, text, jsonb, text, uuid, timestamptz) FROM PUBLIC")
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.enqueue_notification(uuid, text, text, text, uuid, text, jsonb, text, uuid, timestamptz) TO {APP_ROLE}")

    # ------------------------------------------------------------------ booking status messages (transactional)
    _x(f"""
        CREATE FUNCTION {PRIV}.queue_booking_status_message() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE v_kind text; v_phone text; v_customer uuid;
        BEGIN
            v_kind := CASE
                WHEN NEW.event_type = 'confirmed' AND NEW.to_status = 'CONFIRMED' THEN 'booking_confirmed'
                WHEN NEW.event_type = 'rejected' AND NEW.to_status = 'REJECTED' THEN 'booking_rejected'
                WHEN NEW.event_type = 'status_changed' AND NEW.to_status = 'CANCELLED'
                     AND {PRIV}.auth_user_id() IS NOT NULL THEN 'booking_cancelled_by_salon'
                END;
            IF v_kind IS NULL THEN RETURN NEW; END IF;
            SELECT c.phone_e164, c.id INTO v_phone, v_customer
              FROM salonos.appointments a
              JOIN salonos.customers c ON c.organization_id = a.organization_id AND c.id = a.customer_id
             WHERE a.organization_id = NEW.organization_id AND a.id = NEW.appointment_id;
            IF v_phone IS NULL THEN RETURN NEW; END IF;
            INSERT INTO salonos.notification_outbox
                (organization_id, appointment_id, kind, category, template, customer_id, recipient_phone, payload,
                 idempotency_key)
            VALUES (NEW.organization_id, NEW.appointment_id, v_kind, 'transactional', v_kind, v_customer, v_phone,
                    jsonb_build_object('appointment_id', NEW.appointment_id), 'booking_status:' || NEW.id::text)
            ON CONFLICT (organization_id, idempotency_key) WHERE idempotency_key IS NOT NULL DO NOTHING;
            RETURN NEW;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.queue_booking_status_message() FROM PUBLIC")
    _x(f"""CREATE TRIGGER trg_booking_status_message AFTER INSERT ON salonos.appointment_status_history
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.queue_booking_status_message()""")

    # ------------------------------------------------------------------ the worker issues review links
    _x("ALTER TABLE salonos.review_invites ALTER COLUMN created_by DROP NOT NULL")

    # ------------------------------------------------------------------ churn
    _x("""
        CREATE TABLE salonos.churn_status (
            organization_id uuid NOT NULL,
            customer_id uuid NOT NULL,
            last_branch_id uuid NOT NULL,
            computed_at timestamptz NOT NULL,
            visits integer NOT NULL,
            last_visit_date date NOT NULL,
            days_since integer NOT NULL,
            median_gap_days numeric(8,2),
            threshold_days numeric(8,2) NOT NULL,
            rule varchar(12) NOT NULL,
            at_risk boolean NOT NULL,
            excluded_reason varchar(20),
            reason text NOT NULL,
            CONSTRAINT pk_churn_status PRIMARY KEY (organization_id, customer_id),
            CONSTRAINT ck_churn_status_rule CHECK (rule IN ('gap_median','fixed_60')),
            CONSTRAINT ck_churn_status_excluded CHECK (excluded_reason IS NULL OR excluded_reason = 'upcoming_booking'),
            CONSTRAINT ck_churn_status_excluded_not_risk CHECK (excluded_reason IS NULL OR NOT at_risk),
            CONSTRAINT ck_churn_status_visits CHECK (visits >= 1),
            CONSTRAINT fk_churn_status_organization_id_organizations FOREIGN KEY (organization_id)
                REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_churn_status_org_customer_id_customers FOREIGN KEY (organization_id, customer_id)
                REFERENCES salonos.customers (organization_id, id) ON DELETE CASCADE,
            CONSTRAINT fk_churn_status_org_last_branch_id_branches FOREIGN KEY (organization_id, last_branch_id)
                REFERENCES salonos.branches (organization_id, id) ON DELETE RESTRICT
        )
    """)
    _x("CREATE INDEX ix_churn_status_risk ON salonos.churn_status (organization_id, at_risk, last_branch_id)")
    _x(f"GRANT SELECT ON salonos.churn_status TO {APP_ROLE}")
    _x("ALTER TABLE salonos.churn_status ENABLE ROW LEVEL SECURITY")
    _x("ALTER TABLE salonos.churn_status FORCE ROW LEVEL SECURITY")
    _x(f"""CREATE POLICY churn_status_select ON salonos.churn_status FOR SELECT TO {APP_ROLE}
           USING ({PRIV}.has_permission(organization_id, last_branch_id, 'churn.view'))""")
    _x(f"""
        CREATE FUNCTION {PRIV}.refresh_churn(p_org uuid, p_now timestamptz) RETURNS integer
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE v_n integer;
        BEGIN
            IF {PRIV}.auth_user_id() IS NOT NULL THEN
                IF NOT {PRIV}.has_permission(p_org, NULL, 'churn.view') THEN
                    RAISE EXCEPTION 'only the Admin can refresh churn' USING ERRCODE = 'insufficient_privilege';
                END IF;
                IF p_now > now() + interval '1 minute' THEN
                    RAISE EXCEPTION 'the churn clock cannot be set ahead' USING ERRCODE = 'insufficient_privilege';
                END IF;
            END IF;
            -- A visit is a completed appointment on its own local business date (two the same day count once).
            CREATE TEMPORARY TABLE churn_calc ON COMMIT DROP AS
            WITH visits AS (
                SELECT a.customer_id, a.branch_id, a.starts_at,
                       (a.starts_at AT TIME ZONE coalesce(b.timezone, 'UTC'))::date AS d
                  FROM salonos.appointments a
                  JOIN salonos.branches b ON b.organization_id = a.organization_id AND b.id = a.branch_id
                 WHERE a.organization_id = p_org AND a.status = 'COMPLETED' AND a.customer_id IS NOT NULL
            ), days AS (
                SELECT customer_id, d, (array_agg(branch_id ORDER BY starts_at DESC))[1] AS branch_id
                  FROM visits GROUP BY customer_id, d
            ), gaps AS (
                SELECT customer_id, d - lag(d) OVER (PARTITION BY customer_id ORDER BY d) AS gap FROM days
            ), med AS (
                SELECT customer_id, percentile_cont(0.5) WITHIN GROUP (ORDER BY gap)::numeric AS m
                  FROM gaps WHERE gap IS NOT NULL GROUP BY customer_id
            ), agg AS (
                SELECT customer_id, count(*)::integer AS n, max(d) AS last_d,
                       (array_agg(branch_id ORDER BY d DESC))[1] AS last_branch
                  FROM days GROUP BY customer_id
            )
            SELECT agg.customer_id, agg.n, agg.last_d, agg.last_branch,
                   (p_now AT TIME ZONE coalesce(lb.timezone, 'UTC'))::date - agg.last_d AS days_since,
                   CASE WHEN agg.n >= 3 THEN round(med.m, 2) END AS median_gap,
                   CASE WHEN agg.n >= 3 THEN round(1.5 * med.m, 2) ELSE 60::numeric END AS threshold,
                   CASE WHEN agg.n >= 3 THEN 'gap_median' ELSE 'fixed_60' END AS rule,
                   (SELECT min(u.starts_at) FROM salonos.appointments u
                     WHERE u.organization_id = p_org AND u.customer_id = agg.customer_id
                       AND u.status IN ('PENDING','CONFIRMED','IN_PROGRESS') AND u.starts_at >= p_now) AS next_booking
              FROM agg
              LEFT JOIN med ON med.customer_id = agg.customer_id
              JOIN salonos.branches lb ON lb.organization_id = p_org AND lb.id = agg.last_branch
              JOIN salonos.customers c ON c.organization_id = p_org AND c.id = agg.customer_id AND c.status = 'active';
            DELETE FROM salonos.churn_status s WHERE s.organization_id = p_org
               AND s.customer_id NOT IN (SELECT customer_id FROM churn_calc);
            INSERT INTO salonos.churn_status AS s
                (organization_id, customer_id, last_branch_id, computed_at, visits, last_visit_date, days_since,
                 median_gap_days, threshold_days, rule, at_risk, excluded_reason, reason)
            SELECT p_org, k.customer_id, k.last_branch, p_now, k.n, k.last_d, k.days_since, k.median_gap, k.threshold,
                   k.rule, (k.days_since > k.threshold AND k.next_booking IS NULL),
                   CASE WHEN k.days_since > k.threshold AND k.next_booking IS NOT NULL THEN 'upcoming_booking' END,
                   CASE
                     WHEN k.days_since > k.threshold AND k.next_booking IS NOT NULL THEN
                       format('Would be at risk (%s days since the last visit, more than %s days) but has an upcoming booking.',
                              k.days_since, k.threshold::float8::text)
                     WHEN k.days_since > k.threshold AND k.rule = 'gap_median' THEN
                       format('No visit for %s days. This customer usually returns every %s days (median of %s visits); 1.5 times that is %s days.',
                              k.days_since, k.median_gap::float8::text, k.n,
                              k.threshold::float8::text)
                     WHEN k.days_since > k.threshold THEN
                       format('No visit for %s days after %s completed visit(s); with fewer than 3 visits the limit is 60 days.',
                              k.days_since, k.n)
                     WHEN k.rule = 'gap_median' THEN
                       format('Last visit %s days ago, within %s days (1.5 times the usual %s-day gap).',
                              k.days_since, k.threshold::float8::text,
                              k.median_gap::float8::text)
                     ELSE format('Last visit %s days ago, within the 60 days used when there are fewer than 3 visits.', k.days_since)
                   END
              FROM churn_calc k
            ON CONFLICT (organization_id, customer_id) DO UPDATE SET
                last_branch_id = EXCLUDED.last_branch_id, computed_at = EXCLUDED.computed_at, visits = EXCLUDED.visits,
                last_visit_date = EXCLUDED.last_visit_date, days_since = EXCLUDED.days_since,
                median_gap_days = EXCLUDED.median_gap_days, threshold_days = EXCLUDED.threshold_days,
                rule = EXCLUDED.rule, at_risk = EXCLUDED.at_risk, excluded_reason = EXCLUDED.excluded_reason,
                reason = EXCLUDED.reason;
            GET DIAGNOSTICS v_n = ROW_COUNT;
            DROP TABLE churn_calc;
            RETURN v_n;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.refresh_churn(uuid, timestamptz) FROM PUBLIC")
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.refresh_churn(uuid, timestamptz) TO {APP_ROLE}")


def downgrade() -> None:
    _x(f"DROP FUNCTION {PRIV}.refresh_churn(uuid, timestamptz)")
    _x("DROP TABLE salonos.churn_status")
    _x("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM salonos.review_invites WHERE created_by IS NULL) THEN
                RAISE EXCEPTION 'downgrade refused: automatic review links exist';
            END IF;
        END $$
    """)
    _x("ALTER TABLE salonos.review_invites ALTER COLUMN created_by SET NOT NULL")
    _x("DROP TRIGGER trg_booking_status_message ON salonos.appointment_status_history")
    _x(f"DROP FUNCTION {PRIV}.queue_booking_status_message()")
    _x(f"DROP FUNCTION {PRIV}.enqueue_notification(uuid, text, text, text, uuid, text, jsonb, text, uuid, timestamptz)")
    _x(f"DROP FUNCTION {PRIV}.marketing_consent_ok(uuid, uuid)")
    _x("DROP TRIGGER trg_notification_outbox_defaults ON salonos.notification_outbox")
    _x(f"DROP FUNCTION {PRIV}.outbox_defaults()")
    _x("DROP INDEX salonos.uq_notification_outbox_key")
    _x("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM salonos.notification_outbox WHERE status = 'suppressed') THEN
                UPDATE salonos.notification_outbox SET status = 'failed', suppressed_reason = NULL
                 WHERE status = 'suppressed';
            END IF;
        END $$
    """)
    _x("""
        ALTER TABLE salonos.notification_outbox
            DROP CONSTRAINT fk_notification_outbox_org_customer_id_customers,
            DROP CONSTRAINT ck_notification_outbox_suppressed,
            DROP CONSTRAINT ck_notification_outbox_marketing_customer,
            DROP CONSTRAINT ck_notification_outbox_category,
            DROP CONSTRAINT ck_notification_outbox_status
    """)
    _x("""
        ALTER TABLE salonos.notification_outbox
            ADD CONSTRAINT ck_notification_outbox_status CHECK (status IN ('pending','sent','failed')),
            DROP COLUMN suppressed_reason, DROP COLUMN last_error, DROP COLUMN idempotency_key,
            DROP COLUMN customer_id, DROP COLUMN template, DROP COLUMN category
    """)
    _x("""DELETE FROM salonos.role_permissions WHERE permission_id IN
          (SELECT id FROM salonos.permissions WHERE key IN ('churn.view', 'marketing.send'))""")
    _x("DELETE FROM salonos.permissions WHERE key IN ('churn.view', 'marketing.send')")
