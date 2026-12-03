import { Routes } from '@angular/router';
import { roleGuard } from '../../core/guards/role.guard';

export const PROJECT_ROUTES: Routes = [
  {
    path: '',
    loadComponent: () =>
      import('./pages/projects/projects.component').then(
        (m) => m.ProjectsComponent
      ),
  },
  {
    path: 'new',
    canActivate: [roleGuard],
    data: { permissions: ['projects.manage'] },
    loadComponent: () =>
      import('./pages/project-add/project-add.component').then(
        (m) => m.ProjectAddComponent
      ),
  },
  {
    path: 'edit/:id',
    canActivate: [roleGuard],
    data: { permissions: ['projects.manage'] },
    loadComponent: () =>
      import('./pages/project-edit/project-edit.component').then(
        (m) => m.ProjectEditComponent
      ),
  },
];
