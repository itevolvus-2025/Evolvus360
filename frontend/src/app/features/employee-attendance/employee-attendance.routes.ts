import { Routes } from '@angular/router';
import { roleGuard } from '../../core/guards/role.guard';

export const EMPLOYEE_ATTENDANCE_ROUTES: Routes = [
  {
    path: '',
    loadComponent: () =>
      import('./pages/employee-attendance/employee-attendance.component').then(
        (m) => m.EmployeeAttendanceComponent
      ),
  },
  {
    path: 'upload',
    canActivate: [roleGuard],
    data: { permissions: ['employees.manage'] },
    loadComponent: () =>
      import('./pages/upload-attendance/upload-attendance.component').then(
        (m) => m.UploadAttendanceComponent
      ),
  },
  {
    path: ':employeeId',
    canActivate: [roleGuard],
    data: { permissions: ['employees.view'] },
    loadComponent: () =>
      import('./pages/employee-monthly-attendance/employee-monthly-attendance.component').then(
        (m) => m.EmployeeMonthlyAttendanceComponent
      ),
  },
];
