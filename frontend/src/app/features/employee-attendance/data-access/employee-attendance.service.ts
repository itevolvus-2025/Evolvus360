import { Injectable, inject } from '@angular/core';
import { ApiService } from '../../../core/services/api.service';
import { environment } from '../../../../environments/environment';
import { MyAttendanceResponse } from '../../my-attendance/data-access/my-attendance.service';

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
  total?: number;
  page?: number;
  page_size?: number;
  total_pages?: number;
  summary?: {
    total_employees: number;
    present_today: number;
    on_leave_or_absent: number;
  };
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

export interface PaginatedUploadHistoryResponse {
  items: AttendanceUploadLogItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface AttendanceImportResult {
  upload_log_id?: string | null;
  file_name?: string | null;
  total_employees_present?: number;
  row_count: number;
  imported_count: number;
  punches_created: number;
  matched_names: string[];
  unmatched_names: string[];
  unmatched_details: { name: string; reason: string }[];
  skipped_unmapped: number;
  skipped_inactive: number;
  dates: string[];
}

export interface AttendanceUploadLogItem {
  id: string;
  batch_id: string;
  file_name: string;
  total_employees_present: number;
  attendance_date: string | null;
  attendance_date_display: string;
  attendance_dates: string[];
  uploaded_at: string;
  uploaded_at_display: string;
  upload_source: string;
  total_rows_scanned: number;
  total_records_imported: number;
  unmatched_count: number;
  uploaded_by_name: string;
}

export interface PendingUploadStatus {
  enabled: boolean;
  interval_days: number;
  lookback_days: number;
  cadence_label: string;
  pending_dates: string[];
  pending_dates_display: string;
  pending_count: number;
  is_pending: boolean;
  last_upload: AttendanceUploadLogItem | null;
  last_reminded_at: string | null;
  recipients: string[];
}

export interface PendingReminderSendResult {
  enabled: boolean;
  status: string;
  date: string;
  interval_days: number;
  pending_dates: string[];
  recipients: string[];
  sent_count: number;
  failed_count: number;
  skipped_count: number;
}

export interface AttendanceReminderConfig {
  enabled: boolean;
  hour: number;
  minute: number;
  timezone: string;
  schedule_label: string;
  upload_url: string;
  hr_role_emails: string[];
  configured_emails: string[];
  all_recipients: string[];
}

export interface AttendanceReminderSendResult {
  enabled: boolean;
  date: string;
  upload_url: string;
  recipients: string[];
  sent_count: number;
  failed_count: number;
  skipped_count: number;
}

@Injectable({ providedIn: 'root' })
export class EmployeeAttendanceService {
  private readonly api = inject(ApiService);
  private readonly baseUrl = environment.apiUrl.replace(/\/$/, '');
  private readonly url = `${this.baseUrl}/attendance/weekly`;
  private readonly importUrl = `${this.baseUrl}/attendance/import`;
  private readonly publicImportUrl = `${this.baseUrl}/attendance/public-import`;
  private readonly reminderConfigUrl = `${this.baseUrl}/attendance/upload-reminder-config`;
  private readonly sendReminderUrl = `${this.baseUrl}/attendance/send-upload-reminder`;
  private readonly uploadHistoryUrl = `${this.baseUrl}/attendance/upload-history`;
  private readonly pendingStatusUrl = `${this.baseUrl}/attendance/pending-upload-status`;
  private readonly sendPendingReminderUrl = `${this.baseUrl}/attendance/send-pending-upload-reminder`;

  loadWeek(weekStart: string, params?: { search?: string; page?: number; pageSize?: number }) {
    const query: Record<string, string | number> = { week_start: weekStart };
    if (params?.search?.trim()) query['search'] = params.search.trim();
    if (params?.page) query['page'] = params.page;
    if (params?.pageSize) query['page_size'] = params.pageSize;
    return this.api.get<WeeklyAttendanceResponse>(this.url, query);
  }

  loadEmployeeMonthly(employeeId: string, month: string) {
    return this.api.get<MyAttendanceResponse>(
      `${this.baseUrl}/attendance/employees/${employeeId}/monthly`,
      { month }
    );
  }

  importExcel(file: File) {
    const body = new FormData();
    body.append('file', file);
    return this.api.postForm<AttendanceImportResult>(this.importUrl, body);
  }

  importPublicExcel(file: File) {
    const body = new FormData();
    body.append('file', file);
    return this.api.postForm<AttendanceImportResult>(this.publicImportUrl, body);
  }

  getReminderConfig() {
    return this.api.get<AttendanceReminderConfig>(this.reminderConfigUrl);
  }

  sendUploadReminder() {
    return this.api.post<AttendanceReminderSendResult>(this.sendReminderUrl, {});
  }

  getUploadHistory(params?: { search?: string; page?: number; pageSize?: number }) {
    const query: Record<string, string | number> = {
      page: params?.page ?? 1,
      page_size: params?.pageSize ?? 10,
    };
    if (params?.search?.trim()) query['search'] = params.search.trim();
    return this.api.get<PaginatedUploadHistoryResponse>(this.uploadHistoryUrl, query);
  }

  getPendingUploadStatus() {
    return this.api.get<PendingUploadStatus>(this.pendingStatusUrl);
  }

  sendPendingUploadReminder() {
    return this.api.post<PendingReminderSendResult>(this.sendPendingReminderUrl, {});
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
