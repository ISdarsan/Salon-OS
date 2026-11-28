"""Permission and role keys.

The *meaning* of roles (which permissions a role bundles) lives in the database
(`roles`, `permissions`, `role_permissions`), so roles can be added or changed without code
changes. These constants only name the keys that code refers to, and a test verifies that every
constant exists in the seeded database.
"""

from dataclasses import dataclass
from typing import Final
from uuid import UUID


class Perm:
    ORGANIZATION_READ: Final = "organization.read"
    ORGANIZATION_MANAGE: Final = "organization.manage"
    BRANCH_READ: Final = "branch.read"
    BRANCH_MANAGE: Final = "branch.manage"
    USER_READ: Final = "user.read"
    USER_MANAGE: Final = "user.manage"
    USER_MANAGE_STAFF: Final = "user.manage_staff"
    STAFF_CONTACT_READ: Final = "staff.contact.read"
    AUDIT_READ: Final = "audit.read"
    CATALOGUE_READ: Final = "catalogue.read"
    CATALOGUE_MANAGE: Final = "catalogue.manage"
    STAFF_READ: Final = "staff.read"
    STAFF_MANAGE: Final = "staff.manage"
    PRODUCT_READ: Final = "product.read"
    PRODUCT_MANAGE: Final = "product.manage"
    MAPPING_READ: Final = "mapping.read"
    MAPPING_MANAGE: Final = "mapping.manage"
    APPOINTMENT_READ: Final = "appointment.read"
    APPOINTMENT_CREATE: Final = "appointment.create"
    APPOINTMENT_UPDATE: Final = "appointment.update"
    APPOINTMENT_CONFIRM: Final = "appointment.confirm"
    APPOINTMENT_CANCEL: Final = "appointment.cancel"
    APPOINTMENT_ASSIGN: Final = "appointment.assign"
    APPOINTMENT_PROGRESS: Final = "appointment.progress"
    APPOINTMENT_REQUEST: Final = "appointment.request"
    SCHEDULE_READ: Final = "schedule.read"
    SCHEDULE_MANAGE: Final = "schedule.manage"
    ATTENDANCE_READ: Final = "attendance.read"
    ATTENDANCE_PUNCH: Final = "attendance.punch"
    ATTENDANCE_CORRECT: Final = "attendance.correct"
    LEAVE_READ: Final = "leave.read"
    LEAVE_REQUEST: Final = "leave.request"
    LEAVE_APPROVE: Final = "leave.approve"  # first step (Manager)
    LEAVE_FINAL: Final = "leave.final"  # final step (HR, Admin)
    LEAVE_MANAGE: Final = "leave.manage"
    NOTIFICATION_READ: Final = "notification.read"
    PRIVACY_REQUEST: Final = "privacy.request"
    PRIVACY_READ: Final = "privacy.read"
    PRIVACY_MANAGE: Final = "privacy.manage"
    CUSTOMER_LINK: Final = "customer.link"
    INVOICE_READ: Final = "invoice.read"
    INVOICE_CREATE: Final = "invoice.create"
    INVOICE_CANCEL: Final = "invoice.cancel"
    INVOICE_PRICE_OVERRIDE: Final = "invoice.price_override"
    PAYMENT_RECORD: Final = "payment.record"
    DISCOUNT_APPLY: Final = "discount.apply"
    DISCOUNT_OVERRIDE: Final = "discount.override"
    REFUND_APPROVE: Final = "refund.approve"
    REFUND_OVERRIDE: Final = "refund.override"
    MEMBERSHIP_READ: Final = "membership.read"
    MEMBERSHIP_ISSUE: Final = "membership.issue"
    MEMBERSHIP_MANAGE: Final = "membership.manage"
    CASH_RECONCILE: Final = "cash.reconcile"
    CASH_VERIFY: Final = "cash.verify"
    REPORT_FINANCIAL: Final = "report.financial"
    BILLING_CONFIGURE: Final = "billing.configure"
    # Phase 7 (inventory)
    INVENTORY_READ: Final = "inventory.read"
    INVENTORY_PRODUCT_MANAGE: Final = "inventory.product.manage"
    INVENTORY_SUPPLIER_MANAGE: Final = "inventory.supplier.manage"
    INVENTORY_PURCHASE_CREATE: Final = "inventory.purchase.create"
    INVENTORY_RECEIVE: Final = "inventory.receive"
    INVENTORY_ADJUST: Final = "inventory.adjust"
    INVENTORY_CONSUME: Final = "inventory.consume"
    INVENTORY_CONSUME_OWN: Final = "inventory.consume.own"
    INVENTORY_CONSUME_REVIEW: Final = "inventory.consume.review"
    INVENTORY_TRANSFER: Final = "inventory.transfer"
    INVENTORY_IMPORT_PREVIEW: Final = "inventory.import.preview"
    INVENTORY_IMPORT_APPROVE: Final = "inventory.import.approve"
    INVENTORY_REPORT: Final = "inventory.report"
    # Phase 8 (payroll, advances, expenses, financial settings)
    PAYROLL_READ: Final = "payroll.read"
    PAYROLL_READ_OWN: Final = "payroll.read_own"
    SALARY_MANAGE: Final = "salary.manage"
    SALARY_DRAFT: Final = "salary.draft"
    PAYROLL_RESOLVE_DAY: Final = "payroll.resolve_day"
    PAYROLL_GENERATE: Final = "payroll.generate"
    PAYROLL_REVIEW: Final = "payroll.review"
    PAYROLL_APPROVE: Final = "payroll.approve"
    PAYROLL_FINALIZE: Final = "payroll.finalize"
    PAYROLL_PAY: Final = "payroll.pay"
    ADVANCE_REQUEST: Final = "advance.request"
    ADVANCE_READ: Final = "advance.read"
    ADVANCE_APPROVE: Final = "advance.approve"
    ADVANCE_REVIEW: Final = "advance.review"
    ADVANCE_PAY: Final = "advance.pay"
    EXPENSE_CREATE: Final = "expense.create"
    EXPENSE_READ: Final = "expense.read"
    EXPENSE_VERIFY: Final = "expense.verify"
    EXPENSE_APPROVE_ANY: Final = "expense.approve_any"
    EXPENSE_PAY: Final = "expense.pay"
    EXPENSE_CATEGORY_MANAGE: Final = "expense.category.manage"
    FINANCE_CONFIGURE: Final = "finance.configure"
    INVENTORY_CONFIGURE: Final = "inventory.configure"
    # Phase 9 (complaints and reviews)
    COMPLAINT_SUBMIT: Final = "complaint.submit"
    COMPLAINT_READ_OWN: Final = "complaint.read_own"
    COMPLAINT_LOG: Final = "complaint.log"
    COMPLAINT_READ: Final = "complaint.read"
    COMPLAINT_READ_INVOLVED: Final = "complaint.read_involved"
    COMPLAINT_MANAGE: Final = "complaint.manage"
    COMPLAINT_RESOLVE: Final = "complaint.resolve"
    COMPLAINT_NOTE: Final = "complaint.note"
    COMPLAINT_CATEGORY_MANAGE: Final = "complaint.category.manage"
    COMPLAINT_ESCALATION: Final = "complaint.escalation"
    REVIEW_SUBMIT: Final = "review.submit"
    REVIEW_READ_OWN: Final = "review.read_own"
    REVIEW_READ: Final = "review.read"
    REVIEW_READ_ABOUT_ME: Final = "review.read_about_me"
    REVIEW_MODERATE: Final = "review.moderate"
    REVIEW_INVITE: Final = "review.invite"
    REVIEW_RESPOND: Final = "review.respond"
    FEEDBACK_CONFIGURE: Final = "feedback.configure"
    CHURN_VIEW: Final = "churn.view"
    MARKETING_SEND: Final = "marketing.send"

    REPORT_OPERATIONS: Final = "report.operations"
    REPORT_STAFF: Final = "report.staff"
    REPORT_READ_OWN: Final = "report.read_own"
    REPORT_EXPORT: Final = "report.export"
    REPORT_INSIGHTS: Final = "report.insights"
    REPORT_CONFIGURE: Final = "report.configure"
    # Phase 12 (agent runtime foundation)
    AGENT_READ: Final = "agent.read"
    AGENT_RUN: Final = "agent.run"
    AGENT_APPROVE: Final = "agent.approve"
    AGENT_CONFIGURE: Final = "agent.configure"


class RoleKey:
    OWNER: Final = "owner"
    BRANCH_MANAGER: Final = "branch_manager"
    ACCOUNTANT: Final = "accountant"
    RECEPTIONIST: Final = "receptionist"
    STAFF: Final = "staff"
    CUSTOMER: Final = "customer"
    DELEGATE_STAFF_ADMIN: Final = "delegate_staff_admin"
    FRONT_DESK: Final = "front_desk"
    # Technical permission add-ons (migration 0014): never business roles, never shown in role pickers.
    ADDON_BILLING_DESK: Final = "addon_billing_desk"
    ADDON_BOOKING_DESK: Final = "addon_booking_desk"
    ADDON_FINANCIAL_REPORTS: Final = "addon_financial_reports"
    ADDON_HR: Final = "addon_hr"
    ADDON_ACCOUNTANT: Final = "addon_accountant"


ADDON_ROLE_KEYS: Final = (
    RoleKey.ADDON_BILLING_DESK,
    RoleKey.ADDON_BOOKING_DESK,
    RoleKey.ADDON_FINANCIAL_REPORTS,
    RoleKey.ADDON_HR,
    RoleKey.ADDON_ACCOUNTANT,
)


@dataclass(frozen=True)
class Grant:
    """One active membership with its role's permissions resolved.

    branch_id None means the grant is organization-wide.
    """

    organization_id: UUID
    branch_id: UUID | None
    role_key: str
    permissions: frozenset[str]

    def allows(self, permission: str, organization_id: UUID, branch_id: UUID | None) -> bool:
        """Mirror of the SQL function salonos_private.has_permission (kept in sync by tests)."""
        if self.organization_id != organization_id or permission not in self.permissions:
            return False
        if branch_id is None:
            # Organization-level check: only organization-wide grants qualify.
            return self.branch_id is None
        return self.branch_id is None or self.branch_id == branch_id
