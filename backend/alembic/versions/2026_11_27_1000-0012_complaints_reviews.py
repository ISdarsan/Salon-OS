"""Phase 9: complaints and customer reviews.

Revision ID: 0012_complaints_reviews
Revises: 0011_payroll_payments
Create Date: 2026-11-27

Additive only: nine new tables, fifteen permissions, helper functions and triggers. Permissions are ADDED to existing
roles (listed in ROLE_GRANTS and FRONT_DESK_GRANTS); nothing is removed or weakened, no membership is changed.

Business rules enforced in the database (the services enforce them too):
  * every table is organization-scoped with composite foreign keys; RLS enabled and FORCED;
  * complaints move SUBMITTED -> UNDER_REVIEW -> ASSIGNED -> IN_PROGRESS -> WAITING_FOR_CUSTOMER -> RESOLVED / REJECTED
    -> CLOSED, with REOPENED (a customer within the reopen window, a manager at any time); only the listed
    transitions exist and each needs its permission at the complaint's branch; CLOSED is final;
  * a complaint can be assigned only to staff of its own branch; resolving or rejecting needs notes;
  * complaint messages are 'customer' (shown to the customer) or 'internal' (never shown to the customer; staff see
    only the internal notes they wrote themselves); messages, review responses and both history tables are append-only;
  * every complaint status change and every review moderation change is written to its history table by a trigger;
  * a review needs a COMPLETED appointment of the customer, exists once per appointment, can be edited once within
    24 hours (the original rating and text are kept forever) or withdrawn, and only a moderator changes its status;
  * nothing is ever deleted.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0012_complaints_reviews"
down_revision: str | None = "0011_payroll_payments"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "salonos_app"
PRIV = "salonos_private"

NEW_PERMISSIONS = [
    ("complaint.submit", "Submit complaints about your own visits"),
    ("complaint.read_own", "View your own complaints and add information to them"),
    ("complaint.log", "Log a complaint on behalf of a customer at a branch"),
    ("complaint.read", "View the customer-visible details of the complaints of a branch"),
    ("complaint.read_involved", "View the complaints you are involved in"),
    (
        "complaint.manage",
        "Assign, prioritize, answer, reopen and close the complaints of a branch; read internal notes",
    ),
    ("complaint.resolve", "Resolve or reject the complaints of a branch"),
    ("complaint.note", "Add internal notes to complaints"),
    ("complaint.category.manage", "Create, rename, activate and deactivate complaint categories"),
    ("review.submit", "Rate and review your own completed appointments"),
    ("review.read_own", "View your own reviews and the responses to them"),
    ("review.read", "View the reviews of a branch"),
    ("review.read_about_me", "View the published reviews about yourself"),
    ("review.moderate", "Publish, hide, flag or reject reviews of a branch"),
    ("review.respond", "Respond to the reviews of a branch"),
    ("feedback.configure", "Configure the public review link and the complaint reopen window"),
]
_ALL = [p[0] for p in NEW_PERMISSIONS]
ROLE_GRANTS = {
    "owner": _ALL,
    # A manager is also an employee: the "own" rights of Staff are included, which also lets a delegated manager grant
    # the Staff role (nobody can grant permissions they do not hold). They add nothing a manager cannot already see.
    "branch_manager": [
        "complaint.log",
        "complaint.read",
        "complaint.read_involved",
        "complaint.manage",
        "complaint.resolve",
        "complaint.note",
        "review.read",
        "review.read_about_me",
        "review.moderate",
        "review.respond",
    ],
    "staff": ["complaint.read_involved", "complaint.note", "review.read_about_me"],
    "customer": ["complaint.submit", "complaint.read_own", "review.submit", "review.read_own"],
    "front_desk": ["complaint.log", "complaint.read"],
}

DEFAULT_CATEGORIES = [
    ("Service quality", "The quality or result of a service"),
    ("Staff behaviour", "How a team member behaved"),
    ("Appointment delays", "Waiting time or late start"),
    ("Billing issues", "Prices, invoices or payments"),
    ("Product issues", "Products used or sold"),
    ("Hygiene and cleanliness", "Cleanliness of the salon, tools or products"),
    ("Customer experience", "Anything about the overall experience"),
    ("Other", "Anything that fits no other category"),
]

TABLES = [
    "feedback_settings",
    "feedback_branch_settings",
    "complaint_categories",
    "reviews",
    "complaints",
    "complaint_messages",
    "complaint_status_history",
    "review_responses",
    "review_moderation_history",
]
TIMESTAMPED = [
    "feedback_settings",
    "feedback_branch_settings",
    "complaint_categories",
    "reviews",
    "complaints",
]
APPEND_ONLY = [
    "complaint_messages",
    "complaint_status_history",
    "review_responses",
    "review_moderation_history",
]
UPDATE_COLUMNS = {
    "feedback_settings": "public_review_url, complaint_reopen_days, updated_by",
    "feedback_branch_settings": "public_review_url, updated_by",
    "complaint_categories": "name, description, is_active",
    "reviews": "rating, feedback, status, withdrawn_at",
    "complaints": "priority, status, category_id, assigned_staff_id, due_at, resolution_notes",
}
FUNCTIONS = [
    "complaint_involves_me(uuid, uuid, uuid)",
    "complaint_reopen_days(uuid)",
    "complaint_customer_names(uuid, uuid[])",
    "review_customer_names(uuid, uuid[])",
    "customer_login(uuid, uuid)",
    "seed_organization_feedback()",
    "guard_complaint()",
    "complaint_history()",
    "guard_complaint_message()",
    "guard_append_only()",
    "guard_review()",
    "review_history()",
    "guard_review_response()",
]

COMPLAINT_TRANSITIONS = [
    ("SUBMITTED", "UNDER_REVIEW"),
    ("SUBMITTED", "ASSIGNED"),
    ("SUBMITTED", "WAITING_FOR_CUSTOMER"),
    ("SUBMITTED", "RESOLVED"),
    ("SUBMITTED", "REJECTED"),
    ("UNDER_REVIEW", "ASSIGNED"),
    ("UNDER_REVIEW", "IN_PROGRESS"),
    ("UNDER_REVIEW", "WAITING_FOR_CUSTOMER"),
    ("UNDER_REVIEW", "RESOLVED"),
    ("UNDER_REVIEW", "REJECTED"),
    ("ASSIGNED", "UNDER_REVIEW"),
    ("ASSIGNED", "IN_PROGRESS"),
    ("ASSIGNED", "WAITING_FOR_CUSTOMER"),
    ("ASSIGNED", "RESOLVED"),
    ("ASSIGNED", "REJECTED"),
    ("IN_PROGRESS", "ASSIGNED"),
    ("IN_PROGRESS", "UNDER_REVIEW"),
    ("IN_PROGRESS", "WAITING_FOR_CUSTOMER"),
    ("IN_PROGRESS", "RESOLVED"),
    ("IN_PROGRESS", "REJECTED"),
    ("WAITING_FOR_CUSTOMER", "UNDER_REVIEW"),
    ("WAITING_FOR_CUSTOMER", "ASSIGNED"),
    ("WAITING_FOR_CUSTOMER", "IN_PROGRESS"),
    ("WAITING_FOR_CUSTOMER", "RESOLVED"),
    ("WAITING_FOR_CUSTOMER", "REJECTED"),
    ("RESOLVED", "CLOSED"),
    ("RESOLVED", "REOPENED"),
    ("REJECTED", "CLOSED"),
    ("REJECTED", "REOPENED"),
    ("REOPENED", "UNDER_REVIEW"),
    ("REOPENED", "ASSIGNED"),
    ("REOPENED", "IN_PROGRESS"),
    ("REOPENED", "WAITING_FOR_CUSTOMER"),
    ("REOPENED", "RESOLVED"),
    ("REOPENED", "REJECTED"),
]
REVIEW_TRANSITIONS = [
    ("PENDING", "PUBLISHED"),
    ("PENDING", "HIDDEN"),
    ("PENDING", "FLAGGED"),
    ("PENDING", "REJECTED"),
    ("PUBLISHED", "HIDDEN"),
    ("PUBLISHED", "FLAGGED"),
    ("PUBLISHED", "REJECTED"),
    ("HIDDEN", "PUBLISHED"),
    ("HIDDEN", "FLAGGED"),
    ("HIDDEN", "REJECTED"),
    ("FLAGGED", "PUBLISHED"),
    ("FLAGGED", "HIDDEN"),
    ("FLAGGED", "REJECTED"),
    ("REJECTED", "PENDING"),
]


def _x(sql: str) -> None:
    op.execute(sql)


def _policy(table: str, op_name: str, using: str | None = None, check: str | None = None) -> None:
    clause = f"FOR {op_name.upper()} TO {APP_ROLE}"
    if using:
        clause += f" USING ({using})"
    if check:
        clause += f" WITH CHECK ({check})"
    _x(f"CREATE POLICY {table}_{op_name} ON salonos.{table} {clause}")


def _pairs(pairs: list[tuple[str, str]]) -> str:
    return ", ".join(f"('{a}', '{b}')" for a, b in pairs)


# ---------------------------------------------------------------------------------------------------- tables
def _ts() -> str:
    return (
        "created_at timestamptz NOT NULL DEFAULT now(), "
        "updated_at timestamptz NOT NULL DEFAULT now()"
    )


def _tenant_fk(table: str, col: str, parent: str, nullable_ok: bool = True) -> str:
    del nullable_ok
    return (
        f"CONSTRAINT fk_{table}_org_{col}_{parent} FOREIGN KEY (organization_id, {col}) "
        f"REFERENCES salonos.{parent} (organization_id, id) ON DELETE RESTRICT"
    )


def _org_fk(table: str) -> str:
    return (
        f"CONSTRAINT fk_{table}_organization_id_organizations FOREIGN KEY (organization_id) "
        "REFERENCES salonos.organizations (id) ON DELETE RESTRICT"
    )


def _profile_fk(table: str, col: str) -> str:
    return (
        f"CONSTRAINT fk_{table}_{col}_user_profiles FOREIGN KEY ({col}) "
        "REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT"
    )


def _create_tables() -> None:
    url_check = (
        "(public_review_url IS NULL OR (public_review_url ~* '^https://[^ ]+$' "
        "AND length(public_review_url) <= 500))"
    )
    _x(f"""
        CREATE TABLE salonos.feedback_settings (
            organization_id uuid NOT NULL,
            public_review_url varchar(500),
            complaint_reopen_days smallint NOT NULL DEFAULT 14,
            updated_by uuid,
            {_ts()},
            CONSTRAINT pk_feedback_settings PRIMARY KEY (organization_id),
            CONSTRAINT ck_feedback_settings_review_url CHECK {url_check},
            CONSTRAINT ck_feedback_settings_reopen_days CHECK (complaint_reopen_days BETWEEN 1 AND 365),
            {_org_fk("feedback_settings")},
            {_profile_fk("feedback_settings", "updated_by")}
        )
    """)
    _x(f"""
        CREATE TABLE salonos.feedback_branch_settings (
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            public_review_url varchar(500),
            updated_by uuid,
            {_ts()},
            CONSTRAINT pk_feedback_branch_settings PRIMARY KEY (organization_id, branch_id),
            CONSTRAINT ck_feedback_branch_settings_review_url CHECK {url_check},
            {_org_fk("feedback_branch_settings")},
            {_tenant_fk("feedback_branch_settings", "branch_id", "branches")},
            {_profile_fk("feedback_branch_settings", "updated_by")}
        )
    """)
    _x(f"""
        CREATE TABLE salonos.complaint_categories (
            organization_id uuid NOT NULL,
            name varchar(120) NOT NULL,
            description text,
            is_active boolean NOT NULL DEFAULT true,
            created_by uuid,
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            {_ts()},
            CONSTRAINT pk_complaint_categories PRIMARY KEY (id),
            CONSTRAINT uq_complaint_categories_org_id UNIQUE (organization_id, id),
            CONSTRAINT ck_complaint_categories_name CHECK (length(btrim(name)) > 0),
            {_org_fk("complaint_categories")},
            {_profile_fk("complaint_categories", "created_by")}
        )
    """)
    _x(f"""
        CREATE TABLE salonos.reviews (
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            customer_id uuid NOT NULL,
            appointment_id uuid NOT NULL,
            service_id uuid,
            staff_id uuid,
            rating smallint NOT NULL,
            feedback text,
            original_rating smallint NOT NULL,
            original_feedback text,
            status varchar(12) NOT NULL DEFAULT 'PENDING',
            edit_count smallint NOT NULL DEFAULT 0,
            edited_at timestamptz,
            withdrawn_at timestamptz,
            created_by uuid,
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            {_ts()},
            CONSTRAINT pk_reviews PRIMARY KEY (id),
            CONSTRAINT uq_reviews_org_id UNIQUE (organization_id, id),
            CONSTRAINT ck_reviews_rating CHECK (rating BETWEEN 1 AND 5),
            CONSTRAINT ck_reviews_original_rating CHECK (original_rating BETWEEN 1 AND 5),
            CONSTRAINT ck_reviews_status CHECK (status IN ('PENDING', 'PUBLISHED', 'HIDDEN', 'FLAGGED', 'REJECTED')),
            CONSTRAINT ck_reviews_edit_count CHECK (edit_count BETWEEN 0 AND 1),
            CONSTRAINT ck_reviews_feedback_length CHECK (feedback IS NULL OR length(feedback) <= 4000),
            {_org_fk("reviews")},
            {_tenant_fk("reviews", "branch_id", "branches")},
            {_tenant_fk("reviews", "customer_id", "customers")},
            {_tenant_fk("reviews", "appointment_id", "appointments")},
            {_tenant_fk("reviews", "service_id", "services")},
            {_tenant_fk("reviews", "staff_id", "staff_members")},
            {_profile_fk("reviews", "created_by")}
        )
    """)
    _x(
        "CREATE UNIQUE INDEX ux_reviews_appointment ON salonos.reviews (organization_id, appointment_id)"
    )
    _x("CREATE INDEX ix_reviews_branch_created ON salonos.reviews (organization_id, branch_id, created_at)")
    _x("CREATE INDEX ix_reviews_staff ON salonos.reviews (organization_id, staff_id)")
    _x("CREATE INDEX ix_reviews_customer ON salonos.reviews (organization_id, customer_id)")
    states = "'SUBMITTED','UNDER_REVIEW','ASSIGNED','IN_PROGRESS','WAITING_FOR_CUSTOMER','RESOLVED','REJECTED','REOPENED','CLOSED'"
    _x(f"""
        CREATE TABLE salonos.complaints (
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            customer_id uuid NOT NULL,
            appointment_id uuid,
            service_id uuid,
            assigned_staff_id uuid,
            category_id uuid NOT NULL,
            review_id uuid,
            subject varchar(200) NOT NULL,
            description text NOT NULL,
            priority varchar(8) NOT NULL DEFAULT 'normal',
            status varchar(24) NOT NULL DEFAULT 'SUBMITTED',
            submitted_via varchar(10) NOT NULL DEFAULT 'customer',
            due_at timestamptz,
            submitted_at timestamptz NOT NULL DEFAULT now(),
            assigned_at timestamptz,
            assigned_by uuid,
            resolved_at timestamptz,
            resolved_by uuid,
            resolution_notes text,
            closed_at timestamptz,
            closed_by uuid,
            reopened_at timestamptz,
            reopen_count smallint NOT NULL DEFAULT 0,
            created_by uuid,
            updated_by uuid,
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            {_ts()},
            CONSTRAINT pk_complaints PRIMARY KEY (id),
            CONSTRAINT uq_complaints_org_id UNIQUE (organization_id, id),
            CONSTRAINT ck_complaints_status CHECK (status IN ({states})),
            CONSTRAINT ck_complaints_priority CHECK (priority IN ('low', 'normal', 'high', 'urgent')),
            CONSTRAINT ck_complaints_submitted_via CHECK (submitted_via IN ('customer', 'staff')),
            CONSTRAINT ck_complaints_subject CHECK (length(btrim(subject)) > 0),
            CONSTRAINT ck_complaints_description CHECK (length(btrim(description)) > 0),
            CONSTRAINT ck_complaints_description_length CHECK (length(description) <= 4000),
            CONSTRAINT ck_complaints_reopen_count CHECK (reopen_count >= 0),
            CONSTRAINT ck_complaints_resolution_notes CHECK (
                status NOT IN ('RESOLVED', 'REJECTED') OR length(btrim(coalesce(resolution_notes, ''))) > 0),
            {_org_fk("complaints")},
            {_tenant_fk("complaints", "branch_id", "branches")},
            {_tenant_fk("complaints", "customer_id", "customers")},
            {_tenant_fk("complaints", "appointment_id", "appointments")},
            {_tenant_fk("complaints", "service_id", "services")},
            {_tenant_fk("complaints", "assigned_staff_id", "staff_members")},
            {_tenant_fk("complaints", "category_id", "complaint_categories")},
            {_tenant_fk("complaints", "review_id", "reviews")},
            {_profile_fk("complaints", "assigned_by")},
            {_profile_fk("complaints", "resolved_by")},
            {_profile_fk("complaints", "closed_by")},
            {_profile_fk("complaints", "created_by")},
            {_profile_fk("complaints", "updated_by")}
        )
    """)
    _x("CREATE INDEX ix_complaints_branch_status ON salonos.complaints (organization_id, branch_id, status)")
    _x("CREATE INDEX ix_complaints_customer ON salonos.complaints (organization_id, customer_id)")
    _x("CREATE INDEX ix_complaints_assigned ON salonos.complaints (organization_id, assigned_staff_id)")
    _x("CREATE INDEX ix_complaints_submitted ON salonos.complaints (organization_id, submitted_at)")
    _x(f"""
        CREATE TABLE salonos.complaint_messages (
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            complaint_id uuid NOT NULL,
            visibility varchar(10) NOT NULL,
            author_role varchar(10) NOT NULL,
            author_profile_id uuid NOT NULL,
            body text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            CONSTRAINT pk_complaint_messages PRIMARY KEY (id),
            CONSTRAINT ck_complaint_messages_visibility CHECK (visibility IN ('customer', 'internal')),
            CONSTRAINT ck_complaint_messages_author_role CHECK (author_role IN ('customer', 'staff')),
            CONSTRAINT ck_complaint_messages_customer_visible CHECK (author_role = 'staff' OR visibility = 'customer'),
            CONSTRAINT ck_complaint_messages_body CHECK (length(btrim(body)) > 0 AND length(body) <= 4000),
            {_org_fk("complaint_messages")},
            {_tenant_fk("complaint_messages", "branch_id", "branches")},
            {_tenant_fk("complaint_messages", "complaint_id", "complaints")},
            {_profile_fk("complaint_messages", "author_profile_id")}
        )
    """)
    _x(
        "CREATE INDEX ix_complaint_messages_complaint ON salonos.complaint_messages "
        "(organization_id, complaint_id, created_at)"
    )
    _x(f"""
        CREATE TABLE salonos.complaint_status_history (
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            complaint_id uuid NOT NULL,
            from_status varchar(24),
            to_status varchar(24) NOT NULL,
            actor uuid,
            reason text,
            created_at timestamptz NOT NULL DEFAULT now(),
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            CONSTRAINT pk_complaint_status_history PRIMARY KEY (id),
            {_org_fk("complaint_status_history")},
            {_tenant_fk("complaint_status_history", "branch_id", "branches")},
            {_tenant_fk("complaint_status_history", "complaint_id", "complaints")},
            {_profile_fk("complaint_status_history", "actor")}
        )
    """)
    _x(
        "CREATE INDEX ix_complaint_status_history_complaint ON salonos.complaint_status_history "
        "(organization_id, complaint_id, created_at)"
    )
    _x(f"""
        CREATE TABLE salonos.review_responses (
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            review_id uuid NOT NULL,
            author_profile_id uuid NOT NULL,
            body text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            CONSTRAINT pk_review_responses PRIMARY KEY (id),
            CONSTRAINT ck_review_responses_body CHECK (length(btrim(body)) > 0 AND length(body) <= 2000),
            {_org_fk("review_responses")},
            {_tenant_fk("review_responses", "branch_id", "branches")},
            {_tenant_fk("review_responses", "review_id", "reviews")},
            {_profile_fk("review_responses", "author_profile_id")}
        )
    """)
    _x(
        "CREATE INDEX ix_review_responses_review ON salonos.review_responses "
        "(organization_id, review_id, created_at)"
    )
    _x(f"""
        CREATE TABLE salonos.review_moderation_history (
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            review_id uuid NOT NULL,
            from_status varchar(12),
            to_status varchar(12) NOT NULL,
            actor uuid,
            reason text,
            created_at timestamptz NOT NULL DEFAULT now(),
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            CONSTRAINT pk_review_moderation_history PRIMARY KEY (id),
            {_org_fk("review_moderation_history")},
            {_tenant_fk("review_moderation_history", "branch_id", "branches")},
            {_tenant_fk("review_moderation_history", "review_id", "reviews")},
            {_profile_fk("review_moderation_history", "actor")}
        )
    """)
    _x(
        "CREATE INDEX ix_review_moderation_history_review ON salonos.review_moderation_history "
        "(organization_id, review_id, created_at)"
    )
    _x(
        "CREATE UNIQUE INDEX ux_complaint_categories_name ON salonos.complaint_categories "
        "(organization_id, lower(btrim(name)))"
    )


# -------------------------------------------------------------------------------------------- functions
def _functions() -> None:
    me = f"{PRIV}.current_profile_id()"
    _x(f"""
        CREATE FUNCTION {PRIV}.complaint_involves_me(p_org uuid, p_assigned uuid, p_appt uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT {PRIV}.fin_own_staff(p_org, p_assigned) OR EXISTS (
                SELECT 1 FROM salonos.appointments a
                WHERE a.organization_id = p_org AND a.id = p_appt AND {PRIV}.fin_own_staff(p_org, a.staff_id))
        $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.complaint_reopen_days(p_org uuid) RETURNS integer
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT coalesce((SELECT s.complaint_reopen_days FROM salonos.feedback_settings s
                             WHERE s.organization_id = p_org), 14)::integer
        $$
    """)
    # Customers are visible only in the caller's branches; the person handling a complaint (or reading a review)
    # still needs the name. These return names ONLY for complaints / reviews the caller is entitled to see.
    _x(f"""
        CREATE FUNCTION {PRIV}.complaint_customer_names(p_org uuid, p_ids uuid[])
        RETURNS TABLE (item_id uuid, name text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT c.id, cu.full_name
              FROM salonos.complaints c
              JOIN salonos.customers cu ON cu.organization_id = c.organization_id AND cu.id = c.customer_id
             WHERE c.organization_id = p_org AND c.id = ANY (p_ids)
               AND ({PRIV}.has_permission(c.organization_id, c.branch_id, 'complaint.read')
                    OR ({PRIV}.has_permission(c.organization_id, c.branch_id, 'complaint.read_involved')
                        AND {PRIV}.complaint_involves_me(c.organization_id, c.assigned_staff_id, c.appointment_id)))
        $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.review_customer_names(p_org uuid, p_ids uuid[])
        RETURNS TABLE (item_id uuid, name text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT r.id, cu.full_name
              FROM salonos.reviews r
              JOIN salonos.customers cu ON cu.organization_id = r.organization_id AND cu.id = r.customer_id
             WHERE r.organization_id = p_org AND r.id = ANY (p_ids)
               AND {PRIV}.has_permission(r.organization_id, r.branch_id, 'review.read')
        $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.customer_login(p_org uuid, p_customer uuid) RETURNS uuid
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT cu.user_profile_id FROM salonos.customers cu
             WHERE cu.organization_id = p_org AND cu.id = p_customer
               AND (EXISTS (SELECT 1 FROM salonos.complaints c WHERE c.organization_id = p_org
                               AND c.customer_id = p_customer
                               AND {PRIV}.has_permission(p_org, c.branch_id, 'complaint.read'))
                    OR EXISTS (SELECT 1 FROM salonos.reviews r WHERE r.organization_id = p_org
                               AND r.customer_id = p_customer
                               AND {PRIV}.has_permission(p_org, r.branch_id, 'review.read')))
        $$
    """)
    values = ", ".join(f"(NEW.id, '{n}', '{d}')" for n, d in DEFAULT_CATEGORIES)
    _x(f"""
        CREATE FUNCTION {PRIV}.seed_organization_feedback() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        BEGIN
            INSERT INTO salonos.feedback_settings (organization_id) VALUES (NEW.id) ON CONFLICT DO NOTHING;
            INSERT INTO salonos.complaint_categories (organization_id, name, description) VALUES {values};
            RETURN NULL;
        END $$
    """)

    _x(f"""
        CREATE FUNCTION {PRIV}.guard_complaint() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            v_me uuid := {me};
            v_mgr boolean; v_res boolean; v_cust boolean;
            v_branch uuid; v_customer uuid; v_ok boolean;
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF NEW.status <> 'SUBMITTED' OR NEW.assigned_staff_id IS NOT NULL OR NEW.reopen_count <> 0
                   OR NEW.resolution_notes IS NOT NULL THEN
                    RAISE EXCEPTION 'a new complaint must start as submitted and unassigned'
                        USING ERRCODE = 'check_violation';
                END IF;
                IF (NEW.priority <> 'normal' OR NEW.due_at IS NOT NULL)
                   AND NOT {PRIV}.has_permission(NEW.organization_id, NEW.branch_id, 'complaint.manage') THEN
                    RAISE EXCEPTION 'only a manager can set the priority or the due date'
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
                IF NEW.review_id IS NOT NULL AND NEW.submitted_via <> 'staff' THEN
                    RAISE EXCEPTION 'only staff can open a complaint from a review'
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
                IF NEW.appointment_id IS NOT NULL THEN
                    SELECT a.branch_id, a.customer_id INTO v_branch, v_customer FROM salonos.appointments a
                     WHERE a.organization_id = NEW.organization_id AND a.id = NEW.appointment_id;
                    IF NOT FOUND OR v_branch <> NEW.branch_id OR v_customer <> NEW.customer_id THEN
                        RAISE EXCEPTION 'the appointment does not belong to this customer and branch'
                            USING ERRCODE = 'check_violation';
                    END IF;
                END IF;
                IF NEW.service_id IS NOT NULL AND NEW.appointment_id IS NOT NULL AND NOT EXISTS (
                    SELECT 1 FROM salonos.appointment_services s
                     WHERE s.organization_id = NEW.organization_id AND s.appointment_id = NEW.appointment_id
                       AND s.service_id = NEW.service_id) THEN
                    RAISE EXCEPTION 'the service was not part of that appointment'
                        USING ERRCODE = 'check_violation';
                END IF;
                IF NEW.review_id IS NOT NULL AND NOT EXISTS (
                    SELECT 1 FROM salonos.reviews r WHERE r.organization_id = NEW.organization_id
                       AND r.id = NEW.review_id AND r.customer_id = NEW.customer_id AND r.branch_id = NEW.branch_id) THEN
                    RAISE EXCEPTION 'the review does not belong to this customer and branch'
                        USING ERRCODE = 'check_violation';
                END IF;
                IF NOT EXISTS (SELECT 1 FROM salonos.complaint_categories c
                                WHERE c.organization_id = NEW.organization_id AND c.id = NEW.category_id
                                  AND c.is_active) THEN
                    RAISE EXCEPTION 'choose an active complaint category' USING ERRCODE = 'check_violation';
                END IF;
                NEW.submitted_at := now();
                NEW.updated_by := v_me;
                RETURN NEW;
            END IF;

            -- UPDATE
            v_mgr := {PRIV}.has_permission(OLD.organization_id, OLD.branch_id, 'complaint.manage');
            v_res := {PRIV}.has_permission(OLD.organization_id, OLD.branch_id, 'complaint.resolve');
            v_cust := {PRIV}.is_own_customer(OLD.organization_id, OLD.customer_id)
                      AND {PRIV}.has_permission_anywhere(OLD.organization_id, 'complaint.read_own');
            IF OLD.status = 'CLOSED' THEN
                RAISE EXCEPTION 'a closed complaint cannot be changed' USING ERRCODE = 'check_violation';
            END IF;
            IF (NEW.id, NEW.organization_id, NEW.branch_id, NEW.customer_id, NEW.appointment_id, NEW.service_id,
                NEW.review_id, NEW.subject, NEW.description, NEW.submitted_via, NEW.submitted_at, NEW.created_by)
               IS DISTINCT FROM
               (OLD.id, OLD.organization_id, OLD.branch_id, OLD.customer_id, OLD.appointment_id, OLD.service_id,
                OLD.review_id, OLD.subject, OLD.description, OLD.submitted_via, OLD.submitted_at, OLD.created_by) THEN
                RAISE EXCEPTION 'the submitted complaint cannot be changed' USING ERRCODE = 'check_violation';
            END IF;
            IF (NEW.priority, NEW.due_at, NEW.category_id) IS DISTINCT FROM (OLD.priority, OLD.due_at, OLD.category_id)
               AND NOT v_mgr THEN
                RAISE EXCEPTION 'only a manager can change the priority, the due date or the category'
                    USING ERRCODE = 'insufficient_privilege';
            END IF;
            IF NEW.category_id IS DISTINCT FROM OLD.category_id AND NOT EXISTS (
                SELECT 1 FROM salonos.complaint_categories c
                 WHERE c.organization_id = NEW.organization_id AND c.id = NEW.category_id AND c.is_active) THEN
                RAISE EXCEPTION 'choose an active complaint category' USING ERRCODE = 'check_violation';
            END IF;
            IF NEW.assigned_staff_id IS DISTINCT FROM OLD.assigned_staff_id THEN
                IF NOT v_mgr THEN
                    RAISE EXCEPTION 'only a manager can assign a complaint' USING ERRCODE = 'insufficient_privilege';
                END IF;
                IF NEW.assigned_staff_id IS NULL OR OLD.status IN ('RESOLVED', 'REJECTED') THEN
                    RAISE EXCEPTION 'this complaint cannot be (un)assigned now' USING ERRCODE = 'check_violation';
                END IF;
                SELECT EXISTS (
                    SELECT 1 FROM salonos.staff_branch_assignments sba
                     WHERE sba.organization_id = NEW.organization_id AND sba.staff_id = NEW.assigned_staff_id
                       AND sba.branch_id = NEW.branch_id AND sba.status = 'active') INTO v_ok;
                IF NOT v_ok THEN
                    RAISE EXCEPTION 'the staff member does not work at this complaint''s branch'
                        USING ERRCODE = 'check_violation';
                END IF;
                NEW.assigned_at := now();
                NEW.assigned_by := v_me;
            END IF;
            IF NEW.resolution_notes IS DISTINCT FROM OLD.resolution_notes
               AND NOT (v_res AND NEW.status IN ('RESOLVED', 'REJECTED') AND NEW.status <> OLD.status) THEN
                RAISE EXCEPTION 'resolution notes are written only when resolving or rejecting'
                    USING ERRCODE = 'insufficient_privilege';
            END IF;
            IF NEW.status IS DISTINCT FROM OLD.status THEN
                IF NOT EXISTS (SELECT 1 FROM (VALUES {_pairs(COMPLAINT_TRANSITIONS)}) AS t(f, t)
                                WHERE t.f = OLD.status AND t.t = NEW.status) THEN
                    RAISE EXCEPTION 'a % complaint cannot become %', OLD.status, NEW.status
                        USING ERRCODE = 'check_violation';
                END IF;
                IF NEW.status IN ('RESOLVED', 'REJECTED') THEN
                    IF NOT v_res THEN
                        RAISE EXCEPTION 'you cannot resolve or reject this complaint'
                            USING ERRCODE = 'insufficient_privilege';
                    END IF;
                    NEW.resolved_at := now();
                    NEW.resolved_by := v_me;
                ELSIF NEW.status = 'CLOSED' THEN
                    IF NOT v_mgr THEN
                        RAISE EXCEPTION 'only a manager can close a complaint'
                            USING ERRCODE = 'insufficient_privilege';
                    END IF;
                    NEW.closed_at := now();
                    NEW.closed_by := v_me;
                ELSIF NEW.status = 'REOPENED' THEN
                    IF NOT (v_mgr OR (v_cust AND OLD.status = 'RESOLVED' AND OLD.resolved_at IS NOT NULL
                            AND now() <= OLD.resolved_at
                                         + make_interval(days => {PRIV}.complaint_reopen_days(OLD.organization_id)))) THEN
                        RAISE EXCEPTION 'this complaint can no longer be reopened by the customer'
                            USING ERRCODE = 'insufficient_privilege';
                    END IF;
                    NEW.reopened_at := now();
                    NEW.reopen_count := OLD.reopen_count + 1;
                    NEW.resolved_at := NULL;
                    NEW.resolved_by := NULL;
                ELSIF OLD.status = 'WAITING_FOR_CUSTOMER' AND NEW.status = 'UNDER_REVIEW' THEN
                    IF NOT (v_mgr OR v_cust) THEN
                        RAISE EXCEPTION 'you cannot change this complaint' USING ERRCODE = 'insufficient_privilege';
                    END IF;
                ELSIF NEW.status = 'ASSIGNED' THEN
                    IF NOT v_mgr OR NEW.assigned_staff_id IS NULL THEN
                        RAISE EXCEPTION 'assigning needs a manager and a staff member'
                            USING ERRCODE = 'insufficient_privilege';
                    END IF;
                ELSIF NOT v_mgr THEN
                    RAISE EXCEPTION 'only a manager can change this complaint''s status'
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
            END IF;
            NEW.updated_by := v_me;
            RETURN NEW;
        END $$
    """)

    _x(f"""
        CREATE FUNCTION {PRIV}.complaint_history() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        BEGIN
            IF TG_OP = 'INSERT' OR NEW.status IS DISTINCT FROM OLD.status THEN
                INSERT INTO salonos.complaint_status_history
                    (organization_id, branch_id, complaint_id, from_status, to_status, actor, reason)
                VALUES (NEW.organization_id, NEW.branch_id, NEW.id,
                        CASE WHEN TG_OP = 'INSERT' THEN NULL ELSE OLD.status END, NEW.status, {me},
                        coalesce(nullif(btrim(current_setting('app.reason', true)), ''),
                                 CASE WHEN NEW.status IN ('RESOLVED', 'REJECTED') THEN NEW.resolution_notes END));
            END IF;
            RETURN NULL;
        END $$
    """)

    _x(f"""
        CREATE FUNCTION {PRIV}.guard_complaint_message() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE v_branch uuid; v_status text;
        BEGIN
            SELECT c.branch_id, c.status INTO v_branch, v_status FROM salonos.complaints c
             WHERE c.organization_id = NEW.organization_id AND c.id = NEW.complaint_id;
            IF NOT FOUND OR v_branch <> NEW.branch_id THEN
                RAISE EXCEPTION 'the message does not belong to that complaint' USING ERRCODE = 'check_violation';
            END IF;
            IF v_status = 'CLOSED' THEN
                RAISE EXCEPTION 'a closed complaint cannot receive messages' USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END $$
    """)

    _x(f"""
        CREATE FUNCTION {PRIV}.guard_append_only() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME USING ERRCODE = 'insufficient_privilege';
        END $$
    """)

    _x(f"""
        CREATE FUNCTION {PRIV}.guard_review() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            v_me uuid := {me};
            v_cust boolean; v_mod boolean;
            v_branch uuid; v_customer uuid; v_staff uuid; v_status text;
        BEGIN
            IF TG_OP = 'INSERT' THEN
                SELECT a.branch_id, a.customer_id, a.staff_id, a.status INTO v_branch, v_customer, v_staff, v_status
                  FROM salonos.appointments a
                 WHERE a.organization_id = NEW.organization_id AND a.id = NEW.appointment_id;
                IF NOT FOUND OR v_customer <> NEW.customer_id THEN
                    RAISE EXCEPTION 'you can review only your own appointments'
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
                IF v_status <> 'COMPLETED' THEN
                    RAISE EXCEPTION 'only a completed appointment can be reviewed'
                        USING ERRCODE = 'check_violation';
                END IF;
                IF NEW.service_id IS NOT NULL AND NOT EXISTS (
                    SELECT 1 FROM salonos.appointment_services s
                     WHERE s.organization_id = NEW.organization_id AND s.appointment_id = NEW.appointment_id
                       AND s.service_id = NEW.service_id) THEN
                    RAISE EXCEPTION 'the service was not part of that appointment'
                        USING ERRCODE = 'check_violation';
                END IF;
                NEW.branch_id := v_branch;
                NEW.staff_id := v_staff;
                NEW.status := 'PENDING';
                NEW.original_rating := NEW.rating;
                NEW.original_feedback := NEW.feedback;
                NEW.edit_count := 0;
                NEW.edited_at := NULL;
                NEW.withdrawn_at := NULL;
                RETURN NEW;
            END IF;

            v_cust := {PRIV}.is_own_customer(OLD.organization_id, OLD.customer_id);
            v_mod := {PRIV}.has_permission(OLD.organization_id, OLD.branch_id, 'review.moderate');
            IF (NEW.id, NEW.organization_id, NEW.branch_id, NEW.customer_id, NEW.appointment_id, NEW.service_id,
                NEW.staff_id, NEW.original_rating, NEW.original_feedback, NEW.created_by, NEW.created_at)
               IS DISTINCT FROM
               (OLD.id, OLD.organization_id, OLD.branch_id, OLD.customer_id, OLD.appointment_id, OLD.service_id,
                OLD.staff_id, OLD.original_rating, OLD.original_feedback, OLD.created_by, OLD.created_at) THEN
                RAISE EXCEPTION 'the original review cannot be changed' USING ERRCODE = 'check_violation';
            END IF;
            IF (NEW.rating, NEW.feedback) IS DISTINCT FROM (OLD.rating, OLD.feedback) THEN
                IF NOT v_cust THEN
                    RAISE EXCEPTION 'only the customer can change their review'
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
                IF OLD.withdrawn_at IS NOT NULL OR OLD.status = 'REJECTED' THEN
                    RAISE EXCEPTION 'this review can no longer be edited' USING ERRCODE = 'check_violation';
                END IF;
                IF OLD.edit_count >= 1 THEN
                    RAISE EXCEPTION 'a review can be edited only once' USING ERRCODE = 'check_violation';
                END IF;
                IF now() > OLD.created_at + interval '24 hours' THEN
                    RAISE EXCEPTION 'a review can be edited only within 24 hours'
                        USING ERRCODE = 'check_violation';
                END IF;
                NEW.edit_count := 1;
                NEW.edited_at := now();
            ELSE
                NEW.edit_count := OLD.edit_count;
                NEW.edited_at := OLD.edited_at;
            END IF;
            IF NEW.withdrawn_at IS DISTINCT FROM OLD.withdrawn_at THEN
                IF OLD.withdrawn_at IS NOT NULL OR NOT v_cust THEN
                    RAISE EXCEPTION 'only the customer can withdraw their review, once'
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
                NEW.withdrawn_at := now();
            END IF;
            IF NEW.status IS DISTINCT FROM OLD.status THEN
                IF NOT v_mod THEN
                    RAISE EXCEPTION 'only a moderator can change the moderation status'
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
                IF NOT EXISTS (SELECT 1 FROM (VALUES {_pairs(REVIEW_TRANSITIONS)}) AS t(f, t)
                                WHERE t.f = OLD.status AND t.t = NEW.status) THEN
                    RAISE EXCEPTION 'a % review cannot become %', OLD.status, NEW.status
                        USING ERRCODE = 'check_violation';
                END IF;
                IF NEW.status IN ('HIDDEN', 'FLAGGED', 'REJECTED')
                   AND coalesce(btrim(current_setting('app.reason', true)), '') = '' THEN
                    RAISE EXCEPTION 'give a reason' USING ERRCODE = 'check_violation';
                END IF;
            END IF;
            RETURN NEW;
        END $$
    """)

    _x(f"""
        CREATE FUNCTION {PRIV}.review_history() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        BEGIN
            IF TG_OP = 'INSERT' OR NEW.status IS DISTINCT FROM OLD.status THEN
                INSERT INTO salonos.review_moderation_history
                    (organization_id, branch_id, review_id, from_status, to_status, actor, reason)
                VALUES (NEW.organization_id, NEW.branch_id, NEW.id,
                        CASE WHEN TG_OP = 'INSERT' THEN NULL ELSE OLD.status END, NEW.status, {me},
                        nullif(btrim(current_setting('app.reason', true)), ''));
            END IF;
            RETURN NULL;
        END $$
    """)

    _x(f"""
        CREATE FUNCTION {PRIV}.guard_review_response() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM salonos.reviews r WHERE r.organization_id = NEW.organization_id
                              AND r.id = NEW.review_id AND r.branch_id = NEW.branch_id) THEN
                RAISE EXCEPTION 'the response does not belong to that review' USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END $$
    """)

    for fn in FUNCTIONS:
        _x(f"REVOKE ALL ON FUNCTION {PRIV}.{fn} FROM PUBLIC")
    for fn in (
        "complaint_involves_me(uuid, uuid, uuid)",
        "complaint_customer_names(uuid, uuid[])",
        "review_customer_names(uuid, uuid[])",
        "customer_login(uuid, uuid)",
    ):
        _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.{fn} TO {APP_ROLE}")


def _triggers() -> None:
    _x(f"""CREATE TRIGGER trg_organizations_feedback_seed AFTER INSERT ON salonos.organizations
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.seed_organization_feedback()""")
    _x(f"""CREATE TRIGGER trg_complaints_guard BEFORE INSERT OR UPDATE ON salonos.complaints
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_complaint()""")
    _x(f"""CREATE TRIGGER trg_complaints_history AFTER INSERT OR UPDATE ON salonos.complaints
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.complaint_history()""")
    _x(f"""CREATE TRIGGER trg_complaint_messages_guard BEFORE INSERT ON salonos.complaint_messages
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_complaint_message()""")
    _x(f"""CREATE TRIGGER trg_reviews_guard BEFORE INSERT OR UPDATE ON salonos.reviews
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_review()""")
    _x(f"""CREATE TRIGGER trg_reviews_history AFTER INSERT OR UPDATE ON salonos.reviews
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.review_history()""")
    _x(f"""CREATE TRIGGER trg_review_responses_guard BEFORE INSERT ON salonos.review_responses
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_review_response()""")
    for table in APPEND_ONLY:
        _x(f"""CREATE TRIGGER trg_{table}_append_only BEFORE UPDATE OR DELETE ON salonos.{table}
               FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_append_only()""")
    for table in TIMESTAMPED:
        _x(f"""CREATE TRIGGER trg_{table}_updated_at BEFORE UPDATE ON salonos.{table}
               FOR EACH ROW EXECUTE FUNCTION {PRIV}.set_updated_at()""")


# ----------------------------------------------------------------------------------------------- security
def _security() -> None:
    hp = f"{PRIV}.has_permission"
    hpa = f"{PRIV}.has_permission_anywhere"
    member = f"{PRIV}.is_org_member(organization_id)"
    me = f"{PRIV}.current_profile_id()"
    own = f"{PRIV}.is_own_customer(organization_id, customer_id)"

    def p(perm: str, branch: str = "branch_id") -> str:
        return f"{hp}(organization_id, {branch}, '{perm}')"

    for table in TABLES:
        _x(f"ALTER TABLE salonos.{table} ENABLE ROW LEVEL SECURITY")
        _x(f"ALTER TABLE salonos.{table} FORCE ROW LEVEL SECURITY")

    cfg = p("feedback.configure", "NULL")
    for table in ("feedback_settings", "feedback_branch_settings"):
        _policy(table, "select", using=member)
        _policy(table, "insert", check=cfg)
        _policy(table, "update", using=cfg, check=cfg)

    cat = p("complaint.category.manage", "NULL")
    _policy("complaint_categories", "select", using=member)
    _policy("complaint_categories", "insert", check=cat)
    _policy("complaint_categories", "update", using=cat, check=cat)

    # ---- complaints
    _policy(
        "complaints",
        "select",
        using=(
            f"{p('complaint.read')} OR ({own} AND {hpa}(organization_id, 'complaint.read_own')) "
            f"OR ({p('complaint.read_involved')} "
            f"AND {PRIV}.complaint_involves_me(organization_id, assigned_staff_id, appointment_id))"
        ),
    )
    _policy(
        "complaints",
        "insert",
        check=(
            f"created_by = {me} AND status = 'SUBMITTED' AND "
            f"((submitted_via = 'customer' AND {own} AND {hpa}(organization_id, 'complaint.submit')) "
            f"OR (submitted_via = 'staff' AND {p('complaint.log')}))"
        ),
    )
    managers = f"{p('complaint.manage')} OR {p('complaint.resolve')}"
    own_cust = f"{own} AND {hpa}(organization_id, 'complaint.read_own')"
    _policy(
        "complaints",
        "update",
        using=f"{managers} OR ({own_cust} AND status IN ('RESOLVED', 'WAITING_FOR_CUSTOMER'))",
        check=f"{managers} OR ({own_cust} AND status IN ('REOPENED', 'UNDER_REVIEW'))",
    )

    # ---- complaint messages
    visible = (
        "EXISTS (SELECT 1 FROM salonos.complaints c WHERE c.organization_id = complaint_messages.organization_id "
        "AND c.id = complaint_messages.complaint_id)"
    )
    mine = (
        "EXISTS (SELECT 1 FROM salonos.complaints c WHERE c.organization_id = complaint_messages.organization_id "
        f"AND c.id = complaint_messages.complaint_id AND {PRIV}.is_own_customer(c.organization_id, c.customer_id) "
        f"AND {hpa}(c.organization_id, 'complaint.read_own'))"
    )
    _policy(
        "complaint_messages",
        "select",
        using=(
            f"{visible} AND (visibility = 'customer' OR {p('complaint.manage')} "
            f"OR (author_profile_id = {me} AND {p('complaint.note')}))"
        ),
    )
    _policy(
        "complaint_messages",
        "insert",
        check=(
            f"author_profile_id = {me} AND {visible} AND ("
            f"(author_role = 'customer' AND visibility = 'customer' AND {mine}) "
            f"OR (author_role = 'staff' AND ({p('complaint.manage')} "
            f"OR (visibility = 'internal' AND {p('complaint.note')}))))"
        ),
    )
    _policy("complaint_status_history", "select", using=p("complaint.read"))

    # ---- reviews
    _policy(
        "reviews",
        "select",
        using=(
            f"{p('review.read')} OR ({own} AND {hpa}(organization_id, 'review.read_own')) "
            f"OR ({p('review.read_about_me')} AND {PRIV}.fin_own_staff(organization_id, staff_id) "
            "AND status = 'PUBLISHED' AND withdrawn_at IS NULL)"
        ),
    )
    _policy(
        "reviews",
        "insert",
        check=(
            f"created_by = {me} AND {own} AND {hpa}(organization_id, 'review.submit') AND status = 'PENDING'"
        ),
    )
    review_writers = f"{p('review.moderate')} OR ({own} AND {hpa}(organization_id, 'review.submit'))"
    _policy("reviews", "update", using=review_writers, check=review_writers)
    seen_review = (
        "EXISTS (SELECT 1 FROM salonos.reviews r WHERE r.organization_id = review_responses.organization_id "
        "AND r.id = review_responses.review_id)"
    )
    _policy("review_responses", "select", using=seen_review)
    _policy("review_responses", "insert", check=f"author_profile_id = {me} AND {p('review.respond')}")
    _policy("review_moderation_history", "select", using=p("review.read"))

    for table in TABLES:
        if table in ("complaint_status_history", "review_moderation_history"):
            _x(f"GRANT SELECT ON salonos.{table} TO {APP_ROLE}")
            continue
        _x(f"GRANT SELECT, INSERT ON salonos.{table} TO {APP_ROLE}")
        if table in UPDATE_COLUMNS:
            _x(f"GRANT UPDATE ({UPDATE_COLUMNS[table]}) ON salonos.{table} TO {APP_ROLE}")
    _x("""
        DO $$
        DECLARE r text; t text;
        BEGIN
            FOREACH r IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                    FOREACH t IN ARRAY ARRAY['feedback_settings', 'feedback_branch_settings', 'complaint_categories',
                        'reviews', 'complaints', 'complaint_messages', 'complaint_status_history',
                        'review_responses', 'review_moderation_history'] LOOP
                        EXECUTE format('REVOKE ALL ON salonos.%I FROM %I', t, r);
                    END LOOP;
                    EXECUTE format('REVOKE ALL ON ALL FUNCTIONS IN SCHEMA salonos_private FROM %I', r);
                END IF;
            END LOOP;
        END $$
    """)


def _reference_data() -> None:
    for key, description in NEW_PERMISSIONS:
        _x(f"INSERT INTO salonos.permissions (key, description) VALUES ('{key}', '{description}')")
    for role, perms in ROLE_GRANTS.items():
        for perm in perms:
            _x(f"""INSERT INTO salonos.role_permissions (role_id, permission_id)
                   SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p WHERE r.key = '{role}' AND p.key = '{perm}'""")
    # Existing organizations: their settings row and the default categories (new ones get them from the trigger).
    _x(
        "INSERT INTO salonos.feedback_settings (organization_id) SELECT id FROM salonos.organizations ON CONFLICT DO NOTHING"
    )
    for name, desc in DEFAULT_CATEGORIES:
        _x(
            f"INSERT INTO salonos.complaint_categories (organization_id, name, description) "
            f"SELECT id, '{name}', '{desc}' FROM salonos.organizations"
        )


def upgrade() -> None:
    _create_tables()
    _functions()
    _triggers()
    _security()
    _reference_data()


def downgrade() -> None:
    # Refuses when complaint or review records exist: dropping them would destroy customer feedback.
    _x("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM salonos.complaints) OR EXISTS (SELECT 1 FROM salonos.reviews)
               OR EXISTS (SELECT 1 FROM salonos.feedback_settings
                           WHERE public_review_url IS NOT NULL OR complaint_reopen_days <> 14)
               OR EXISTS (SELECT 1 FROM salonos.feedback_branch_settings) THEN
                RAISE EXCEPTION 'downgrade refused: complaint, review or feedback settings records exist';
            END IF;
        END $$
    """)
    _x("DROP TRIGGER IF EXISTS trg_organizations_feedback_seed ON salonos.organizations")
    for table in reversed(TABLES):
        _x(f"DROP TABLE IF EXISTS salonos.{table}")
    for fn in FUNCTIONS:
        _x(f"DROP FUNCTION IF EXISTS {PRIV}.{fn}")
    keys = ", ".join(f"'{p[0]}'" for p in NEW_PERMISSIONS)
    _x(
        f"DELETE FROM salonos.role_permissions WHERE permission_id IN (SELECT id FROM salonos.permissions WHERE key IN ({keys}))"
    )
    _x(f"DELETE FROM salonos.permissions WHERE key IN ({keys})")
