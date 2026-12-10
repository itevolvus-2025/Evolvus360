import { Injectable, inject } from '@angular/core';
import { ApiService } from '../../../core/services/api.service';
import { environment } from '../../../../environments/environment';

export interface WeeklyTimesheetSummary {
  total_employees: number;
  present_today: number;
  on_leave_or_absent: number;
  auto_approved_count: number;
  shortfall_count: number;
  pending_corrections_count: number;
}

export interface WeeklyTimesheetEntry {
  id: string;
  employee_id: string;
  employee_name: string;
  initials: string;
  employee_code: string;
  designation: string;
  project_id: string | null;
  project_name: string;
  date: string;
  date_display: string;
  in_time: string;
  out_time: string;
  worked_minutes: number;
  worked_time: string;
  idle_minutes: number;
  idle_time: string;
  shortfall_minutes: number;
  shortfall_time: string;
  attendance_status: string;
  timesheet_status: string;
  hours_completed: boolean;
  shortfall_mail_sent: boolean;
  manual_override: boolean;
}

export interface WeeklyTimesheetResponse {
  week_start: string;
  week_end: string;
  required_minutes: number;
  required_time: string;
  managed_project_count: number;
  newly_notified_shortfalls: number;
  total?: number;
  page?: number;
  page_size?: number;
  total_pages?: number;
  summary: WeeklyTimesheetSummary;
  entries: WeeklyTimesheetEntry[];
}

export interface PaginatedCorrectionRequestsResponse {
  items: ManagerCorrectionRequestItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  summary?: {
    total: number;
    pending: number;
    approved: number;
    rejected: number;
  };
}

export interface ManagerCorrectionRequestItem {
  id: string;
  employeeId: string;
  employeeName: string;
  initials: string;
  employeeCode: string;
  designation: string;
  projectId: string | null;
  projectName: string;
  correctDate: string;
  displayDate: string;
  startTime: string;
  endTime: string;
  requestedWorkedTime: string;
  reason: string;
  approver: string;
  submittedOn: string;
  status: 'Pending Approval' | 'Approved' | 'Rejected' | 'Withdrawn';
  rawStatus: 'PENDING' | 'APPROVED' | 'REJECTED' | 'WITHDRAWN';
  reviewRemarks: string | null;
  reviewedAt: string | null;
  currentInTime: string;
  currentOutTime: string;
  currentWorkedTime: string;
  currentStatus: string;
}

@Injectable({ providedIn: 'root' })
export class TimesheetService {
  private readonly api = inject(ApiService);
  private readonly baseUrl = environment.apiUrl.replace(/\/$/, '');

  loadWeekly(
    weekStart: string,
    params?: {
      notifyShortfalls?: boolean;
      search?: string;
      page?: number;
      pageSize?: number;
    }
  ) {
    const query: Record<string, string | number> = {
      week_start: weekStart,
      notify_shortfalls: String(params?.notifyShortfalls ?? true),
    };
    if (params?.search?.trim()) query['search'] = params.search.trim();
    if (params?.page) query['page'] = params.page;
    if (params?.pageSize) query['page_size'] = params.pageSize;
    return this.api.get<WeeklyTimesheetResponse>(`${this.baseUrl}/timesheets/weekly`, query);
  }

  loadCorrectionRequests(params?: {
    search?: string;
    status?: string;
    page?: number;
    pageSize?: number;
  }) {
    const query: Record<string, string | number> = {
      page: params?.page ?? 1,
      page_size: params?.pageSize ?? 10,
    };
    if (params?.search?.trim()) query['search'] = params.search.trim();
    if (params?.status && params.status !== 'All') query['status'] = params.status;
    return this.api.get<PaginatedCorrectionRequestsResponse>(
      `${this.baseUrl}/timesheets/correction-requests`,
      query
    );
  }

  approveCorrectionRequest(requestId: string, remarks?: string) {
    return this.api.post<ManagerCorrectionRequestItem>(
      `${this.baseUrl}/timesheets/correction-requests/${requestId}/approve`,
      remarks ? { remarks } : {}
    );
  }

  rejectCorrectionRequest(requestId: string, remarks?: string) {
    return this.api.post<ManagerCorrectionRequestItem>(
      `${this.baseUrl}/timesheets/correction-requests/${requestId}/reject`,
      remarks ? { remarks } : {}
    );
  }

  bulkReviewCorrectionRequests(
    requestIds: string[],
    decision: 'APPROVED' | 'REJECTED',
    remarks?: string
  ) {
    return this.api.post<ManagerCorrectionRequestItem[]>(
      `${this.baseUrl}/timesheets/correction-requests/bulk-review`,
      {
        request_ids: requestIds,
        decision,
        remarks: remarks || null,
      }
    );
  }
}
