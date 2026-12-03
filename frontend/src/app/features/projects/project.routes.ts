import { Routes } from '@angular/router';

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
    loadComponent: () =>
      import('./pages/project-add/project-add.component').then(
        (m) => m.ProjectAddComponent
      ),
  },
  {
    path: 'edit/:id',
    loadComponent: () =>
      import('./pages/project-edit/project-edit.component').then(
        (m) => m.ProjectEditComponent
      ),
  },
];
