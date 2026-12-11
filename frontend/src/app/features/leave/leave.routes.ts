import { Routes } from '@angular/router';
import { roleGuard } from '../../core/guards/role.guard';

export const LEAVE_ROUTES: Routes = [
  {
    path: '',
    canActivate: [roleGuard],
    data: { permissions: ['leave.admin.view', 'leave.team.view'] },
    loadComponent: () =>
      import('./pages/leave/leave.component').then((m) => m.LeaveComponent),
  },
  {
    path: 'request',
    canActivate: [roleGuard],
    data: { permissions: ['leave.self.view'] },
    loadComponent: () =>
      import('./pages/leave-request/leave-request.component').then(
        (m) => m.LeaveRequestComponent
      ),
  },
  {
    path: 'request/apply',
    canActivate: [roleGuard],
    data: { permissions: ['leave.request'] },
    loadComponent: () =>
      import('./pages/leave-apply/leave-apply.component').then(
        (m) => m.LeaveApplyComponent
      ),
  },
];
