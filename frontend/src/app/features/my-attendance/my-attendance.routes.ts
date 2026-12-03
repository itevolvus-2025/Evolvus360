import { Routes } from '@angular/router';

export const MY_ATTENDANCE_ROUTES: Routes = [
  {
    path: '',
    loadComponent: () =>
      import('./pages/my-attendance/my-attendance.component').then(
        (m) => m.MyAttendanceComponent
      ),
  },
  {
    path: 'corrections',
    loadComponent: () =>
      import('./pages/correction-requests/correction-requests.component').then(
        (m) => m.CorrectionRequestsComponent
      ),
  },
];
