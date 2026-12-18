import { Routes } from '@angular/router';

import { authGuard } from './core/guards/auth.guard';
import { roleGuard } from './core/guards/role.guard';

export const routes: Routes = [
  {
    path: 'auth',
    loadComponent: () =>
      import('./layout/auth-layout/auth-layout.component')
        .then((m) => m.AuthLayoutComponent),
    loadChildren: () =>
      import('./features/auth/auth.routes')
        .then((m) => m.AUTH_ROUTES)
  },
  {
    path: 'onboarding',
    loadChildren: () =>
      import('./features/onboarding/onboarding.routes')
        .then((m) => m.ONBOARDING_ROUTES)
  },
  {
    path: 'upload-attendance',
    loadComponent: () =>
      import('./features/employee-attendance/pages/public-upload-attendance/public-upload-attendance.component')
        .then((m) => m.PublicUploadAttendanceComponent)
  },
  {
    path: 'upload-attendance/:token',
    loadComponent: () =>
      import('./features/employee-attendance/pages/public-upload-attendance/public-upload-attendance.component')
        .then((m) => m.PublicUploadAttendanceComponent)
  },
  {
    path: 'forgot-password',
    redirectTo: 'auth/forgot-password',
    pathMatch: 'full'
  },
  {
    path: 'reset-password',
    redirectTo: 'auth/reset-password'
  },
  {
    path: '',
    canActivate: [authGuard],
    loadComponent: () =>
      import('./layout/main-layout/main-layout.component')
        .then((m) => m.MainLayoutComponent),
    children: [
      {
        path: 'dashboard',
        canActivate: [roleGuard],
        data: { permissions: ['reports.view'] },
        loadChildren: () =>
          import('./features/dashboard/dashboard.routes')
            .then((m) => m.DASHBOARD_ROUTES)
      },
      {
        path: 'users',
        canActivate: [roleGuard],
        data: { permissions: ['employees.view'] },
        loadChildren: () =>
          import('./features/users/user.routes')
            .then((m) => m.USER_ROUTES)
      },
      {
        path: 'employees',
        canActivate: [roleGuard],
        data: { permissions: ['employees.view'] },
        loadChildren: () =>
          import('./features/users/user.routes')
            .then((m) => m.USER_ROUTES)
      },
      {
        path: 'organization',
        canActivate: [roleGuard],
        data: { permissions: ['employees.view'] },
        loadChildren: () =>
          import('./features/organization/organization.routes')
            .then((m) => m.ORGANIZATION_ROUTES)
      },
      {
        path: 'my-attendance',
        canActivate: [roleGuard],
        data: {
          permissions: ['employees.self.view', 'attendance.self.view'],
          menu: 'My Attendance',
          allowAssignedMenu: true,
        },
        loadChildren: () =>
          import('./features/my-attendance/my-attendance.routes')
            .then((m) => m.MY_ATTENDANCE_ROUTES)
      },
      {
        path: 'employee-attendance',
        canActivate: [roleGuard],
        data: { permissions: ['employees.view', 'attendance.team.view'] },
        loadChildren: () =>
          import('./features/employee-attendance/employee-attendance.routes')
            .then((m) => m.EMPLOYEE_ATTENDANCE_ROUTES)
      },
      {
        path: 'attendance',
        canActivate: [roleGuard],
        data: { permissions: ['employees.view'] },
        loadChildren: () =>
          import('./features/attendance/attendance.routes')
            .then((m) => m.ATTENDANCE_ROUTES)
      },
      {
        path: 'approval-hub',
        canActivate: [roleGuard],
        data: { permissions: ['employees.approvals.view', 'leave.approvals.decide'] },
        loadChildren: () =>
          import('./features/approval-hub/approval-hub.routes')
            .then((m) => m.APPROVAL_HUB_ROUTES)
      },
      {
        path: 'projects',
        canActivate: [roleGuard],
        data: { permissions: ['projects.view'] },
        loadChildren: () =>
          import('./features/projects/project.routes')
            .then((m) => m.PROJECT_ROUTES)
      },
      {
        path: 'leave',
        canActivate: [roleGuard],
      data: { permissions: ['leave.self.view', 'leave.admin.view', 'leave.team.view'] },
        loadChildren: () =>
          import('./features/leave/leave.routes')
            .then((m) => m.LEAVE_ROUTES)
      },
      {
        path: 'session-management',
        canActivate: [roleGuard],
        data: {
          permissions: ['employees.self.view', 'sessions.self.view', 'employees.view'],
          menu: 'Session Management',
          allowAssignedMenu: true,
        },
        loadChildren: () =>
          import('./features/session-management/session-management.routes')
            .then((m) => m.SESSION_MANAGEMENT_ROUTES)
      },
      {
        path: 'timesheets',
        canActivate: [roleGuard],
        data: { permissions: ['employees.view', 'projects.view', 'timesheets.view'] },
        loadChildren: () =>
          import('./features/timesheets/timesheet.routes')
            .then((m) => m.TIMESHEET_ROUTES)
      },
      {
        path: 'payroll',
        canActivate: [roleGuard],
        data: { permissions: ['reports.view'] },
        loadChildren: () =>
          import('./features/payroll/payroll.routes')
            .then((m) => m.PAYROLL_ROUTES)
      },
      {
        path: 'performance',
        canActivate: [roleGuard],
        data: { permissions: ['reports.view'] },
        loadChildren: () =>
          import('./features/performance/performance.routes')
            .then((m) => m.PERFORMANCE_ROUTES)
      },
      {
        path: 'recruitment',
        canActivate: [roleGuard],
        data: { permissions: ['employees.manage'] },
        loadChildren: () =>
          import('./features/recruitment/recruitment.routes')
            .then((m) => m.RECRUITMENT_ROUTES)
      },
      {
        path: 'documents',
        canActivate: [roleGuard],
        data: { permissions: ['employees.documents.manage', 'documents.self.upload'] },
        loadChildren: () =>
          import('./features/documents/document.routes')
            .then((m) => m.DOCUMENT_ROUTES)
      },
      {
        path: 'reports',
        canActivate: [roleGuard],
        data: { permissions: ['reports.view'] },
        loadChildren: () =>
          import('./features/reports/report.routes')
            .then((m) => m.REPORT_ROUTES)
      },
      {
        path: 'notice-board',
        canActivate: [roleGuard],
        data: {
          permissions: ['notices.view', 'notices.manage', 'notices.project.manage'],
          allowAssignedMenu: true,
          menu: 'Notice Board',
        },
        loadChildren: () =>
          import('./features/notice-board/notice-board.routes')
            .then((m) => m.NOTICE_BOARD_ROUTES)
      },
      {
        path: 'administration',
        canActivate: [roleGuard],
        data: { permissions: ['roles.manage'] },
        loadChildren: () =>
          import('./features/administration/administration.routes')
            .then((m) => m.ADMINISTRATION_ROUTES)
      },
      {
        path: 'settings',
        canActivate: [roleGuard],
        data: { permissions: ['master_data.manage'] },
        loadChildren: () =>
          import('./features/settings/settings.routes')
            .then((m) => m.SETTINGS_ROUTES)
      },
      {
        path: 'icons',
        canActivate: [roleGuard],
        data: { permissions: ['reports.view'] },
        loadComponent: () =>
          import('./features/icons-gallery/icons-gallery.component')
            .then((m) => m.IconsGalleryComponent)
      },
      {
        path: '',
        pathMatch: 'full',
        redirectTo: 'dashboard'
      }
    ]
  },
  {
    path: 'access-denied',
    canActivate: [authGuard],
    loadComponent: () =>
      import('./features/auth/pages/access-denied/access-denied.component')
        .then((m) => m.AccessDeniedComponent)
  },
  {
    path: '**',
    loadComponent: () =>
      import('./features/auth/pages/not-found/not-found.component')
        .then((m) => m.NotFoundComponent)
  }
];
