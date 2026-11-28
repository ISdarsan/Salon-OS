import type { ReactElement } from 'react'
import { Navigate, type RouteObject } from 'react-router-dom'
import { ErrorScreen } from '@/components/feedback/ErrorScreen'
import type { RouteHandle } from '@/components/navigation/Breadcrumbs'
import { AppShell } from '@/layouts/AppShell'
import { BranchesPage } from '@/pages/BranchesPage'
import { CataloguePage } from '@/pages/catalogue/CataloguePage'
import { MappingPage } from '@/pages/catalogue/MappingPage'
import { ProductsPage } from '@/pages/products/ProductsPage'
import { TeamPage } from '@/pages/team/TeamPage'
import { AppointmentsPage, HistoryPage } from '@/pages/portal/AppointmentsPage'
import { BookPage } from '@/pages/portal/BookPage'
import { CustomerHomePage } from '@/pages/portal/CustomerHomePage'
import { CustomerLayout } from '@/pages/portal/CustomerLayout'
import { PortalAdminPage } from '@/pages/portal/PortalAdminPage'
import { AddonsPage } from '@/pages/access/AddonsPage'
import { LegacyAccountsPage } from '@/pages/access/LegacyAccountsPage'
import { UsersAccessPage } from '@/pages/access/UsersAccessPage'
import { AdvancesPage } from '@/pages/finance/AdvancesPage'
import { ExpensesPage } from '@/pages/finance/ExpensesPage'
import { ExpenseCategoriesPage, FinanceSettingsPage } from '@/pages/finance/FinanceAdminPages'
import { FinanceDashboardPage } from '@/pages/finance/FinanceDashboardPage'
import { MyAdvancesPage, MyPayslipsPage } from '@/pages/finance/MyFinancePages'
import { PayrollPage } from '@/pages/finance/PayrollPage'
import { PayrollRunPage } from '@/pages/finance/PayrollRunPage'
import { SalariesPage } from '@/pages/finance/SalariesPage'
import { PrivacyPage } from '@/pages/portal/PrivacyPage'
import { FeedbackPage } from '@/pages/portal/FeedbackPage'
import { ComplaintsPage } from '@/pages/feedback/ComplaintsPage'
import { FeedbackSettingsPage } from '@/pages/feedback/FeedbackSettingsPage'
import { AgentProposalsPage } from '@/pages/agents/AgentProposalsPage'
import { AgentRunPage } from '@/pages/agents/AgentRunPage'
import { AgentsPage } from '@/pages/agents/AgentsPage'
import { KpiPage } from '@/pages/demo/KpiPage'
import { ScenarioCasePage } from '@/pages/demo/ScenarioCasePage'
import { ScenarioCasesPage } from '@/pages/demo/ScenarioCasesPage'
import { ShelfPage } from '@/pages/demo/ShelfPage'
import { ShelfPhotoPage } from '@/pages/demo/ShelfPhotoPage'
import { ReviewsPage } from '@/pages/feedback/ReviewsPage'
import { ProfilePage } from '@/pages/portal/ProfilePage'
import { ServicesPage } from '@/pages/portal/ServicesPage'
import { MyAttendancePage } from '@/pages/me/MyAttendancePage'
import { MyDayPage } from '@/pages/me/MyDayPage'
import { MyLeavePage } from '@/pages/me/MyLeavePage'
import { NotificationsPage } from '@/pages/NotificationsPage'
import { BillingSettingsPage } from '@/pages/billing/BillingSettingsPage'
import { AdjustmentsPage, OutwardPage } from '@/pages/inventory/StockEntryPage'
import { ConsumptionPage } from '@/pages/inventory/ConsumptionPage'
import { ExpiryPage } from '@/pages/inventory/ExpiryPage'
import { ImportPage } from '@/pages/inventory/ImportPage'
import { InventorySettingsPage } from '@/pages/inventory/InventorySettingsPage'
import { InwardPage } from '@/pages/inventory/InwardPage'
import { OverviewPage } from '@/pages/inventory/OverviewPage'
import { ProductDetailPage } from '@/pages/inventory/ProductDetailPage'
import { InventoryProductsPage } from '@/pages/inventory/ProductsPage'
import { PurchasingPage } from '@/pages/inventory/PurchasingPage'
import { ReportsPage } from '@/pages/inventory/ReportsPage'
import { SuppliersPage } from '@/pages/inventory/SuppliersPage'
import { TransfersPage } from '@/pages/inventory/TransfersPage'
import { CollectionsPage } from '@/pages/billing/CollectionsPage'
import { InvoicesPage } from '@/pages/billing/InvoicesPage'
import { MembershipPage } from '@/pages/billing/MembershipPage'
import { PosPage } from '@/pages/billing/PosPage'
import { BookingRequestsPage } from '@/pages/schedule/BookingRequestsPage'
import { SchedulePage } from '@/pages/schedule/SchedulePage'
import { WalkInsPage } from '@/pages/schedule/WalkInsPage'
import { AttendanceOverviewPage } from '@/pages/workforce/AttendanceOverviewPage'
import { LeaveApprovalsPage } from '@/pages/workforce/LeaveApprovalsPage'
import { StaffSchedulesPage } from '@/pages/workforce/StaffSchedulesPage'
import { LoginPage } from '@/pages/auth/LoginPage'
import { ManageBookingPage } from '@/pages/public/ManageBookingPage'
import { PublicBookingPage } from '@/pages/public/PublicBookingPage'
import { ReviewPage } from '@/pages/public/ReviewPage'
import { RegisterPage } from '@/pages/auth/RegisterPage'
import { NoAccessPage } from '@/pages/NoAccessPage'
import { NotFoundPage } from '@/pages/NotFoundPage'
import { PortalHomePage } from '@/pages/PortalHomePage'
import { UnauthorizedPage } from '@/pages/UnauthorizedPage'
import { LEGACY_PORTAL_REDIRECTS, PORTAL_PATHS, Perm, type RoleKey } from '@/lib/permissions'
import {
  AppointmentsReportRoute,
  CustomersReportRoute,
  ExperienceReportRoute,
  FinancialReportRoute,
  InsightsRoute,
  InventoryReportRoute,
  MyPerformanceRoute,
  ReportsOverviewRoute,
  StaffReportRoute,
} from './reportPages'
import { AuthenticatedRoot } from './AuthenticatedRoot'
import {
  PublicOnly,
  RequireAnyPermission,
  RequireMembership,
  RequirePermission,
  RequireRole,
  RoleRedirect,
} from './guards'
import { paths } from './paths'

const handle = (crumb: RouteHandle['crumb']): RouteHandle => ({ crumb })

/** One foundation workspace per role. Business screens are added inside these in later phases. */
function portalRoute(role: RoleKey, crumb: NonNullable<RouteHandle['crumb']>): RouteObject {
  return {
    path: PORTAL_PATHS[role],
    element: <RequireRole roles={[role]} />,
    handle: handle(crumb),
    children: [{ index: true, element: <PortalHomePage role={role} /> }],
  }
}

/** A page that needs one permission (the API and RLS re-check every request). */
function permissionRoute(
  path: string,
  permission: string,
  crumb: NonNullable<RouteHandle['crumb']>,
  element: ReactElement,
): RouteObject {
  return {
    path,
    element: <RequirePermission permission={permission} />,
    handle: handle(crumb),
    children: [{ index: true, element }],
  }
}

function anyPermissionRoute(
  path: string,
  permissions: readonly string[],
  crumb: NonNullable<RouteHandle['crumb']>,
  element: ReactElement,
): RouteObject {
  return {
    path,
    element: <RequireAnyPermission permissions={permissions} />,
    handle: handle(crumb),
    children: [{ index: true, element }],
  }
}

const EMPLOYEE_ROLES: readonly RoleKey[] = ['staff', 'branch_manager', 'hr', 'accountant']

function employeePermissionRoute(
  path: string,
  permission: string,
  crumb: NonNullable<RouteHandle['crumb']>,
  element: ReactElement,
): RouteObject {
  return {
    path,
    element: <RequireRole roles={EMPLOYEE_ROLES} />,
    handle: handle(crumb),
    children: [
      {
        element: <RequirePermission permission={permission} />,
        children: [{ index: true, element }],
      },
    ],
  }
}

export const routeObjects: RouteObject[] = [
  {
    errorElement: <ErrorScreen />,
    children: [
      // Open to anyone, signed in or not: the salon's own booking page and the private links it sends.
      { path: paths.publicBook, element: <PublicBookingPage /> },
      { path: paths.manageBooking, element: <ManageBookingPage /> },
      { path: paths.publicReview, element: <ReviewPage /> },
      {
        element: <PublicOnly />,
        children: [
          { path: paths.login, element: <LoginPage /> },
          { path: paths.register, element: <RegisterPage /> },
        ],
      },
      {
        element: <AuthenticatedRoot />,
        children: [
          { path: paths.noAccess, element: <NoAccessPage /> },
          {
            element: <RequireMembership />,
            children: [
              { index: true, element: <RoleRedirect /> },
              {
                // The customer's own light shell: no staff navigation, no branch switcher.
                path: PORTAL_PATHS.customer,
                element: <RequireRole roles={['customer']} />,
                children: [
                  {
                    element: <CustomerLayout />,
                    children: [
                      { index: true, element: <CustomerHomePage /> },
                      { path: 'services', element: <ServicesPage /> },
                      { path: 'book', element: <BookPage /> },
                      { path: 'appointments', element: <AppointmentsPage /> },
                      { path: 'history', element: <HistoryPage /> },
                      { path: 'profile', element: <ProfilePage /> },
                      { path: 'privacy', element: <PrivacyPage /> },
                      { path: 'feedback', element: <FeedbackPage /> },
                    ],
                  },
                ],
              },
              {
                element: <AppShell />,
                children: [
                  portalRoute('owner', 'nav.portal.owner'),
                  portalRoute('branch_manager', 'nav.portal.branch_manager'),
                  portalRoute('hr', 'nav.portal.hr'),
                  portalRoute('accountant', 'nav.portal.accountant'),
                  ...LEGACY_PORTAL_REDIRECTS.map((from) => ({
                    path: from,
                    element: <Navigate to={paths.branches} replace />,
                  })),
                  portalRoute('staff', 'nav.portal.staff'),
                  {
                    path: paths.branches,
                    element: <RequirePermission permission={Perm.BRANCH_READ} />,
                    handle: handle('nav.branches'),
                    children: [{ index: true, element: <BranchesPage /> }],
                  },
                  {
                    path: paths.catalogue,
                    element: <RequirePermission permission={Perm.CATALOGUE_READ} />,
                    handle: handle('nav.catalogue'),
                    children: [
                      { index: true, element: <CataloguePage /> },
                      {
                        path: ':serviceId/mapping',
                        element: <RequirePermission permission={Perm.MAPPING_READ} />,
                        handle: handle('nav.mapping'),
                        children: [{ index: true, element: <MappingPage /> }],
                      },
                    ],
                  },
                  {
                    path: paths.team,
                    element: <RequirePermission permission={Perm.STAFF_READ} />,
                    handle: handle('nav.team'),
                    children: [{ index: true, element: <TeamPage /> }],
                  },
                  {
                    path: paths.products,
                    element: <RequirePermission permission={Perm.PRODUCT_READ} />,
                    handle: handle('nav.products'),
                    children: [{ index: true, element: <ProductsPage /> }],
                  },
                  permissionRoute(paths.schedule, Perm.APPOINTMENT_READ, 'nav.schedule', <SchedulePage />),
                  permissionRoute(paths.bookings, Perm.APPOINTMENT_CONFIRM, 'nav.bookings', <BookingRequestsPage />),
                  permissionRoute(paths.walkIns, Perm.APPOINTMENT_CREATE, 'nav.walkIns', <WalkInsPage />),
                  permissionRoute(
                    paths.staffSchedules,
                    Perm.SCHEDULE_READ,
                    'nav.staffSchedules',
                    <StaffSchedulesPage />,
                  ),
                  permissionRoute(paths.attendance, Perm.ATTENDANCE_READ, 'nav.attendance', <AttendanceOverviewPage />),
                  permissionRoute(paths.leaveApprovals, Perm.LEAVE_READ, 'nav.leaveApprovals', <LeaveApprovalsPage />),
                  employeePermissionRoute(paths.myDay, Perm.APPOINTMENT_PROGRESS, 'nav.myDay', <MyDayPage />),
                  employeePermissionRoute(
                    paths.myAttendance,
                    Perm.ATTENDANCE_PUNCH,
                    'nav.myAttendance',
                    <MyAttendancePage />,
                  ),
                  employeePermissionRoute(paths.myLeave, Perm.LEAVE_REQUEST, 'nav.myLeave', <MyLeavePage />),
                  permissionRoute(paths.customerPortal, Perm.CUSTOMER_LINK, 'nav.customerPortal', <PortalAdminPage />),
                  permissionRoute(paths.access, Perm.USER_MANAGE_STAFF, 'access.nav.title', <UsersAccessPage />),
                  permissionRoute(paths.accessLegacy, Perm.USER_MANAGE, 'access.nav.legacy', <LegacyAccountsPage />),
                  permissionRoute(paths.accessAddons, Perm.USER_MANAGE, 'access.nav.addons', <AddonsPage />),
                  anyPermissionRoute(
                    paths.finance,
                    [Perm.EXPENSE_READ, Perm.PAYROLL_READ, Perm.ADVANCE_READ],
                    'finance.nav.dashboard',
                    <FinanceDashboardPage />,
                  ),
                  permissionRoute(
                    paths.financeSettings,
                    Perm.FINANCE_CONFIGURE,
                    'finance.nav.settings',
                    <FinanceSettingsPage />,
                  ),
                  permissionRoute(paths.payroll, Perm.PAYROLL_READ, 'finance.nav.payroll', <PayrollPage />),
                  permissionRoute(paths.payrollRun, Perm.PAYROLL_READ, 'finance.nav.payroll', <PayrollRunPage />),
                  anyPermissionRoute(
                    paths.salaries,
                    [Perm.PAYROLL_READ, Perm.SALARY_MANAGE],
                    'finance.nav.salaries',
                    <SalariesPage />,
                  ),
                  permissionRoute(paths.advances, Perm.ADVANCE_READ, 'finance.nav.advances', <AdvancesPage />),
                  employeePermissionRoute(
                    paths.myAdvances,
                    Perm.ADVANCE_REQUEST,
                    'finance.nav.myAdvances',
                    <MyAdvancesPage />,
                  ),
                  employeePermissionRoute(
                    paths.myPayroll,
                    Perm.PAYROLL_READ_OWN,
                    'finance.nav.myPayroll',
                    <MyPayslipsPage />,
                  ),
                  anyPermissionRoute(
                    paths.expenses,
                    [Perm.EXPENSE_READ, Perm.EXPENSE_CREATE, Perm.EXPENSE_APPROVE, Perm.EXPENSE_APPROVE_ANY],
                    'finance.nav.expenses',
                    <ExpensesPage />,
                  ),
                  permissionRoute(
                    paths.expenseCategories,
                    Perm.EXPENSE_CATEGORY_MANAGE,
                    'finance.nav.categories',
                    <ExpenseCategoriesPage />,
                  ),
                  anyPermissionRoute(
                    paths.complaints,
                    [Perm.COMPLAINT_READ, Perm.COMPLAINT_READ_INVOLVED],
                    'feedback.nav.complaints',
                    <ComplaintsPage />,
                  ),
                  anyPermissionRoute(
                    paths.reviews,
                    [Perm.REVIEW_READ, Perm.REVIEW_READ_ABOUT_ME],
                    'feedback.nav.reviews',
                    <ReviewsPage />,
                  ),
                  permissionRoute(
                    paths.feedbackSettings,
                    Perm.FEEDBACK_CONFIGURE,
                    'feedback.nav.settings',
                    <FeedbackSettingsPage />,
                  ),
                  anyPermissionRoute(
                    paths.reports,
                    [
                      Perm.REPORT_FINANCIAL,
                      Perm.REPORT_OPERATIONS,
                      Perm.REPORT_STAFF,
                      Perm.REPORT_READ_OWN,
                      Perm.REPORT_INSIGHTS,
                      Perm.INVENTORY_REPORT,
                      Perm.REVIEW_READ,
                    ],
                    'reports.nav.overview',
                    <ReportsOverviewRoute />,
                  ),
                  permissionRoute(
                    paths.reportsFinancial,
                    Perm.REPORT_FINANCIAL,
                    'reports.nav.financial',
                    <FinancialReportRoute />,
                  ),
                  permissionRoute(
                    paths.reportsAppointments,
                    Perm.REPORT_OPERATIONS,
                    'reports.nav.appointments',
                    <AppointmentsReportRoute />,
                  ),
                  permissionRoute(
                    paths.reportsCustomers,
                    Perm.REPORT_OPERATIONS,
                    'reports.nav.customers',
                    <CustomersReportRoute />,
                  ),
                  permissionRoute(
                    paths.reportsInventory,
                    Perm.INVENTORY_REPORT,
                    'reports.nav.inventory',
                    <InventoryReportRoute />,
                  ),
                  permissionRoute(paths.reportsStaff, Perm.REPORT_STAFF, 'reports.nav.staff', <StaffReportRoute />),
                  permissionRoute(
                    paths.reportsExperience,
                    Perm.REVIEW_READ,
                    'reports.nav.experience',
                    <ExperienceReportRoute />,
                  ),
                  employeePermissionRoute(
                    paths.reportsMine,
                    Perm.REPORT_READ_OWN,
                    'reports.nav.mine',
                    <MyPerformanceRoute />,
                  ),
                  permissionRoute(
                    paths.reportsInsights,
                    Perm.REPORT_INSIGHTS,
                    'reports.nav.insights',
                    <InsightsRoute />,
                  ),
                  anyPermissionRoute(
                    paths.agents,
                    [Perm.AGENT_READ, Perm.AGENT_RUN],
                    'agents.nav.overview',
                    <AgentsPage />,
                  ),
                  permissionRoute(
                    paths.agentProposals,
                    Perm.AGENT_APPROVE,
                    'agents.nav.proposals',
                    <AgentProposalsPage />,
                  ),
                  anyPermissionRoute(
                    paths.agentRun,
                    [Perm.AGENT_READ, Perm.AGENT_RUN],
                    'agents.nav.run',
                    <AgentRunPage />,
                  ),
                  permissionRoute(paths.shelf, Perm.INVENTORY_READ, 'demo.nav.shelf', <ShelfPage />),
                  permissionRoute(paths.shelfPhoto, Perm.INVENTORY_READ, 'demo.nav.shelf', <ShelfPhotoPage />),
                  anyPermissionRoute(
                    paths.cases,
                    [Perm.AGENT_READ, Perm.AGENT_RUN],
                    'demo.nav.cases',
                    <ScenarioCasesPage />,
                  ),
                  anyPermissionRoute(
                    paths.scenarioCase,
                    [Perm.AGENT_READ, Perm.AGENT_RUN],
                    'demo.nav.cases',
                    <ScenarioCasePage />,
                  ),
                  anyPermissionRoute(paths.kpis, [Perm.AGENT_READ, Perm.AGENT_RUN], 'demo.nav.kpis', <KpiPage />),
                  permissionRoute(paths.pos, Perm.INVOICE_CREATE, 'billing.nav.newBill', <PosPage />),
                  permissionRoute(paths.invoices, Perm.INVOICE_READ, 'billing.nav.invoices', <InvoicesPage />),
                  permissionRoute(
                    paths.memberships,
                    Perm.MEMBERSHIP_ISSUE,
                    'billing.nav.memberships',
                    <MembershipPage />,
                  ),
                  permissionRoute(
                    paths.collections,
                    Perm.REPORT_FINANCIAL,
                    'billing.nav.collections',
                    <CollectionsPage />,
                  ),
                  permissionRoute(
                    paths.billingSettings,
                    Perm.BILLING_CONFIGURE,
                    'billing.nav.settings',
                    <BillingSettingsPage />,
                  ),
                  permissionRoute(paths.inventory, Perm.INVENTORY_READ, 'inventory.nav.overview', <OverviewPage />),
                  permissionRoute(
                    paths.inventoryProducts,
                    Perm.INVENTORY_READ,
                    'inventory.nav.products',
                    <InventoryProductsPage mode="catalogue" />,
                  ),
                  permissionRoute(
                    paths.inventoryProduct,
                    Perm.INVENTORY_READ,
                    'inventory.nav.products',
                    <ProductDetailPage />,
                  ),
                  permissionRoute(
                    paths.inventoryStock,
                    Perm.INVENTORY_READ,
                    'inventory.nav.stock',
                    <InventoryProductsPage mode="stock" />,
                  ),
                  permissionRoute(
                    paths.inventoryInward,
                    Perm.INVENTORY_RECEIVE,
                    'inventory.nav.inward',
                    <InwardPage />,
                  ),
                  permissionRoute(
                    paths.inventoryOutward,
                    Perm.INVENTORY_ADJUST,
                    'inventory.nav.outward',
                    <OutwardPage />,
                  ),
                  permissionRoute(
                    paths.inventoryAdjustments,
                    Perm.INVENTORY_ADJUST,
                    'inventory.nav.adjustments',
                    <AdjustmentsPage />,
                  ),
                  permissionRoute(
                    paths.inventoryConsumption,
                    Perm.INVENTORY_CONSUME,
                    'inventory.nav.consumption',
                    <ConsumptionPage />,
                  ),
                  permissionRoute(
                    paths.inventorySuppliers,
                    Perm.INVENTORY_READ,
                    'inventory.nav.suppliers',
                    <SuppliersPage />,
                  ),
                  permissionRoute(
                    paths.inventoryPurchasing,
                    Perm.INVENTORY_PURCHASE_CREATE,
                    'inventory.nav.purchasing',
                    <PurchasingPage />,
                  ),
                  permissionRoute(
                    paths.inventoryTransfers,
                    Perm.INVENTORY_TRANSFER,
                    'inventory.nav.transfers',
                    <TransfersPage />,
                  ),
                  permissionRoute(paths.inventoryExpiry, Perm.INVENTORY_READ, 'inventory.nav.expiry', <ExpiryPage />),
                  permissionRoute(
                    paths.inventoryImport,
                    Perm.INVENTORY_IMPORT_PREVIEW,
                    'inventory.nav.import',
                    <ImportPage />,
                  ),
                  permissionRoute(
                    paths.inventoryReports,
                    Perm.INVENTORY_REPORT,
                    'inventory.nav.reports',
                    <ReportsPage />,
                  ),
                  permissionRoute(
                    paths.inventorySettings,
                    Perm.INVENTORY_CONFIGURE,
                    'inventory.nav.settings',
                    <InventorySettingsPage />,
                  ),
                  { path: paths.book, element: <Navigate to="/customer/book" replace /> },
                  permissionRoute(
                    paths.notifications,
                    Perm.NOTIFICATION_READ,
                    'nav.notifications',
                    <NotificationsPage />,
                  ),
                  { path: paths.unauthorized, element: <UnauthorizedPage /> },
                ],
              },
            ],
          },
        ],
      },
      { path: '*', element: <NotFoundPage /> },
    ],
  },
]
