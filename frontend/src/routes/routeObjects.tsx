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
import { PrivacyPage } from '@/pages/portal/PrivacyPage'
import { ProfilePage } from '@/pages/portal/ProfilePage'
import { ServicesPage } from '@/pages/portal/ServicesPage'
import { MyAttendancePage } from '@/pages/me/MyAttendancePage'
import { MyDayPage } from '@/pages/me/MyDayPage'
import { MyLeavePage } from '@/pages/me/MyLeavePage'
import { NotificationsPage } from '@/pages/NotificationsPage'
import { BillingSettingsPage } from '@/pages/billing/BillingSettingsPage'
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
import { RegisterPage } from '@/pages/auth/RegisterPage'
import { NoAccessPage } from '@/pages/NoAccessPage'
import { NotFoundPage } from '@/pages/NotFoundPage'
import { PortalHomePage } from '@/pages/PortalHomePage'
import { UnauthorizedPage } from '@/pages/UnauthorizedPage'
import { PORTAL_PATHS, Perm, type RoleKey } from '@/lib/permissions'
import { AuthenticatedRoot } from './AuthenticatedRoot'
import { PublicOnly, RequireMembership, RequirePermission, RequireRole, RoleRedirect } from './guards'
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

export const routeObjects: RouteObject[] = [
  {
    errorElement: <ErrorScreen />,
    children: [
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
                    ],
                  },
                ],
              },
              {
                element: <AppShell />,
                children: [
                  portalRoute('owner', 'nav.portal.owner'),
                  portalRoute('branch_manager', 'nav.portal.branch_manager'),
                  portalRoute('receptionist', 'nav.portal.receptionist'),
                  portalRoute('accountant', 'nav.portal.accountant'),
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
                  permissionRoute(paths.myDay, Perm.APPOINTMENT_PROGRESS, 'nav.myDay', <MyDayPage />),
                  permissionRoute(paths.myAttendance, Perm.ATTENDANCE_PUNCH, 'nav.myAttendance', <MyAttendancePage />),
                  permissionRoute(paths.myLeave, Perm.LEAVE_REQUEST, 'nav.myLeave', <MyLeavePage />),
                  permissionRoute(paths.customerPortal, Perm.CUSTOMER_LINK, 'nav.customerPortal', <PortalAdminPage />),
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
