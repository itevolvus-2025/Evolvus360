import { Injectable, inject, signal } from '@angular/core';
import { ApiService } from '../../../core/services/api.service';
import { environment } from '../../../../environments/environment';

export type AttendanceDayCategory =
  | 'Present'
  | 'Absent'
  | 'Half Day'
  | 'Leave'
  | 'Holiday & Offs'
  | 'Unrecorded';

export interface CalendarAttendanceDay {
  day: number;
  isoDate: string;
  label: string;
  category: AttendanceDayCategory;
  variant:
    | 'present'
    | 'wfh'
    | 'incomplete'
    | 'absent'
    | 'leave'
    | 'holiday'
    | 'weekoff'
    | 'unrecorded'
    | 'muted';
  isCurrentMonth: boolean;
  mutedMonthLabel?: string;
  inTime?: string;
  outTime?: string;
  idleTime?: string;
  workedTime?: string;
  sourceNote?: string;
}

export interface MyAttendanceDayApi {
  date: string;
  status:
    | 'present'
    | 'absent'
    | 'half_day'
    | 'late'
    | 'on_leave'
    | 'holiday'
    | 'week_off'
    | 'incomplete';
  in_time: string | null;
  out_time: string | null;
  worked_minutes: number;
  idle_minutes: number;
  worked_time: string;
  idle_time: string;
  source: string;
  source_note: string;
  remarks: string | null;
}

export interface MyAttendanceEmployeeInfo {
  id: string;
  name: string;
  employee_code: string;
  department: string;
  designation: string;
}

export interface MonthlyOptionApi {
  value: string;
  label: string;
}

export interface MyAttendanceResponse {
  month: string;
  has_employee_profile: boolean;
  employee: MyAttendanceEmployeeInfo | null;
  available_months?: MonthlyOptionApi[];
  days: Record<string, MyAttendanceDayApi>;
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
  private readonly api = inject(ApiService);
  private readonly myUrl = `${environment.apiUrl.replace(/\/$/, '')}/attendance/my`;

  loadMonth(month: string) {
    return this.api.get<MyAttendanceResponse>(this.myUrl, { month });
  }

  readonly correctionRequests = signal<CorrectionRequestItem[]>([]);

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
