"""SQLAlchemy ORM models. Importing this package registers every model on Base.metadata."""

from app.models.audit_log import AuditLog
from app.models.billing import (
    BillingSettings,
    BranchTaxSettings,
    CashReconciliation,
    Invoice,
    InvoiceCounter,
    InvoiceLine,
    MembershipCard,
    Payment,
)
from app.models.branch import Branch
from app.models.catalogue import BranchVariantOverride, Service, ServiceCategory, ServiceVariant
from app.models.membership import Membership
from app.models.organization import Organization
from app.models.portal import (
    ConsentVersion,
    CustomerConsent,
    CustomerLinkCandidate,
    CustomerLinkRequest,
    OrganizationPortalSettings,
    PrivacyRequest,
    PrivacyRequestEvent,
)
from app.models.product import Product, ProductGroup, ProductGroupMember, ServiceProductMapping
from app.models.role import Permission, Role, RolePermission
from app.models.scheduling import (
    Appointment,
    AppointmentInternalNote,
    AppointmentService,
    AppointmentStatusHistory,
    AttendanceCorrection,
    AttendanceRecord,
    Customer,
    LeaveRequest,
    LeaveType,
    Notification,
    StaffSchedule,
    StaffScheduleBreak,
    StaffScheduleOverride,
)
from app.models.staff import StaffBranchAssignment, StaffDesignation, StaffMember, StaffServiceSkill
from app.models.user_profile import UserProfile

__all__ = [
    "BillingSettings",
    "BranchTaxSettings",
    "CashReconciliation",
    "Invoice",
    "InvoiceCounter",
    "InvoiceLine",
    "MembershipCard",
    "Payment",
    "ConsentVersion",
    "CustomerConsent",
    "CustomerLinkCandidate",
    "CustomerLinkRequest",
    "OrganizationPortalSettings",
    "PrivacyRequest",
    "PrivacyRequestEvent",
    "Appointment",
    "AppointmentInternalNote",
    "AppointmentService",
    "AppointmentStatusHistory",
    "AttendanceCorrection",
    "AttendanceRecord",
    "Customer",
    "LeaveRequest",
    "LeaveType",
    "Notification",
    "StaffSchedule",
    "StaffScheduleBreak",
    "StaffScheduleOverride",
    "AuditLog",
    "Branch",
    "BranchVariantOverride",
    "Membership",
    "Organization",
    "Permission",
    "Product",
    "ProductGroup",
    "ProductGroupMember",
    "Role",
    "RolePermission",
    "Service",
    "ServiceCategory",
    "ServiceProductMapping",
    "ServiceVariant",
    "StaffBranchAssignment",
    "StaffDesignation",
    "StaffMember",
    "StaffServiceSkill",
    "UserProfile",
]
