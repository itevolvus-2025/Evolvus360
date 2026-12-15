import { Injectable, inject, signal } from '@angular/core';
import { tap } from 'rxjs';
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
  worked_seconds?: number;
  idle_minutes: number;
  idle_seconds?: number;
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

export interface AttendanceHolidayApi {
  date: string;
  end_date: string;
  name: string;
}

export interface MyAttendanceResponse {
  month: string;
  has_employee_profile: boolean;
  employee: MyAttendanceEmployeeInfo | null;
  available_months?: MonthlyOptionApi[];
  weekly_off_days?: Array<'MONDAY'|'TUESDAY'|'WEDNESDAY'|'THURSDAY'|'FRIDAY'|'SATURDAY'|'SUNDAY'>;
  holidays?: AttendanceHolidayApi[];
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
  projectName?: string;
  submittedOn: string;
  status: 'Pending Approval' | 'Approved' | 'Rejected' | 'Withdrawn';
  rawStatus?: string;
  reviewRemarks?: string | null;
  reviewedAt?: string | null;
}

export interface PaginatedMyCorrectionsResponse {
  items: CorrectionRequestItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  summary: {
    total: number;
    pending: number;
    approved: number;
    rejected: number;
  };
}

@Injectable({ providedIn: 'root' })
export class MyAttendanceService {
  private readonly api = inject(ApiService);
  private readonly baseUrl = environment.apiUrl.replace(/\/$/, '');
  private readonly myUrl = `${this.baseUrl}/attendance/my`;
  private readonly myCorrectionsUrl = `${this.baseUrl}/attendance/correction-requests/my`;
  private readonly submitCorrectionUrl = `${this.baseUrl}/attendance/correction-requests`;

  loadMonth(month: string) {
    return this.api.get<MyAttendanceResponse>(this.myUrl, { month });
  }

  readonly correctionRequests = signal<CorrectionRequestItem[]>([]);
  readonly correctionsTotal = signal(0);
  readonly correctionsSummary = signal({ total: 0, pending: 0, approved: 0, rejected: 0 });
  readonly correctionsLoading = signal(false);

  loadMyCorrectionRequests(params?: {
    search?: string;
    status?: string;
    page?: number;
    pageSize?: number;
  }) {
    this.correctionsLoading.set(true);
    const query: Record<string, string | number> = {
      page: params?.page ?? 1,
      page_size: params?.pageSize ?? 25,
    };
    if (params?.search?.trim()) query['search'] = params.search.trim();
    if (params?.status && params.status !== 'All') query['status'] = params.status;
    return this.api.get<PaginatedMyCorrectionsResponse>(this.myCorrectionsUrl, query).pipe(
      tap({
        next: (res) => {
          const items = res.data?.items ?? [];
          this.correctionRequests.set(items);
          this.correctionsTotal.set(res.data?.total ?? items.length);
          if (res.data?.summary) {
            this.correctionsSummary.set(res.data.summary);
          }
          this.correctionsLoading.set(false);
        },
        error: () => {
          this.correctionsLoading.set(false);
        },
      })
    );
  }

  submitCorrectionRequest(payload: {
    correctDate: string;
    startTime: string;
    endTime: string;
    reason: string;
  }) {
    return this.api
      .post<CorrectionRequestItem>(this.submitCorrectionUrl, {
        correct_date: payload.correctDate,
        start_time: payload.startTime,
        end_time: payload.endTime,
        reason: payload.reason.trim(),
      })
      .pipe(
        tap((res) => {
          if (res.data) {
            this.correctionRequests.update((list) => [res.data, ...list]);
          }
        })
      );
  }

  cancelCorrectionRequest(id: string) {
    return this.api
      .post<CorrectionRequestItem>(`${this.submitCorrectionUrl}/${id}/withdraw`, {})
      .pipe(
        tap((res) => {
          if (res.data) {
            this.correctionRequests.update((list) =>
              list.map((item) => (item.id === id ? res.data : item))
            );
          }
        })
      );
  }
}
