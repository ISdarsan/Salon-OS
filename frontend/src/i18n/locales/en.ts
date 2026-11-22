/**
 * English strings — the source of truth. Every UI string lives in a locale file, never in a component.
 * Other languages are partial: anything missing falls back to English.
 */
import { phase3 } from './en.phase3'
import { phase4 } from './en.phase4'
import { phase5 } from './en.phase5'
import { phase6 } from './en.phase6'
import { phase7 } from './en.phase7'
import { accessStrings } from './en.access'
import { financeStrings } from './en.finance'
import { feedbackStrings } from './en.feedback'
import { reportsStrings } from './en.reports'

export const en = {
  ...phase3,
  ...phase4,
  ...phase5,
  ...phase6,
  ...phase7,
  ...accessStrings,
  ...financeStrings,
  ...feedbackStrings,
  ...reportsStrings,
  app: {
    name: 'SalonOS',
    tagline: 'Multi-branch salon management',
  },
  common: {
    loading: 'Loading…',
    retry: 'Try again',
    signOut: 'Sign out',
    language: 'Language',
    notifications: 'Notifications',
    customerPortal: 'Customer portal',
    noNotifications: 'You are all caught up.',
    backToHome: 'Back to home',
    openMenu: 'Open navigation menu',
    mainNavigation: 'Main navigation',
    breadcrumb: 'Breadcrumb',
    skipToContent: 'Skip to content',
    userMenu: 'Account menu',
    signedInAs: 'Signed in as {{name}}',
    unknownUser: 'Account',
  },
  nav: {
    branches: 'Branches',
    catalogue: 'Service catalogue',
    team: 'Team',
    products: 'Products',
    mapping: 'Product usage',
    schedule: 'Calendar',
    bookings: 'Booking requests',
    walkIns: 'Walk-ins',
    staffSchedules: 'Staff schedules',
    attendance: 'Attendance',
    leaveApprovals: 'Leave requests',
    myDay: 'My day',
    myAttendance: 'Punch in / out',
    myLeave: 'My leave',
    customerPortal: 'Customer portal',
    notifications: 'Notifications',
    portal: {
      owner: 'Owner',
      branch_manager: 'Manager',
      front_desk: 'Front desk (retired)',
      receptionist: 'Reception (retired)',
      accountant: 'Accountant (retired)',
      staff: 'Staff',
      customer: 'Customer',
    },
  },
  roles: {
    owner: 'Owner',
    branch_manager: 'Manager',
    front_desk: 'Front desk (retired)',
    receptionist: 'Receptionist (retired)',
    accountant: 'Accountant (retired)',
    staff: 'Staff',
    customer: 'Customer',
  },
  auth: {
    signInTitle: 'Sign in to SalonOS',
    signInDescription: 'Use the account you registered with.',
    signIn: 'Sign in',
    signingIn: 'Signing in…',
    signUpTitle: 'Create your account',
    signUpDescription: 'Registration creates a login only. Access to a salon is granted by its administrator.',
    signUp: 'Create account',
    signingUp: 'Creating account…',
    email: 'Email',
    password: 'Password',
    fullName: 'Full name',
    noAccount: 'New here?',
    haveAccount: 'Already registered?',
    checkEmail: 'Check your email to confirm your address, then sign in.',
    notConfigured: 'Sign-in is not configured for this environment.',
    notConfiguredHint: 'Set VITE_SUPABASE_URL and VITE_SUPABASE_PUBLISHABLE_KEY.',
    validation: {
      emailRequired: 'Enter your email address.',
      emailInvalid: 'Enter a valid email address.',
      passwordRequired: 'Enter your password.',
      passwordShort: 'Use at least {{count}} characters.',
      nameRequired: 'Enter your full name.',
    },
    errors: {
      invalidCredentials: 'The email or password is incorrect.',
      emailNotConfirmed: 'Confirm your email address before signing in.',
      userExists: 'An account with this email already exists.',
      weakPassword: 'Choose a stronger password.',
      rateLimited: 'Too many attempts. Please wait a moment and try again.',
      generic: 'We could not complete that. Please try again.',
    },
  },
  branchSwitcher: {
    label: 'Branch',
    allBranches: 'All branches',
    allMyBranches: 'All my branches',
    noBranches: 'No branches available',
    loadFailed: 'Could not load branches',
    current: 'Current branch',
  },
  organization: {
    label: 'Organization',
    switch: 'Switch organization',
  },
  portal: {
    title: '{{role}} workspace',
    foundationNotice:
      'The platform foundation is in place. Your working screens will appear here as each module is delivered.',
    emptyTitle: 'Nothing to show yet',
    emptyDescription: 'No data has been recorded for this area.',
    workingIn: 'Working in',
    organizationLabel: 'Organization',
    scopeAllBranches: 'All branches',
  },
  branches: {
    title: 'Branches',
    description: 'Locations belonging to your organization.',
    emptyTitle: 'No branches yet',
    emptyDescription: 'Branches are created by an administrator. Once added they will appear here.',
    code: 'Code',
    city: 'City',
    status: 'Status',
    selected: 'Selected',
    status_active: 'Active',
    status_inactive: 'Inactive',
    status_archived: 'Archived',
  },
  pages: {
    unauthorized: {
      title: 'You do not have access to this page',
      description: 'Your role does not include this area. If you think this is a mistake, contact your administrator.',
    },
    notFound: {
      title: 'Page not found',
      description: 'The page you requested does not exist or has moved.',
    },
    noAccess: {
      title: 'Your account is not linked to a salon yet',
      description:
        'You are signed in, but an administrator has not granted you access to any salon. Ask them to add you, then sign in again.',
    },
    error: {
      title: 'Something went wrong',
      description: 'An unexpected problem occurred. Try again, and contact support if it continues.',
    },
  },
  errors: {
    generic: 'Something went wrong. Please try again.',
    network: 'We could not reach the server. Check your connection and try again.',
    sessionExpired: 'Your session has expired. Please sign in again.',
    forbidden: 'You do not have permission to do that.',
    notFound: 'We could not find what you were looking for.',
    validation: 'Some of the information is not valid.',
    conflict: 'That conflicts with existing information.',
    appointmentConflict: 'That stylist already has an appointment at that time.',
    stylistUnavailable: 'That stylist is not available at that time.',
    slotUnavailable: 'That time is no longer available. Please choose another time.',
    linkPending: 'The salon is still confirming your account. You can do this once that is done.',
    server: 'The server had a problem. Please try again shortly.',
    details: 'Details: {{message}}',
  },
}

export type Translations = typeof en
