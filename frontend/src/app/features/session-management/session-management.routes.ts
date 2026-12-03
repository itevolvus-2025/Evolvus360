import { Routes } from '@angular/router';

export const SESSION_MANAGEMENT_ROUTES: Routes = [
  {
    path: '',
    loadComponent: () =>
      import('./pages/session-management/session-management.component').then(
        (m) => m.SessionManagementComponent
      ),
  },
];
