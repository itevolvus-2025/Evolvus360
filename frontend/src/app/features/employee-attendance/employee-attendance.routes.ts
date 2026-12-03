import { Routes } from '@angular/router';

export const EMPLOYEE_ATTENDANCE_ROUTES: Routes = [
  {
    path: '',
    loadComponent: () =>
      import('./pages/employee-attendance/employee-attendance.component').then(
        (m) => m.EmployeeAttendanceComponent
      ),
  },
];
