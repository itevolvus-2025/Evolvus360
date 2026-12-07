import { Injectable, inject } from '@angular/core';
import { ApiService } from '../../../core/services/api.service';
import { environment } from '../../../../environments/environment';

export type DayAttendanceStatus =
  | 'Present'
  | 'Half'
  | 'Absent'
  | 'Leave'
  | 'Week off'
  | 'Late'
  | 'Holiday'
  | 'Incomplete'
  | '—';

export interface EmployeeWeeklyAttendance {
  id: string;
  name: string;
  code: string;
  biometricCode: string | null;
  role: string;
  initials: string;
  days: DayAttendanceStatus[];
}

interface WeeklyAttendanceResponse {
  week_start: string;
  employees: {
    id: string;
    name: string;
    employee_code: string;
    biometric_employee_code?: string | null;
    employment_status?: string;
    designation: string;
    days: Record<string, string>;
  }[];
}

@Injectable({ providedIn: 'root' })
export class EmployeeAttendanceService {
  private readonly api = inject(ApiService);
  private readonly url = `${environment.apiUrl.replace(/\/$/, '')}/attendance/weekly`;

  loadWeek(weekStart: string) {
    return this.api.get<WeeklyAttendanceResponse>(this.url, { week_start: weekStart });
  }

  toRows(response: WeeklyAttendanceResponse): EmployeeWeeklyAttendance[] {
    const start = new Date(`${response.week_start}T00:00:00`);
    const labels: Record<string, DayAttendanceStatus> = {
      present: 'Present',
      half_day: 'Half',
      absent: 'Absent',
      on_leave: 'Leave',
      week_off: 'Week off',
      late: 'Late',
      holiday: 'Holiday',
      incomplete: 'Incomplete',
    };
    return response.employees.map((employee) => ({
      id: employee.id,
      name: employee.name,
      code: employee.employee_code,
      biometricCode: employee.biometric_employee_code ?? null,
      role: employee.designation,
      initials: employee.name
        .split(/\s+/)
        .slice(0, 2)
        .map((part) => part[0] || '')
        .join('')
        .toUpperCase(),
      days: Array.from({ length: 7 }, (_, index) => {
        const day = new Date(start);
        day.setDate(start.getDate() + index);
        const key = `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, '0')}-${String(day.getDate()).padStart(2, '0')}`;
        return labels[employee.days[key]] || '—';
      }),
    }));
  }
}
