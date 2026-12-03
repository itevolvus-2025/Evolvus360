import { Routes } from '@angular/router';
import { roleGuard } from '../../core/guards/role.guard';

export const USER_ROUTES: Routes = [
  {
    path: '',
    loadComponent: () =>
      import('./pages/user-list/user-list.component').then(
        (m) => m.UserListComponent
      ),
  },
  {
    path: 'new',
    canActivate: [roleGuard],
    data: { permissions: ['employees.manage'] },
    loadComponent: () =>
      import('./pages/user-add/user-add.component').then(
        (m) => m.UserAddComponent
      ),
  },
  {
    path: 'edit/:id',
    canActivate: [roleGuard],
    data: { permissions: ['employees.manage'] },
    loadComponent: () =>
      import('./pages/user-edit/user-edit.component').then(
        (m) => m.UserEditComponent
      ),
  },
  {
    path: ':id/edit',
    canActivate: [roleGuard],
    data: { permissions: ['employees.manage'] },
    loadComponent: () =>
      import('./pages/user-edit/user-edit.component').then(
        (m) => m.UserEditComponent
      ),
  },
];
