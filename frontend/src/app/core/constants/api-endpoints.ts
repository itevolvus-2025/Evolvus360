import { environment } from '../../../environments/environment';

/**
 * Centralized API endpoints registry following Angular enterprise coding standards.
 * Base URL is driven by environment configuration.
 */
const BASE_URL = environment.apiUrl.replace(/\/$/, '');

export const API_ENDPOINTS = {
  /** Authentication & Session endpoints */
  auth: {
    login: `${BASE_URL}/auth/login`,
    refresh: `${BASE_URL}/auth/refresh`,
    logout: `${BASE_URL}/auth/logout`,
    forgotPassword: `${BASE_URL}/auth/forgot-password`,
    resetPassword: `${BASE_URL}/auth/reset-password`,
    changeTemporaryPassword: `${BASE_URL}/auth/change-temporary-password`,
    me: `${BASE_URL}/auth/me`,
  },

  /** User Management endpoints */
  users: {
    list: `${BASE_URL}/users`,
    create: `${BASE_URL}/users`,
    detail: (id: string | number) => `${BASE_URL}/users/${id}`,
    update: (id: string | number) => `${BASE_URL}/users/${id}`,
    documents: (id: string | number) => `${BASE_URL}/users/${id}/documents`,
    deactivate: (id: string | number) => `${BASE_URL}/users/${id}/deactivate`,
    invite: (id: string | number) => `${BASE_URL}/users/${id}/invite`,
    inviteRetry: (id: string | number) => `${BASE_URL}/users/${id}/invite/retry`,
    approve: (id: string | number) => `${BASE_URL}/users/${id}/approve`,
    reject: (id: string | number) => `${BASE_URL}/approvals/employees/${id}/reject`,
  },

  projects: {
    list: `${BASE_URL}/projects`,
    eligibleManagers: `${BASE_URL}/projects/eligible-managers`,
    eligibleMembers: `${BASE_URL}/projects/eligible-members`,
    detail: (id: string) => `${BASE_URL}/projects/${id}`,
    delete: (id: string) => `${BASE_URL}/projects/${id}`,
    status: (id: string) => `${BASE_URL}/projects/${id}/status`,
    managers: (id: string) => `${BASE_URL}/projects/${id}/managers`,
    manager: (id: string, employeeId: string) => `${BASE_URL}/projects/${id}/managers/${employeeId}`,
    members: (id: string) => `${BASE_URL}/projects/${id}/members`,
    member: (id: string, employeeId: string) => `${BASE_URL}/projects/${id}/members/${employeeId}`,
    employeeProject: (employeeId: string) => `${BASE_URL}/employees/${employeeId}/project`,
  },

  leave: {
    myBalances: `${BASE_URL}/leave/me/balances`,
    myPolicy: `${BASE_URL}/leave/me/policy`,
    myRequests: `${BASE_URL}/leave/me/requests`,
    requests: `${BASE_URL}/leave/requests`,
    cancel: (id: string) => `${BASE_URL}/leave/requests/${id}/cancel`,
    adminRequests: `${BASE_URL}/leave/admin/requests`,
    teamApproved: `${BASE_URL}/leave/team/approved`,
    statistics: `${BASE_URL}/leave/admin/statistics`,
    policies: `${BASE_URL}/leave/policies`,
    balances: `${BASE_URL}/leave/admin/balances`,
    adjustments: `${BASE_URL}/leave/admin/balances/adjustments`,
    adjustmentHistory: (employeeId: string) => `${BASE_URL}/leave/admin/balances/${employeeId}/adjustments`,
    pendingApprovals: `${BASE_URL}/leave/approvals/pending`,
    decide: (id: string | number) => `${BASE_URL}/leave/approvals/${id}/decision`,
  },

  /** Employee profile approval and email delivery endpoints */
  approvals: {
    employees: `${BASE_URL}/approvals/employees`,
    employee: (id: string | number) => `${BASE_URL}/approvals/employees/${id}`,
    companyEmail: (id: string | number) => `${BASE_URL}/approvals/employees/${id}/company-email`,
    document: (employeeId: string | number, documentId: string | number) =>
      `${BASE_URL}/approvals/employees/${employeeId}/documents/${documentId}`,
    approveEmployee: (id: string | number) => `${BASE_URL}/approvals/employees/${id}/approve`,
    rejectEmployee: (id: string | number) => `${BASE_URL}/approvals/employees/${id}/reject`,
    retryEmail: (id: string | number, event: 'approval' | 'rejection' | string) =>
      `${BASE_URL}/approvals/employees/${id}/emails/${event}/retry`,
    regenerateCredentials: (id: string | number) =>
      `${BASE_URL}/approvals/employees/${id}/credentials/regenerate`,
  },

  /** Role Management endpoints */
  roles: {
    list: `${BASE_URL}/roles`,
    create: `${BASE_URL}/roles`,
    detail: (id: string | number) => `${BASE_URL}/roles/${id}`,
    update: (id: string | number) => `${BASE_URL}/roles/${id}`,
    delete: (id: string | number) => `${BASE_URL}/roles/${id}`,
    permissions: (id: string | number) => `${BASE_URL}/roles/${id}/permissions`,
    permission: (id: string | number, permissionId: string) => `${BASE_URL}/roles/${id}/permissions/${permissionId}`,
    menus: (id: string | number) => `${BASE_URL}/roles/${id}/menus`,
  },

  permissions: {
    list: `${BASE_URL}/permissions`,
    menus: `${BASE_URL}/permissions/menus`,
  },

  /** Master Data endpoints */
  masterData: {
    departments: `${BASE_URL}/master-data/departments`,
    entities: `${BASE_URL}/master-data/entities`,
    roles: `${BASE_URL}/master-data/roles`,
    userTypes: `${BASE_URL}/user-types`,
    reportingManagers: `${BASE_URL}/master-data/reporting-managers`,
  },

  /** Onboarding endpoints */
  onboarding: {
    validate: `${BASE_URL}/onboarding/invitations/validate`,
    saveDraft: `${BASE_URL}/onboarding/draft`,
    submit: `${BASE_URL}/onboarding/submit`,
    employeeForm: `${BASE_URL}/employee/onboarding/form`,
    employeeSubmit: `${BASE_URL}/employee/onboarding/submit`,
  },
} as const;
