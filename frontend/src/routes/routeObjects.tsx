import type { ReactElement } from 'react'
import type { RouteObject } from 'react-router-dom'
import { ErrorScreen } from '@/components/feedback/ErrorScreen'
import type { RouteHandle } from '@/components/navigation/Breadcrumbs'
import { AppShell } from '@/layouts/AppShell'
import { BranchesPage } from '@/pages/BranchesPage'
import { CataloguePage } from '@/pages/catalogue/CataloguePage'
import { MappingPage } from '@/pages/catalogue/MappingPage'
import { ProductsPage } from '@/pages/products/ProductsPage'
import { TeamPage } from '@/pages/team/TeamPage'
import { BookPage } from '@/pages/customer/BookPage'
import { MyAttendancePage } from '@/pages/me/MyAttendancePage'
import { MyDayPage } from '@/pages/me/MyDayPage'
import { MyLeavePage } from '@/pages/me/MyLeavePage'
import { NotificationsPage } from '@/pages/NotificationsPage'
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
                element: <AppShell />,
                children: [
                  portalRoute('owner', 'nav.portal.owner'),
                  portalRoute('branch_manager', 'nav.portal.branch_manager'),
                  portalRoute('receptionist', 'nav.portal.receptionist'),
                  portalRoute('accountant', 'nav.portal.accountant'),
                  portalRoute('staff', 'nav.portal.staff'),
                  portalRoute('customer', 'nav.portal.customer'),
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
                  permissionRoute(paths.book, Perm.APPOINTMENT_REQUEST, 'nav.book', <BookPage />),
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
