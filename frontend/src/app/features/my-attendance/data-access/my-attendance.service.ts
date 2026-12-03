import { Injectable, signal } from '@angular/core';

export type AttendanceDayCategory =
  | 'Present'
  | 'Absent'
  | 'Half Day'
  | 'Leave'
  | 'Holiday & Offs';

export interface CalendarAttendanceDay {
  day: number;
  isoDate: string;
  label: string;
  category: AttendanceDayCategory;
  variant: 'present' | 'wfh' | 'incomplete' | 'absent' | 'leave' | 'holiday' | 'weekoff' | 'muted';
  isCurrentMonth: boolean;
  mutedMonthLabel?: string;
  inTime?: string;
  outTime?: string;
  idleTime?: string;
  workedTime?: string;
  sourceNote?: string;
}

export interface CorrectionRequestItem {
  id: string;
  correctDate: string;
  displayDate: string;
  startTime: string;
  endTime: string;
  reason: string;
  approver: string;
  submittedOn: string;
  status: 'Pending Approval' | 'Approved' | 'Rejected';
}

@Injectable({ providedIn: 'root' })
export class MyAttendanceService {
  readonly novemberDays: CalendarAttendanceDay[] = [
    // Week 1
    { day: 1, isoDate: '2026-11-01', label: 'Present', category: 'Present', variant: 'present', isCurrentMonth: true, inTime: '09:26 AM', outTime: '06:34 PM', idleTime: '00h 38m', workedTime: '08h 30m', sourceNote: 'Biometric + Work Session' },
    { day: 2, isoDate: '2026-11-02', label: 'Present', category: 'Present', variant: 'present', isCurrentMonth: true, inTime: '09:31 AM', outTime: '06:42 PM', idleTime: '00h 45m', workedTime: '08h 26m', sourceNote: 'Biometric + Work Session' },
    { day: 3, isoDate: '2026-11-03', label: 'Present', category: 'Present', variant: 'present', isCurrentMonth: true, inTime: '09:22 AM', outTime: '06:29 PM', idleTime: '00h 35m', workedTime: '08h 32m', sourceNote: 'Biometric + Work Session' },
    { day: 4, isoDate: '2026-11-04', label: 'Holiday – Diwali', category: 'Holiday & Offs', variant: 'holiday', isCurrentMonth: true, inTime: '—', outTime: '—', idleTime: '00h 00m', workedTime: '00h 00m', sourceNote: 'Declared Public Holiday' },
    { day: 5, isoDate: '2026-11-05', label: 'Present', category: 'Present', variant: 'present', isCurrentMonth: true, inTime: '09:35 AM', outTime: '06:48 PM', idleTime: '00h 42m', workedTime: '08h 31m', sourceNote: 'Biometric + Work Session' },
    { day: 6, isoDate: '2026-11-06', label: 'Present', category: 'Present', variant: 'present', isCurrentMonth: true, inTime: '09:29 AM', outTime: '06:31 PM', idleTime: '00h 40m', workedTime: '08h 22m', sourceNote: 'Biometric + Work Session' },
    { day: 7, isoDate: '2026-11-07', label: 'Week off', category: 'Holiday & Offs', variant: 'weekoff', isCurrentMonth: true, inTime: '—', outTime: '—', idleTime: '00h 00m', workedTime: '00h 00m', sourceNote: 'Scheduled Weekend Off' },

    // Week 2
    { day: 8, isoDate: '2026-11-08', label: 'Present', category: 'Present', variant: 'present', isCurrentMonth: true, inTime: '09:24 AM', outTime: '06:38 PM', idleTime: '00h 36m', workedTime: '08h 38m', sourceNote: 'Biometric + Work Session' },
    { day: 9, isoDate: '2026-11-09', label: 'Incomplete', category: 'Half Day', variant: 'incomplete', isCurrentMonth: true, inTime: '09:34 AM', outTime: '02:18 PM', idleTime: '00h 28m', workedTime: '04h 16m', sourceNote: 'Missing Out-Punch / Half Day' },
    { day: 10, isoDate: '2026-11-10', label: 'Leave', category: 'Leave', variant: 'leave', isCurrentMonth: true, inTime: '—', outTime: '—', idleTime: '00h 00m', workedTime: '00h 00m', sourceNote: 'Approved Casual Leave' },
    { day: 11, isoDate: '2026-11-11', label: 'Present', category: 'Present', variant: 'present', isCurrentMonth: true, inTime: '09:28 AM', outTime: '06:33 PM', idleTime: '00h 44m', workedTime: '08h 21m', sourceNote: 'Biometric + Work Session' },
    { day: 12, isoDate: '2026-11-12', label: 'Present', category: 'Present', variant: 'present', isCurrentMonth: true, inTime: '09:32 AM', outTime: '06:45 PM', idleTime: '00h 39m', workedTime: '08h 34m', sourceNote: 'Biometric + Work Session' },
    { day: 13, isoDate: '2026-11-13', label: 'Absent', category: 'Absent', variant: 'absent', isCurrentMonth: true, inTime: '—', outTime: '—', idleTime: '00h 00m', workedTime: '00h 00m', sourceNote: 'No Punch or Active Session Recorded' },
    { day: 14, isoDate: '2026-11-14', label: 'Week off', category: 'Holiday & Offs', variant: 'weekoff', isCurrentMonth: true, inTime: '—', outTime: '—', idleTime: '00h 00m', workedTime: '00h 00m', sourceNote: 'Scheduled Weekend Off' },

    // Week 3
    { day: 15, isoDate: '2026-11-15', label: 'Present', category: 'Present', variant: 'present', isCurrentMonth: true, inTime: '09:20 AM', outTime: '06:30 PM', idleTime: '00h 35m', workedTime: '08h 35m', sourceNote: 'Biometric + Work Session' },
    { day: 16, isoDate: '2026-11-16', label: 'Present', category: 'Present', variant: 'present', isCurrentMonth: true, inTime: '09:27 AM', outTime: '06:36 PM', idleTime: '00h 41m', workedTime: '08h 28m', sourceNote: 'Biometric + Work Session' },
    { day: 17, isoDate: '2026-11-17', label: 'Present', category: 'Present', variant: 'present', isCurrentMonth: true, inTime: '09:33 AM', outTime: '06:40 PM', idleTime: '00h 46m', workedTime: '08h 21m', sourceNote: 'Biometric + Work Session' },
    { day: 18, isoDate: '2026-11-18', label: 'Present', category: 'Present', variant: 'present', isCurrentMonth: true, inTime: '09:25 AM', outTime: '06:32 PM', idleTime: '00h 37m', workedTime: '08h 30m', sourceNote: 'Biometric + Work Session' },
    { day: 19, isoDate: '2026-11-19', label: 'WFH 8h', category: 'Present', variant: 'wfh', isCurrentMonth: true, inTime: '09:30 AM', outTime: '06:30 PM', idleTime: '01h 00m', workedTime: '08h 00m', sourceNote: 'Approved Work From Home Session' },
    { day: 20, isoDate: '2026-11-20', label: 'Present', category: 'Present', variant: 'present', isCurrentMonth: true, inTime: '09:29 AM', outTime: '06:35 PM', idleTime: '00h 40m', workedTime: '08h 26m', sourceNote: 'Biometric + Work Session' },
    { day: 21, isoDate: '2026-11-21', label: 'Week off', category: 'Holiday & Offs', variant: 'weekoff', isCurrentMonth: true, inTime: '—', outTime: '—', idleTime: '00h 00m', workedTime: '00h 00m', sourceNote: 'Scheduled Weekend Off' },

    // Week 4
    { day: 22, isoDate: '2026-11-22', label: 'Present', category: 'Present', variant: 'present', isCurrentMonth: true, inTime: '09:26 AM', outTime: '06:34 PM', idleTime: '00h 38m', workedTime: '08h 30m', sourceNote: 'Biometric + Work Session' },
    { day: 23, isoDate: '2026-11-23', label: 'Present', category: 'Present', variant: 'present', isCurrentMonth: true, inTime: '09:31 AM', outTime: '06:39 PM', idleTime: '00h 43m', workedTime: '08h 25m', sourceNote: 'Biometric + Work Session' },
    { day: 24, isoDate: '2026-11-24', label: 'Absent', category: 'Absent', variant: 'absent', isCurrentMonth: true, inTime: '—', outTime: '—', idleTime: '00h 00m', workedTime: '00h 00m', sourceNote: 'No Punch or Active Session Recorded' },
    { day: 25, isoDate: '2026-11-25', label: 'Present', category: 'Present', variant: 'present', isCurrentMonth: true, inTime: '09:23 AM', outTime: '06:31 PM', idleTime: '00h 39m', workedTime: '08h 29m', sourceNote: 'Biometric + Work Session' },
    { day: 26, isoDate: '2026-11-26', label: 'Present', category: 'Present', variant: 'present', isCurrentMonth: true, inTime: '09:28 AM', outTime: '06:37 PM', idleTime: '00h 42m', workedTime: '08h 27m', sourceNote: 'Biometric + Work Session' },
    { day: 27, isoDate: '2026-11-27', label: 'Present', category: 'Present', variant: 'present', isCurrentMonth: true, inTime: '09:30 AM', outTime: '06:33 PM', idleTime: '00h 36m', workedTime: '08h 27m', sourceNote: 'Biometric + Work Session' },
    { day: 28, isoDate: '2026-11-28', label: 'Week off', category: 'Holiday & Offs', variant: 'weekoff', isCurrentMonth: true, inTime: '—', outTime: '—', idleTime: '00h 00m', workedTime: '00h 00m', sourceNote: 'Scheduled Weekend Off' },

    // Week 5 + Trailing December
    { day: 29, isoDate: '2026-11-29', label: 'Present', category: 'Present', variant: 'present', isCurrentMonth: true, inTime: '09:27 AM', outTime: '06:35 PM', idleTime: '00h 40m', workedTime: '08h 28m', sourceNote: 'Biometric + Work Session' },
    { day: 30, isoDate: '2026-11-30', label: 'Present', category: 'Present', variant: 'present', isCurrentMonth: true, inTime: '09:25 AM', outTime: '06:32 PM', idleTime: '00h 37m', workedTime: '08h 30m', sourceNote: 'Biometric + Work Session' },
    { day: 1, isoDate: '2026-12-01', label: 'Dec', category: 'Holiday & Offs', variant: 'muted', isCurrentMonth: false, mutedMonthLabel: 'Dec' },
    { day: 2, isoDate: '2026-12-02', label: 'Dec', category: 'Holiday & Offs', variant: 'muted', isCurrentMonth: false, mutedMonthLabel: 'Dec' },
    { day: 3, isoDate: '2026-12-03', label: 'Dec', category: 'Holiday & Offs', variant: 'muted', isCurrentMonth: false, mutedMonthLabel: 'Dec' },
    { day: 4, isoDate: '2026-12-04', label: 'Dec', category: 'Holiday & Offs', variant: 'muted', isCurrentMonth: false, mutedMonthLabel: 'Dec' },
    { day: 5, isoDate: '2026-12-05', label: 'Dec', category: 'Holiday & Offs', variant: 'muted', isCurrentMonth: false, mutedMonthLabel: 'Dec' },
  ];

  readonly correctionRequests = signal<CorrectionRequestItem[]>([
    {
      id: 'CR-401',
      correctDate: '2026-11-09',
      displayDate: '09 Nov 2026',
      startTime: '09:30 AM',
      endTime: '06:30 PM',
      reason: 'Forgot to punch out at the main gate biometric terminal due to client call.',
      approver: 'Reporting Manager',
      submittedOn: '10 Nov 2026',
      status: 'Pending Approval',
    },
    {
      id: 'CR-398',
      correctDate: '2026-11-13',
      displayDate: '13 Nov 2026',
      startTime: '09:45 AM',
      endTime: '06:40 PM',
      reason: 'Worked from satellite office; RFID card was awaiting reissue.',
      approver: 'HR Manager',
      submittedOn: '14 Nov 2026',
      status: 'Approved',
    },
    {
      id: 'CR-389',
      correctDate: '2026-10-28',
      displayDate: '28 Oct 2026',
      startTime: '10:00 AM',
      endTime: '02:00 PM',
      reason: 'Missed afternoon punch synchronization after field visit.',
      approver: 'Reporting Manager',
      submittedOn: '29 Oct 2026',
      status: 'Rejected',
    },
  ]);

  submitCorrectionRequest(payload: {
    correctDate: string;
    startTime: string;
    endTime: string;
    reason: string;
  }): void {
    const newItem: CorrectionRequestItem = {
      id: `CR-${Math.floor(402 + Math.random() * 500)}`,
      correctDate: payload.correctDate,
      displayDate: this.formatDisplayDate(payload.correctDate),
      startTime: this.formatTime12h(payload.startTime),
      endTime: this.formatTime12h(payload.endTime),
      reason: payload.reason.trim(),
      approver: 'Reporting Manager',
      submittedOn: 'Today',
      status: 'Pending Approval',
    };
    this.correctionRequests.update((list) => [newItem, ...list]);
  }

  cancelCorrectionRequest(id: string): void {
    this.correctionRequests.update((list) => list.filter((item) => item.id !== id));
  }

  private formatDisplayDate(iso: string): string {
    const parts = iso.split('-').map(Number);
    if (parts.length !== 3 || parts.some(Number.isNaN)) return iso;
    const d = new Date(parts[0], parts[1] - 1, parts[2]);
    return d.toLocaleDateString('en-GB', {
      day: '2-digit',
      month: 'short',
      year: 'numeric',
    });
  }

  private formatTime12h(hhmm: string): string {
    const [hStr, mStr] = hhmm.split(':');
    const h = Number(hStr);
    const m = Number(mStr);
    if (Number.isNaN(h) || Number.isNaN(m)) return hhmm;
    const ampm = h >= 12 ? 'PM' : 'AM';
    const hour12 = h % 12 === 0 ? 12 : h % 12;
    return `${String(hour12).padStart(2, '0')}:${String(m).padStart(2, '0')} ${ampm}`;
  }
}
