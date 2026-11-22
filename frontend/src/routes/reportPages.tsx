import { lazy, Suspense } from 'react'
import { LoadingScreen } from '@/components/feedback/LoadingScreen'

// Report screens are loaded on demand so the main bundle does not grow (the charts are part of these chunks).

const ReportsOverviewLazy = lazy(() =>
  import('@/pages/reports/ReportsOverviewPage').then((m) => ({ default: m.ReportsOverviewPage })),
)
export function ReportsOverviewRoute() {
  return (
    <Suspense fallback={<LoadingScreen />}>
      <ReportsOverviewLazy />
    </Suspense>
  )
}

const FinancialReportLazy = lazy(() =>
  import('@/pages/reports/FamilyPages').then((m) => ({ default: m.FinancialReportPage })),
)
export function FinancialReportRoute() {
  return (
    <Suspense fallback={<LoadingScreen />}>
      <FinancialReportLazy />
    </Suspense>
  )
}

const AppointmentsReportLazy = lazy(() =>
  import('@/pages/reports/FamilyPages').then((m) => ({ default: m.AppointmentsReportPage })),
)
export function AppointmentsReportRoute() {
  return (
    <Suspense fallback={<LoadingScreen />}>
      <AppointmentsReportLazy />
    </Suspense>
  )
}

const CustomersReportLazy = lazy(() =>
  import('@/pages/reports/FamilyPages').then((m) => ({ default: m.CustomersReportPage })),
)
export function CustomersReportRoute() {
  return (
    <Suspense fallback={<LoadingScreen />}>
      <CustomersReportLazy />
    </Suspense>
  )
}

const InventoryReportLazy = lazy(() =>
  import('@/pages/reports/FamilyPages').then((m) => ({ default: m.InventoryReportPage })),
)
export function InventoryReportRoute() {
  return (
    <Suspense fallback={<LoadingScreen />}>
      <InventoryReportLazy />
    </Suspense>
  )
}

const StaffReportLazy = lazy(() => import('@/pages/reports/FamilyPages').then((m) => ({ default: m.StaffReportPage })))
export function StaffReportRoute() {
  return (
    <Suspense fallback={<LoadingScreen />}>
      <StaffReportLazy />
    </Suspense>
  )
}

const ExperienceReportLazy = lazy(() =>
  import('@/pages/reports/FamilyPages').then((m) => ({ default: m.ExperienceReportPage })),
)
export function ExperienceReportRoute() {
  return (
    <Suspense fallback={<LoadingScreen />}>
      <ExperienceReportLazy />
    </Suspense>
  )
}

const MyPerformanceLazy = lazy(() =>
  import('@/pages/reports/MyPerformancePage').then((m) => ({ default: m.MyPerformancePage })),
)
export function MyPerformanceRoute() {
  return (
    <Suspense fallback={<LoadingScreen />}>
      <MyPerformanceLazy />
    </Suspense>
  )
}

const InsightsLazy = lazy(() => import('@/pages/reports/InsightsPage').then((m) => ({ default: m.InsightsPage })))
export function InsightsRoute() {
  return (
    <Suspense fallback={<LoadingScreen />}>
      <InsightsLazy />
    </Suspense>
  )
}
