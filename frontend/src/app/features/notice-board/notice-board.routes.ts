import { Routes } from '@angular/router';
import { roleGuard } from '../../core/guards/role.guard';

export const NOTICE_BOARD_ROUTES: Routes = [
  {
    path: '',
    loadComponent: () =>
      import('./pages/notice-board-home/notice-board-home.component').then(
        (m) => m.NoticeBoardHomeComponent
      ),
  },
  {
    path: 'my',
    canActivate: [roleGuard],
    data: { permissions: ['notices.view', 'notices.manage', 'notices.project.manage'] },
    loadComponent: () =>
      import('./pages/employee-notice-board/employee-notice-board.component').then(
        (m) => m.EmployeeNoticeBoardComponent
      ),
  },
  {
    path: 'view/:id',
    canActivate: [roleGuard],
    data: { permissions: ['notices.view', 'notices.manage', 'notices.project.manage'] },
    loadComponent: () =>
      import('./pages/notice-detail/notice-detail.component').then(
        (m) => m.NoticeDetailComponent
      ),
  },
  {
    path: 'create',
    canActivate: [roleGuard],
    data: { permissions: ['notices.manage', 'notices.project.manage'] },
    loadComponent: () =>
      import('./pages/notice-form/notice-form.component').then((m) => m.NoticeFormComponent),
  },
  {
    path: 'edit/:id',
    canActivate: [roleGuard],
    data: { permissions: ['notices.manage', 'notices.project.manage'] },
    loadComponent: () =>
      import('./pages/notice-form/notice-form.component').then((m) => m.NoticeFormComponent),
  },
  {
    path: 'manage/:id',
    canActivate: [roleGuard],
    data: { permissions: ['notices.manage', 'notices.project.manage'] },
    loadComponent: () =>
      import('./pages/notice-admin-detail/notice-admin-detail.component').then(
        (m) => m.NoticeAdminDetailComponent
      ),
  },
];
