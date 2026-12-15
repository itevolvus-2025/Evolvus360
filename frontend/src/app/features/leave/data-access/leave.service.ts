import { Injectable, inject, signal } from '@angular/core';
import { ApiService } from '../../../core/services/api.service';
import { API_ENDPOINTS } from '../../../core/constants/api-endpoints';
import { catchError, map, of, timeout } from 'rxjs';

export interface LeaveApplicationRecord {
  id: string;
  leaveType: string;
  dateRange: string;
  durationMeta: string;
  reason: string;
  status: 'Pending Approval' | 'Approved' | 'Rejected' | 'Cancelled' | 'Cancellation Pending';
  approver: string;
  appliedOn: string;
  remarks?: string;
  pendingApproval?: { approver_name: string; approver_role: string; level: number } | null;
  approvalHistory?: Array<{ approver_user_id: string; approver_name: string; approver_role: string; level: number; decision: string; comments?: string; timestamp: string }>;
}

export interface LeaveBalanceRecord { leave_type: string; entitlement: number; consumed: number; pending?: number; adjustments?: number; available: number; }
export type WeekdayName = 'MONDAY'|'TUESDAY'|'WEDNESDAY'|'THURSDAY'|'FRIDAY'|'SATURDAY'|'SUNDAY';
export interface LeaveRequestDto { id: string; employee_id: string; employee_name: string; employee_code: string; department: string; leave_type: string; from_date: string; to_date: string; days: number; half_day: boolean; reason: string; status: string; applied_at: string; policy_id: string; pay_status?: 'PAID' | 'UNPAID'; pending_approval?: { approver_name: string; approver_role: string; level: number } | null; approval_history?: Array<{ approver_user_id: string; approver_name: string; approver_role: string; level: number; decision: string; comments?: string; timestamp: string }>; }
export interface TeamLeaveDto { id: string; employee_name: string; employee_code: string; leave_type: string; from_date: string; to_date: string; days: number; project_name: string; }
export interface PageMetadata { page: number; page_size: number; total: number; total_pages: number; }
export interface LeaveCalendarHoliday { date: string; end_date: string; name: string; }
export interface LeaveEmployeeBalanceDto {employee_id:string;employee_code:string;employee_name:string;department:string;designation:string;balances:LeaveBalanceRecord[];}
export interface LeaveAdjustmentDto {id:string;balance_id:string;leave_type?:string;previous_balance:number;adjustment_amount:number;new_balance:number;adjustment_type:string;reason:string;admin_user_id:string;created_at:string;}
export interface LeaveTransactionDto {id:string;leave_type:string;transaction_type:string;days:number;date:string;remarks:string|null;}
export interface LeavePolicyDto {
  id:string; financial_year_start:string; financial_year_end:string; effective_date:string;
  version:number; active:boolean; leave_types:string[]; cl_annual_entitlement:number;
  cl_eligibility_months:number;
  pl_eligibility_months:number; pl_working_days_per_credit:number;
  max_continuous_days:number|null; advance_notice_days:number|null;
  post_facto_deadline_days:number|null; cl_carry_forward:boolean;
  pl_carry_forward_days:number|null; encashment_allowed:boolean;
  encashment_approval_required:boolean; lop_allowance_days:number|null;
  employee_categories:string[]; change_reason:string|null; settings:Record<string,unknown>;
}

@Injectable({ providedIn: 'root' })
export class LeaveService {
  private readonly api = inject(ApiService);
  private employeeBalancesRequestId = 0;
  readonly leaveApplications = signal<LeaveApplicationRecord[]>([]);
  readonly transactions = signal<LeaveTransactionDto[]>([]);
  readonly balances = signal<LeaveBalanceRecord[]>([]);
  readonly adminRequests = signal<LeaveRequestDto[]>([]);
  readonly teamLeaves = signal<TeamLeaveDto[]>([]);
  readonly employeeBalances = signal<LeaveEmployeeBalanceDto[]>([]);
  readonly employeeBalancesTotal = signal(0);
  readonly myRequestsPagination = signal<PageMetadata>({ page: 1, page_size: 25, total: 0, total_pages: 0 });
  readonly teamLeavesTotal = signal(0);
  readonly selectedEmployeeAdjustments = signal<LeaveAdjustmentDto[]>([]);
  readonly statistics = signal({ total: 0, pending: 0, approved: 0, rejected: 0, full_day: 0, half_day: 0 });
  readonly policies = signal<LeavePolicyDto[]>([]);
  readonly weeklyOffDays = signal<WeekdayName[]>(['SUNDAY']);
  readonly holidays = signal<LeaveCalendarHoliday[]>([]);
  readonly loading = signal(false);
  readonly error = signal('');

  loadMine(page = 1, pageSize = 25): void {
    this.loading.set(true); this.error.set('');
    let pendingRequests = 2;
    const finishRequest = (): void => {
      pendingRequests -= 1;
      if (pendingRequests === 0) this.loading.set(false);
    };
    this.api.get<LeaveBalanceRecord[]>(API_ENDPOINTS.leave.myBalances).subscribe({next: r => this.balances.set(r.data ?? []), error: err => { this.error.set(this.leaveLoadError(err, 'Unable to load leave balances.')); finishRequest(); }, complete: finishRequest});
    this.api.get<{weekly_off_days: WeekdayName[];holidays?:LeaveCalendarHoliday[]}>(API_ENDPOINTS.leave.myPolicy).subscribe({next: r => { this.weeklyOffDays.set(r.data?.weekly_off_days ?? ['SUNDAY']); this.holidays.set(r.data?.holidays ?? []); }, error: () => { this.weeklyOffDays.set(['SUNDAY']); this.holidays.set([]); }});
    this.api.get<{requests:LeaveRequestDto[];transactions:LeaveTransactionDto[];pagination?:PageMetadata}>(API_ENDPOINTS.leave.myRequests,{page,page_size:pageSize}).subscribe({
      next: r => {
        const history = r.data;
        this.leaveApplications.set((history?.requests ?? []).map(x => this.toRecord(x)));
        this.myRequestsPagination.set(history?.pagination ?? {page,page_size:pageSize,total:history?.requests?.length ?? 0,total_pages:1});
        this.transactions.set(history?.transactions ?? []);
      },
      error: err => { this.error.set(this.leaveLoadError(err, 'Unable to load leave history.')); finishRequest(); },
      complete: finishRequest,
    });
  }

  loadAdmin(): void {
    this.loading.set(true); this.error.set('');
    const items: LeaveRequestDto[] = [];
    const loadPage = (page: number): void => { this.api.get<{items: LeaveRequestDto[]; total: number}>(API_ENDPOINTS.leave.adminRequests, {page, page_size: 100}).subscribe({
      next: r => {
        items.push(...(r.data?.items ?? []));
        const total = r.data?.total ?? items.length;
        if (items.length < total) loadPage(page + 1);
        else { this.adminRequests.set(items); this.loading.set(false); }
      },
      error: () => { this.error.set('Unable to load leave requests.'); this.adminRequests.set(items); this.loading.set(false); },
      complete: () => { if (items.length === 0) this.loading.set(false); },
    }); };
    loadPage(1);
    this.api.get<typeof this.statistics extends never ? never : {total:number;pending:number;approved:number;rejected:number;full_day:number;half_day:number}>(API_ENDPOINTS.leave.statistics).subscribe({next:r => this.statistics.set(r.data)});
    this.api.get<LeavePolicyDto[]>(API_ENDPOINTS.leave.policies).subscribe({next:r=>this.policies.set(r.data ?? [])});
    this.loadEmployeeBalances();
  }

  loadTeamLeaves(page = 1, pageSize = 25): void {
    this.loading.set(true);
    this.error.set('');
    this.api.get<{items:TeamLeaveDto[];page:number;page_size:number;total:number;total_pages:number}>(API_ENDPOINTS.leave.teamApproved,{page,page_size:pageSize}).subscribe({
      next: response => { this.teamLeaves.set(response.data?.items ?? []); this.teamLeavesTotal.set(response.data?.total ?? 0); },
      error: () => {
        this.teamLeaves.set([]);
        this.error.set('Unable to load your project employees’ approved leaves.');
        this.loading.set(false);
      },
      complete: () => this.loading.set(false),
    });
  }

  loadEmployeeBalances(search = '', department = '', page = 1, pageSize = 25): void {
    const requestId = ++this.employeeBalancesRequestId;
    this.api.get<{items:LeaveEmployeeBalanceDto[];total?:number}>(API_ENDPOINTS.leave.balances,{page,page_size:pageSize,...(search.trim()?{search:search.trim()}:{}),...(department?{department}:{})}).subscribe({
      next:r=>{ if (requestId !== this.employeeBalancesRequestId) return; this.employeeBalances.set(r.data?.items ?? []); this.employeeBalancesTotal.set(r.data?.total ?? r.data?.items?.length ?? 0); },
      error:()=>{ if (requestId === this.employeeBalancesRequestId) this.error.set('Unable to load employee leave balances.'); },
    });
  }

  loadAdjustmentHistory(employeeId: string): void {
    this.selectedEmployeeAdjustments.set([]);
    this.api.get<LeaveAdjustmentDto[]>(API_ENDPOINTS.leave.adjustmentHistory(employeeId)).subscribe({next:r=>this.selectedEmployeeAdjustments.set(r.data ?? []),error:()=>this.error.set('Unable to load adjustment history.')});
  }

  adjustBalance(payload: {employee_id:string;leave_type:string;amount:number;adjustment_type:string;reason:string;idempotency_key:string}, done:(ok:boolean,message?:string,result?:{new_balance:number;adjustment_amount:number;leave_type:string})=>void): void {
    this.api.post<LeaveAdjustmentDto & {employee_id:string;leave_type:string;new_balance:number}>(API_ENDPOINTS.leave.adjustments,payload).pipe(
      timeout({ each: 30_000 }),
      map(response => ({ ok: true as const, response })),
      catchError((err: unknown) => of({
        ok: false as const,
        message: err instanceof Error ? err.message : 'Unable to adjust leave balance.',
      })),
    ).subscribe(result => {
      if (!result.ok) {
        done(false, result.message);
        return;
      }
      this.loadEmployeeBalances();
      this.loadAdjustmentHistory(payload.employee_id);
      done(true, undefined, {
        new_balance: result.response.data!.new_balance,
        adjustment_amount: result.response.data!.adjustment_amount,
        leave_type: result.response.data!.leave_type,
      });
    });
  }

  savePolicy(policy: unknown, done: (ok:boolean)=>void): void {
    this.api.post<LeavePolicyDto>(API_ENDPOINTS.leave.policies, policy).subscribe({
      next: response => {
        const savedPolicy = response.data;
        if (savedPolicy) {
          this.policies.update(policies => [
            ...policies
              .filter(policy => policy.id !== savedPolicy.id)
              .map(policy => policy.active
                && policy.financial_year_start === savedPolicy.financial_year_start
                && policy.effective_date <= savedPolicy.effective_date
                ? { ...policy, active: false }
                : policy),
            savedPolicy,
          ].sort((left, right) =>
            right.financial_year_start.localeCompare(left.financial_year_start)
            || right.version - left.version,
          ));
        }
        done(true);
      },
      error: () => done(false),
    });
  }

  submit(payload: {leave_type:string;from_date:string;to_date:string;days:number;half_day:boolean;half_day_shift?:'MORNING'|'EVENING';reason:string}, done: (ok:boolean,message?:string)=>void): void {
    this.api.post<LeaveRequestDto>(API_ENDPOINTS.leave.requests, payload).subscribe({next: r => { this.leaveApplications.update(items => [this.toRecord(r.data), ...items]); this.loadMine(); done(true); }, error: err => done(false, this.leaveSubmissionError(err))});
  }

  cancel(id: string, done: (ok:boolean)=>void): void {
    this.api.post<LeaveRequestDto>(API_ENDPOINTS.leave.cancel(id), {reason:'Cancelled by employee'}).subscribe({next: () => {this.loadMine(); done(true);}, error: () => done(false)});
  }

  cancelLeaveApplication(id: string): void {
    this.cancel(id, ok => { if (!ok) this.error.set('Unable to cancel leave request.'); });
  }

  private toRecord(item: LeaveRequestDto): LeaveApplicationRecord {
    return {id:item.id, leaveType:({CL:'Casual',PL:'Privilege',SL:'Sick'} as Record<string,string>)[item.leave_type] ?? item.leave_type, dateRange:item.from_date === item.to_date ? item.from_date : `${item.from_date} – ${item.to_date}`, durationMeta:`${item.days} ${item.days === 1 ? 'Day' : 'Days'} • ${item.half_day ? 'Half Day' : 'Full Day'}`, reason:item.reason, status: ({PENDING:'Pending Approval', APPROVED:'Approved', REJECTED:'Rejected', CANCELLED:'Cancelled', CANCEL_PENDING:'Cancellation Pending'} as Record<string, LeaveApplicationRecord['status']>)[item.status] ?? 'Pending Approval', approver:item.pending_approval?.approver_name ?? 'Approval Hub', appliedOn:item.applied_at.slice(0,10), pendingApproval:item.pending_approval, approvalHistory:item.approval_history};
  }

  private leaveLoadError(error: unknown, fallback: string): string {
    const message = error instanceof Error ? error.message.trim() : '';
    if (!message) return fallback;
    if (message.toLowerCase().includes('no active leave policy')) {
      return 'Leave balances are unavailable because HR has not configured an active leave policy.';
    }
    if (message.toLowerCase().includes('employee profile not found')) {
      return 'Your login is not linked to an employee profile. Contact HR to link your account.';
    }
    return `${fallback} ${message}`;
  }

  private leaveSubmissionError(error: unknown): string {
    const message = error instanceof Error ? error.message.trim() : '';
    const balance = message.match(/^(.+?) balance unavailable: ([\d.]+) day\(s\) available; ([\d.]+) day\(s\) requested\.?$/i);
    if (balance) {
      const [, leaveType, available, requested] = balance;
      return `You have ${available} day(s) of ${leaveType} available, but this request needs ${requested}. Choose another leave type or change the dates.`;
    }
    if (message.toLowerCase().includes('overlap an existing')) {
      return 'These dates overlap another pending or approved leave request. Change the dates and try again.';
    }
    if (message.toLowerCase().includes('at least 3 days in advance') || message.toLowerCase().includes('at least 6 days in advance')) {
      return message;
    }
    if (message.toLowerCase().includes('must be after today')) {
      return 'Leave can only be requested for a future date. Choose a date after today.';
    }
    if (message.toLowerCase().includes('end date cannot be before')) {
      return 'The end date must be the same as or later than the start date.';
    }
    if (message.toLowerCase().includes('advance-notice')) {
      return 'These dates do not meet the advance-notice rule in the active leave policy.';
    }
    if (message.toLowerCase().includes('leave is restricted for inactive or terminated')) {
      return 'Leave requests are disabled for inactive or terminated employee accounts.';
    }
    if (message.toLowerCase().includes('not enabled by the active policy')) {
      return 'This leave type is not enabled in the active leave policy. Contact HR to update the policy.';
    }
    if (message.toLowerCase().includes('no active leave policy')) {
      return 'Leave requests are unavailable because HR has not configured an active leave policy.';
    }
    return message || 'We could not submit your leave request. Check the dates and leave balance, then try again.';
  }
}
