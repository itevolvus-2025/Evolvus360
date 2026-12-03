import { Injectable, signal } from '@angular/core';

export type DayAttendanceStatus = 'Present' | 'Half' | 'Absent' | 'Leave' | 'Week off';

export interface EmployeeWeeklyAttendance {
  id: string;
  name: string;
  code: string;
  role: string;
  initials: string;
  avatarBg: string;
  avatarColor: string;
  project: 'Alpha' | 'Beta';
  days: [
    DayAttendanceStatus,
    DayAttendanceStatus,
    DayAttendanceStatus,
    DayAttendanceStatus,
    DayAttendanceStatus,
    DayAttendanceStatus,
    DayAttendanceStatus,
  ];
}

@Injectable({ providedIn: 'root' })
export class EmployeeAttendanceService {
  readonly weeklyRecords = signal<EmployeeWeeklyAttendance[]>([
    {
      id: 'ea-1',
      name: 'Aarav Mehta',
      code: 'EMP-101',
      role: 'UI Engineer',
      initials: 'AM',
      avatarBg: '#DBEAFE',
      avatarColor: '#2563EB',
      project: 'Alpha',
      days: ['Present', 'Present', 'Present', 'Half', 'Present', 'Week off', 'Week off'],
    },
    {
      id: 'ea-2',
      name: 'Neha Kulkarni',
      code: 'EMP-102',
      role: 'QA Lead',
      initials: 'NK',
      avatarBg: '#F3E8FF',
      avatarColor: '#7C3AED',
      project: 'Alpha',
      days: ['Present', 'Present', 'Present', 'Half', 'Present', 'Week off', 'Week off'],
    },
    {
      id: 'ea-3',
      name: 'Rohan Iyer',
      code: 'EMP-103',
      role: 'QA Lead',
      initials: 'RI',
      avatarBg: '#FEF3C7',
      avatarColor: '#D97706',
      project: 'Beta',
      days: ['Present', 'Present', 'Leave', 'Half', 'Present', 'Week off', 'Week off'],
    },
    {
      id: 'ea-4',
      name: 'Priya Deshmukh',
      code: 'EMP-104',
      role: 'Backend Developer',
      initials: 'PD',
      avatarBg: '#DCFCE7',
      avatarColor: '#15803D',
      project: 'Beta',
      days: ['Present', 'Absent', 'Present', 'Present', 'Present', 'Week off', 'Week off'],
    },
  ]);

  updateEmployeeDay(
    employeeId: string,
    dayIndex: number,
    status: DayAttendanceStatus
  ): void {
    if (dayIndex < 0 || dayIndex > 6) return;
    this.weeklyRecords.update((list) =>
      list.map((emp) => {
        if (emp.id !== employeeId) return emp;
        const updatedDays = [...emp.days] as EmployeeWeeklyAttendance['days'];
        updatedDays[dayIndex] = status;
        return { ...emp, days: updatedDays };
      })
    );
  }
}
