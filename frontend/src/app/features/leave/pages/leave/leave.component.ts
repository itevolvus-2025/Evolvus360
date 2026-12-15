import {
  ChangeDetectionStrategy,
  Component,
  HostListener,
  computed,
  inject,
  signal,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import { ButtonComponent } from '../../../../shared/ui/button/button.component';
import { DataTableComponent } from '../../../../shared/ui/data-table';
import { NotificationService } from '../../../../core/services/notification.service';
import { LeaveCalendarHoliday, LeaveEmployeeBalanceDto, LeaveService } from '../../data-access/leave.service';
import { AuthService } from '../../../../core/services/auth.service';
import { PaginationComponent } from '../../../../shared/components/pagination/pagination.component';

export type LeaveScheduleTab = 'All' | 'Full Day' | 'Half Day' | 'Work From Home';
export type LeaveMgmtStatus = 'Approved' | 'Pending' | 'Rejected';

export interface LeaveActivityRecord {
  id: string;
  employeeName: string;
  employeeCode: string;
  initials: string;
  designation: string;
  department: string;
  avatarBg: string;
  avatarColor: string;
  leaveType: string;
  schedule: 'Full Day' | 'Half Day' | 'Work From Home';
  submitDate: string;
  submittedAt: string;
  period: string;
  returnDate: string;
  duration: string;
  durationWorkingDays: string;
  reason: string;
  status: LeaveMgmtStatus;
  attachment?: {
    fileName: string;
    meta: string;
  };
}

export interface LeaveMgmtKpiCard {
  key: string;
  count: string;
  label: string;
  icon: string;
}

interface LeavePolicyForm {
  financial_year_start: string; financial_year_end: string; effective_date: string;
  active: boolean; leave_types: string[]; cl_annual_entitlement: number;
  cl_eligibility_months: number;
  pl_eligibility_months: number; pl_working_days_per_credit: number;
  max_continuous_days: number | null; advance_notice_days: number | null;
  cl_carry_forward: boolean;
  pl_carry_forward_days: number | null; encashment_allowed: boolean;
  encashment_approval_required: boolean; lop_allowance_days: number | null;
  employee_categories: string[]; settings: Record<string, unknown>;
}

const WEEKDAYS = ['MONDAY','TUESDAY','WEDNESDAY','THURSDAY','FRIDAY','SATURDAY','SUNDAY'] as const;

@Component({
  selector: 'app-leave',
  standalone: true,
  imports: [CommonModule, FormsModule, IconComponent, ButtonComponent, DataTableComponent, PaginationComponent],
  templateUrl: './leave.component.html',
  styleUrl: './leave.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LeaveComponent {
  private readonly notification = inject(NotificationService);
  private readonly auth = inject(AuthService);
  readonly leaveService = inject(LeaveService);
  readonly isProjectManager = computed(() => this.auth.user()?.roles?.some(role => role.code.toUpperCase() === 'MANAGER') ?? false);
  constructor() {
    if (this.isProjectManager()) this.leaveService.loadTeamLeaves(1, this.teamLeavePageSize());
    else this.leaveService.loadAdmin();
  }
  readonly employeeBalances = this.leaveService.employeeBalances;
  readonly teamLeavePage = signal(1);
  readonly teamLeavePageSize = signal(25);
  readonly teamLeaveRows = this.leaveService.teamLeaves;
  readonly employeeSearch = signal('');
  readonly balancePage = signal(1);
  readonly balancePageSize = signal(25);
  readonly selectedEmployee = signal('');
  readonly leaveTypeFilter = signal('');
  readonly leaveTypeOptions = [
    { value: '', label: 'All leave types' },
    { value: 'CL', label: 'Casual Leave (CL)' },
    { value: 'PL', label: 'Privilege Leave (PL)' },
  ];
  readonly dateFromFilter = signal('');
  readonly dateToFilter = signal('');
  setLeaveTypeFilter(value: string): void { this.leaveTypeFilter.set(value); this.currentPage.set(1); this.showFilterMenu.set(false); }
  setDateFromFilter(value: string): void { this.dateFromFilter.set(value); this.currentPage.set(1); }
  setDateToFilter(value: string): void { this.dateToFilter.set(value); this.currentPage.set(1); }
  selectEmployee(id: string): void { this.selectedEmployee.set(id); this.setTab('All'); }
  filterEmployees(search = this.employeeSearch()): void { this.balancePage.set(1); this.leaveService.loadEmployeeBalances(search, '', 1, this.balancePageSize()); }
  onEmployeeSearchChange(value: string): void { this.employeeSearch.set(value); this.filterEmployees(value); }
  changeBalancePage(page: number): void { if(page < 1) return; this.balancePage.set(page); this.leaveService.loadEmployeeBalances(this.employeeSearch(), "", page, this.balancePageSize()); }
  changeBalancePageSize(size: number): void { this.balancePageSize.set(size); this.changeBalancePage(1); }
  onBalancePageSizeChange(size: number): void { this.balancePageSize.set(size); this.changeBalancePage(1); }
  changeTeamLeavePage(page: number): void { this.teamLeavePage.set(page); this.leaveService.loadTeamLeaves(page, this.teamLeavePageSize()); }
  changeTeamLeavePageSize(size: number): void { this.teamLeavePageSize.set(size); this.changeTeamLeavePage(1); }

  readonly showAdjustmentForm = signal(false);
  readonly adjustmentEmployee = signal<LeaveEmployeeBalanceDto | null>(null);
  readonly adjustmentType = signal('CL');
  readonly adjustmentAction = signal<'CREDIT' | 'DEBIT' | 'CORRECTION'>('CREDIT');
  readonly adjustmentAmount = signal<number | null>(null);
  readonly adjustmentReason = signal('');
  readonly adjustmentSaving = signal(false);
  readonly canSaveAdjustment = computed(() => {
    const amount = this.adjustmentAmount();
    if (amount === null || amount === 0 || !Number.isFinite(amount)) return false;
    if (this.adjustmentAction() !== 'CORRECTION' && amount < 0) return false;
    return Math.abs(amount) * 2 % 1 === 0 && Boolean(this.adjustmentReason().trim());
  });

  openAdjustment(employee: LeaveEmployeeBalanceDto): void {
    this.adjustmentEmployee.set(employee);
    this.adjustmentType.set('CL');
    this.adjustmentAction.set('CREDIT');
    this.adjustmentAmount.set(null);
    this.adjustmentReason.set('');
    this.leaveService.loadAdjustmentHistory(employee.employee_id);
    this.showAdjustmentForm.set(true);
  }

  closeAdjustment(): void { this.showAdjustmentForm.set(false); this.adjustmentEmployee.set(null); }

  saveAdjustment(): void {
    const employee = this.adjustmentEmployee();
    const amount = this.adjustmentAmount();
    const reason = this.adjustmentReason().trim();
    const action = this.adjustmentAction();
    if (!employee || amount === null || amount === 0 || (action !== 'CORRECTION' && amount < 0) || !Number.isFinite(amount) || Math.abs(amount) * 2 % 1 !== 0 || !reason || this.adjustmentSaving()) return;
    this.adjustmentSaving.set(true);
    try {
      this.leaveService.adjustBalance({
        employee_id: employee.employee_id,
        leave_type: this.adjustmentType(),
        amount,
        adjustment_type: action,
        reason,
        idempotency_key: this.createIdempotencyKey(),
      }, (ok, message, result) => {
        this.adjustmentSaving.set(false);
        if (!ok) { this.notification.show(message || 'Unable to adjust leave balance.', 'error'); return; }
        if (result) {
          this.adjustmentEmployee.update(current => current ? {
            ...current,
            balances: current.balances.map(balance => balance.leave_type === result.leave_type
              ? { ...balance, available: result.new_balance, adjustments: (balance.adjustments ?? 0) + result.adjustment_amount }
              : balance),
          } : null);
        }
        this.notification.show('Leave balance updated.', 'success');
        this.adjustmentAmount.set(null);
        this.adjustmentReason.set('');
        this.leaveService.loadEmployeeBalances(this.employeeSearch(), '', this.balancePage());
      });
    } catch (error) {
      this.adjustmentSaving.set(false);
      this.notification.show(error instanceof Error ? error.message : 'Unable to start leave adjustment.', 'error');
    }
  }

  private createIdempotencyKey(): string {
    const browserCrypto = globalThis.crypto as Crypto | undefined;
    if (typeof browserCrypto?.randomUUID === 'function') return browserCrypto.randomUUID();
    return `leave-adjustment-${Date.now()}-${Math.random().toString(36).slice(2, 14)}`;
  }
  // KPI cards retain the approved card component and visual tokens.
  readonly kpiCardConfig: LeaveMgmtKpiCard[] = [
    { key: 'total', count: '', label: 'Total Leave Requests', icon: 'users' },
    { key: 'pending', count: '', label: 'Pending Requests', icon: 'calendar' },
    { key: 'approved', count: '', label: 'Approved Leaves', icon: 'face-smile' },
    { key: 'rejected', count: '', label: 'Rejected Leaves', icon: 'briefcase' },
  ];
  readonly kpiCards = computed(() => {
    const s = this.leaveService.statistics();
    return [
      {...this.kpiCardConfig[0], count: String(s.total)},
      {...this.kpiCardConfig[1], count: String(s.pending)},
      {...this.kpiCardConfig[2], count: String(s.approved)},
      {...this.kpiCardConfig[3], count: String(s.rejected)},
    ];
  });

  // Dummy Leave Activity Records (Matching Screenshots)
  readonly records = computed<LeaveActivityRecord[]>(() => this.leaveService.adminRequests().map((row, i) => ({
    id: row.id, employeeName: row.employee_name, employeeCode: row.employee_code,
    initials: row.employee_name.split(/\s+/).map(x => x[0] ?? '').join('').slice(0, 2),
    designation: '', department: row.department, avatarBg: i % 2 ? '#EFF6FF' : '#F1F5F9', avatarColor: '#475569',
    leaveType: row.leave_type === 'SL' ? 'Sick Leave (Unpaid)' : row.leave_type, schedule: row.half_day ? 'Half Day' : 'Full Day',
    submitDate: row.applied_at.slice(0, 10), submittedAt: `Submitted ${row.applied_at.slice(0, 10)}`,
    period: row.from_date === row.to_date ? row.from_date : `${row.from_date} – ${row.to_date}`,
    returnDate: row.to_date, duration: `${row.days} Days`, durationWorkingDays: `${row.days} Working Days`,
    reason: row.reason, status: row.status === 'APPROVED' ? 'Approved' : row.status === 'REJECTED' ? 'Rejected' : 'Pending',
  })));
  /*
  readonly legacyRecords = signal<LeaveActivityRecord[]>([
    {
      id: 'LA-201',
      employeeName: 'Lina Armand',
      employeeCode: 'EMP-0312',
      initials: 'LA',
      designation: 'Lab Analyst',
      department: 'R&D Quality Diagnostics',
      avatarBg: '#F1F5F9',
      avatarColor: '#475569',
      leaveType: 'Sick Leave',
      schedule: 'Full Day',
      submitDate: '18 Jun 2035',
      submittedAt: 'Submitted 18 Jun 2035, 09:42 AM',
      period: '20–22 Jun 2026',
      returnDate: 'Monday, 23 Jun 2026',
      duration: '3 Days',
      durationWorkingDays: '3 Working Days',
      reason:
        'Doctor advised strict bed rest and medical observation due to acute viral infection accompanied by high fever and fatigue. Prescription and hospital medical consultation certificate have been attached as mandatory proof.',
      status: 'Approved',
      attachment: {
        fileName: 'Medical_Consultation_Certificate.pdf',
        meta: '1.4 MB â€¢ St. Jude Medical Clinic â€¢ Digitally signed',
      },
    },
    {
      id: 'LA-202',
      employeeName: 'Jacob Yuen',
      employeeCode: 'EMP-0115',
      initials: 'JY',
      designation: 'Senior Biochemist',
      department: 'Molecular Assay Lab',
      avatarBg: '#EFF6FF',
      avatarColor: '#2563EB',
      leaveType: 'Annual Leave',
      schedule: 'Full Day',
      submitDate: '10 Jun 2035',
      submittedAt: 'Submitted 10 Jun 2035, 11:15 AM',
      period: '17–21 Jun 2026',
      returnDate: 'Monday, 22 Jun 2026',
      duration: '5 Days',
      durationWorkingDays: '5 Working Days',
      reason:
        'Scheduled family travel out of station. All active lab handovers and test schedules have been coordinated with the backup analyst.',
      status: 'Pending',
      attachment: {
        fileName: 'Handover_Checklist_EMP0115.pdf',
        meta: '420 KB â€¢ Signed by Team Lead',
      },
    },
    {
      id: 'LA-203',
      employeeName: 'Mia Torres',
      employeeCode: 'EMP-0289',
      initials: 'MT',
      designation: 'QA Engineer',
      department: 'Compliance Assurance',
      avatarBg: '#FEF2F2',
      avatarColor: '#DC2626',
      leaveType: 'Annual Leave',
      schedule: 'Full Day',
      submitDate: '06 Jun 2035',
      submittedAt: 'Submitted 06 Jun 2035, 02:18 PM',
      period: '09–10 Jun 2036',
      returnDate: 'Wednesday, 11 Jun 2036',
      duration: '2 Days',
      durationWorkingDays: '2 Working Days',
      reason: 'Personal outstation family engagement planned in advance.',
      status: 'Approved',
    },
    {
      id: 'LA-204',
      employeeName: 'Ethan Ray',
      employeeCode: 'EMP-0178',
      initials: 'ER',
      designation: 'Software Developer',
      department: 'Platform Engineering',
      avatarBg: '#EFF6FF',
      avatarColor: '#1D4ED8',
      leaveType: 'Casual Leave',
      schedule: 'Half Day',
      submitDate: '05 Jun 2035',
      submittedAt: 'Submitted 05 Jun 2035, 08:45 AM',
      period: '07 Jun 2035',
      returnDate: 'Friday, 07 Jun 2035 (Second Half)',
      duration: '1 Day',
      durationWorkingDays: '0.5 Working Day',
      reason: 'Morning bank and municipal documentation renewal.',
      status: 'Approved',
    },
    {
      id: 'LA-205',
      employeeName: 'Farah Nabila',
      employeeCode: 'EMP-0310',
      initials: 'FN',
      designation: 'Clinical Coordinator',
      department: 'Operations',
      avatarBg: '#FDF2F8',
      avatarColor: '#DB2777',
      leaveType: 'Sick Leave',
      schedule: 'Full Day',
      submitDate: '11 Jun 2035',
      submittedAt: 'Submitted 11 Jun 2035, 10:05 AM',
      period: '12 Jun 2035',
      returnDate: 'Monday, 15 Jun 2035',
      duration: '1 Day',
      durationWorkingDays: '1 Working Day',
      reason: 'Fever and migraine consultation at clinic.',
      status: 'Rejected',
    },
  ]);
  */

  // Filter / Search / Pagination state
  readonly activeTab = signal<LeaveScheduleTab>('All');
  readonly searchQuery = signal<string>('');
  readonly statusFilter = signal<'All' | LeaveMgmtStatus>('All');
  readonly statusOptions: Array<'All' | LeaveMgmtStatus> = [
    'All',
    'Pending',
    'Approved',
    'Rejected',
  ];
  readonly showFilterMenu = signal(false);
  readonly currentPage = signal(1);
  readonly pageSize = signal(25);

  // Details Modal state
  readonly selectedApplication = signal<LeaveActivityRecord | null>(null);
  readonly showPolicyForm = signal(false);
  readonly policyForm = signal<LeavePolicyForm>({financial_year_start:'', financial_year_end:'', effective_date:'', active:true, leave_types:['CL','PL'], cl_annual_entitlement:8, cl_eligibility_months:3, pl_eligibility_months:11, pl_working_days_per_credit:20, max_continuous_days:3, advance_notice_days:null, cl_carry_forward:false, pl_carry_forward_days:null, encashment_allowed:false, encashment_approval_required:true, lop_allowance_days:null, employee_categories:['PERMANENT','TEMPORARY'], settings:{weekly_off_days:['SUNDAY']}});
  readonly holidayDateDraft = signal('');
  readonly holidayEndDateDraft = signal('');
  readonly holidayNameDraft = signal('');

  readonly weekdays = WEEKDAYS;

  configuredPolicyHolidays(): LeaveCalendarHoliday[] {
    const values = this.policyForm().settings['public_holidays'];
    if (!Array.isArray(values)) return [];
    return values.flatMap((value) => {
      if (typeof value === 'string') return [{ date: value, end_date: value, name: 'Public holiday' }];
      if (value && typeof value === 'object' && 'date' in value) {
        const holiday = value as { date: unknown; end_date?: unknown; name?: unknown };
        return typeof holiday.date === 'string'
          ? [{ date: holiday.date, end_date: typeof holiday.end_date === 'string' ? holiday.end_date : holiday.date, name: typeof holiday.name === 'string' ? holiday.name : 'Public holiday' }]
          : [];
      }
      return [];
    }).sort((left, right) => left.date.localeCompare(right.date));
  }

  addPolicyHoliday(): void {
    const date = this.holidayDateDraft();
    const endDate = this.holidayEndDateDraft() || date;
    const name = this.holidayNameDraft().trim();
    const policy = this.policyForm();
    if (!date || !name) { this.notification.show('Enter a holiday name and start date.', 'error'); return; }
    if (endDate < date) { this.notification.show('Holiday end date must be on or after its start date.', 'error'); return; }
    if (date < policy.financial_year_start || endDate > policy.financial_year_end) { this.notification.show('Holiday range must fall within the financial year.', 'error'); return; }
    const holidays = this.configuredPolicyHolidays();
    const overlaps = holidays.some((holiday) => date <= holiday.end_date && endDate >= holiday.date);
    if (overlaps) { this.notification.show('This holiday range overlaps an existing holiday.', 'error'); return; }
    this.updatePolicyField('settings', {
      ...policy.settings,
      public_holidays: [...holidays, { date, end_date: endDate, name }].sort((left, right) => left.date.localeCompare(right.date)),
    });
    this.holidayDateDraft.set('');
    this.holidayEndDateDraft.set('');
    this.holidayNameDraft.set('');
  }

  removePolicyHoliday(date: string): void {
    const settings = this.policyForm().settings;
    this.updatePolicyField('settings', {
      ...settings,
      public_holidays: this.configuredPolicyHolidays().filter((holiday) => holiday.date !== date),
    });
  }

  weeklyOffDays(): string[] {
    const settings = this.policyForm().settings;
    const value = settings['weekly_off_days'];
    return Array.isArray(value) ? value as string[] : ['SUNDAY'];
  }

  toggleWeeklyOffDay(day: string, enabled: boolean): void {
    const settings = this.policyForm().settings;
    const current = this.weeklyOffDays();
    const weekly_off_days = enabled ? [...new Set([...current, day])] : current.filter(item => item !== day);
    this.updatePolicyField('settings', {...settings, weekly_off_days});
  }

  togglePolicyLeaveType(type: string, enabled: boolean): void {
    const current = this.policyForm().leave_types;
    this.updatePolicyField('leave_types', enabled ? [...new Set([...current, type])] : current.filter((item) => item !== type));
  }

  updatePolicyField<K extends keyof LeavePolicyForm>(field: K, value: LeavePolicyForm[K]): void {
    this.policyForm.update(policy => ({...policy, [field]: value}));
  }

  openPolicyForm(): void {
    const existing = this.leaveService.policies().find(policy => policy.active) ?? this.leaveService.policies()[0];
    if (existing) {
      this.policyForm.update(form => ({ ...form, ...existing }));
    } else {
      const year = new Date().getFullYear();
      this.policyForm.update(form => ({ ...form, financial_year_start: `${year}-04-01`, financial_year_end: `${year + 1}-03-31`, effective_date: `${year}-04-01` }));
    }
    this.showPolicyForm.set(true);
  }
  savePolicy(): void {
    const policy = this.policyForm();
    if (!policy.financial_year_start || !policy.financial_year_end || !policy.effective_date) {
      this.notification.show('Enter financial year dates and effective date.', 'error');
      return;
    }
    if (policy.financial_year_end <= policy.financial_year_start || policy.effective_date < policy.financial_year_start || policy.effective_date > policy.financial_year_end) {
      this.notification.show('Check the financial year and effective date.', 'error');
      return;
    }
    const holidays = this.configuredPolicyHolidays();
    if (holidays.some((holiday) => holiday.date < policy.financial_year_start || holiday.end_date > policy.financial_year_end || holiday.end_date < holiday.date)
      || holidays.some((holiday, index) => holidays.slice(index + 1).some((next) => holiday.date <= next.end_date && holiday.end_date >= next.date))) {
      this.notification.show('Ensure every holiday range is valid, within the financial year, and does not overlap another holiday.', 'error');
      return;
    }
    if (this.weeklyOffDays().length === WEEKDAYS.length) {
      this.notification.show('At least one working day must remain in the week.', 'error');
      return;
    }
    this.leaveService.savePolicy(this.policyForm(), ok => {
      if (!ok) { this.notification.show('Unable to save leave policy.', 'error'); return; }
      this.notification.show('Leave policy version created.', 'success'); this.showPolicyForm.set(false);
    });
  }

  // Tab counts
  readonly allCount = computed(() => this.records().length);
  readonly fullDayCount = computed(
    () => this.records().filter((r) => r.schedule === 'Full Day').length
  );
  readonly halfDayCount = computed(
    () => this.records().filter((r) => r.schedule === 'Half Day').length
  );
  readonly wfhCount = computed(
    () => this.records().filter((r) => r.schedule === 'Work From Home').length
  );

  // Filtered + Searched list
  readonly filteredRecords = computed(() => {
    const tab = this.activeTab();
    const status = this.statusFilter();
    const query = this.searchQuery().trim().toLowerCase();

    return this.records().filter((item) => {
      const selectedEmployeeId = this.selectedEmployee();
      if (selectedEmployeeId && this.leaveService.adminRequests().find(r => r.id === item.id)?.employee_id !== selectedEmployeeId) return false;
      const selectedLeaveType = this.leaveTypeFilter();
      if (selectedLeaveType && !item.leaveType.toUpperCase().includes(selectedLeaveType)) return false;
      const request = this.leaveService.adminRequests().find(r => r.id === item.id);
      if (this.dateFromFilter() && (request?.from_date ?? '') < this.dateFromFilter()) return false;
      if (this.dateToFilter() && (request?.to_date ?? '') > this.dateToFilter()) return false;
      if (tab !== 'All' && item.schedule !== tab) return false;
      if (status !== 'All' && item.status !== status) return false;
      if (query) {
        if (!item.employeeName.toLowerCase().includes(query)) return false;
      }
      return true;
    });
  });

  readonly paginatedRecords = computed(() => {
    const start = (this.currentPage() - 1) * this.pageSize();
    return this.filteredRecords().slice(start, start + this.pageSize());
  });

  @HostListener('document:click')
  onDocumentClick(): void {
    if (this.showFilterMenu()) {
      this.showFilterMenu.set(false);
    }
  }

  setTab(tab: LeaveScheduleTab): void {
    this.activeTab.set(tab);
    this.currentPage.set(1);
  }

  onSearchChange(query: string): void {
    this.searchQuery.set(query);
    this.currentPage.set(1);
  }

  toggleFilterMenu(event: Event): void {
    event.stopPropagation();
    this.showFilterMenu.update((v) => !v);
  }

  setStatusFilter(status: 'All' | LeaveMgmtStatus): void {
    this.statusFilter.set(status);
    this.currentPage.set(1);
    this.showFilterMenu.set(false);
  }

  openDetailsModal(item: LeaveActivityRecord): void {
    this.selectedApplication.set(item);
  }

  closeDetailsModal(): void {
    this.selectedApplication.set(null);
  }

  approveSelected(): void {
    const current = this.selectedApplication();
    if (!current) return;
    this.updateApplicationStatus(current.id, 'Approved');
    this.notification.show(
      `Leave request for ${current.employeeName} approved.`,
      'success'
    );
    this.closeDetailsModal();
  }

  rejectSelected(): void {
    const current = this.selectedApplication();
    if (!current) return;
    this.updateApplicationStatus(current.id, 'Rejected');
    this.notification.show(
      `Leave request for ${current.employeeName} rejected.`,
      'info'
    );
    this.closeDetailsModal();
  }

  downloadAttachment(fileName: string): void {
    this.notification.show(`Preparing download for ${fileName}...`, 'info');
  }

  private updateApplicationStatus(id: string, status: LeaveMgmtStatus): void {
    this.notification.show(`Request actions are handled through Approval Hub.`, 'info');
  }
}
