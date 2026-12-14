import {
  ChangeDetectionStrategy,
  Component,
  HostListener,
  computed,
  inject,
  signal,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import { ButtonComponent } from '../../../../shared/ui/button/button.component';
import { DataTableComponent } from '../../../../shared/ui/data-table';
import { NotificationService } from '../../../../core/services/notification.service';
import { AuthService } from '../../../../core/services/auth.service';
import { LeaveApplicationRecord, LeaveService } from '../../data-access/leave.service';

export interface LeaveSummaryCard {
  key: string;
  count: string;
  meta: string;
  label: string;
  icon: string;
  iconColor: string;
  iconBg: string;
}

export interface UpcomingHolidayItem {
  id: string;
  month: string;
  day: string;
  title: string;
  subtitle: string;
  badge: string;
  theme: 'amber' | 'green' | 'blue';
}

export interface LeavePolicyRuleItem {
  id: string;
  title: string;
  description: string;
  icon: string;
  iconColor: string;
}

@Component({
  selector: 'app-leave-request',
  standalone: true,
  imports: [
    CommonModule,
    IconComponent,
    ButtonComponent,
    DataTableComponent,
  ],
  templateUrl: './leave-request.component.html',
  styleUrl: './leave-request.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LeaveRequestComponent {
  readonly leaveService = inject(LeaveService);
  private readonly notification = inject(NotificationService);
  readonly auth = inject(AuthService);
  constructor() { this.leaveService.loadMine(1, 25); }

  readonly summaryCardConfig = [
    {key:'casual', icon:'umbrella', iconColor:'#3B82F6', iconBg:'#EFF6FF'},
    {key:'privilege', icon:'calendar-check', iconColor:'#7C3AED', iconBg:'#F3E8FF'},
    {key:'approved', icon:'check-circle', iconColor:'#16A34A', iconBg:'#ECFDF5'},
    {key:'available', icon:'calendar-clock', iconColor:'#0D9488', iconBg:'#ECFEFF'},
  ];
  readonly summaryCards = computed(() => {
    const balances = this.leaveService.balances();
    const requests = this.leaveApplications();
    const cl = balances.find(x => x.leave_type === 'CL');
    const pl = balances.find(x => x.leave_type === 'PL');
    const approved = requests.filter(x => x.status === 'Approved').length;
    // The employee summary exposes CL and PL individually. Do not include
    // other configured/legacy balance rows that have no card in this view.
    const available = (cl?.available ?? 0) + (pl?.available ?? 0);
    return [
      {...this.summaryCardConfig[0], count: String(cl?.available ?? 0), meta: `${cl?.consumed ?? 0} consumed`, label: 'Casual Leave (CL)'},
      {...this.summaryCardConfig[1], count: String(pl?.available ?? 0), meta: `${pl?.consumed ?? 0} consumed`, label: 'Privilege Leave (PL)'},
      {...this.summaryCardConfig[2], count: String(approved), meta: 'Approved requests', label: 'Approved Leaves'},
      {...this.summaryCardConfig[3], count: String(available), meta: 'Available balance', label: 'Available Leaves'},
    ];
  });

  // Dummy Upcoming Holidays
  readonly upcomingHolidays: UpcomingHolidayItem[] = [];
  /* readonly upcomingHolidays: UpcomingHolidayItem[] = [
    {
      id: 'hol-1',
      month: 'NOV',
      day: '12',
      title: 'Diwali / Deepavali',
      subtitle: 'National Festival Holiday • Thursday',
      badge: 'Mandatory',
      theme: 'amber',
    },
    {
      id: 'hol-2',
      month: 'DEC',
      day: '25',
      title: 'Christmas Day',
      subtitle: 'Public Holiday • Friday',
      badge: 'Long W/E',
      theme: 'green',
    },
    {
      id: 'hol-3',
      month: 'JAN',
      day: '01',
      title: "New Year's Day 2027",
      subtitle: 'Company Declared Off • Friday',
      badge: 'Holiday',
      theme: 'blue',
    },
  ]; */

  // Dummy Leave Policy Rules
  readonly leavePolicyRules: LeavePolicyRuleItem[] = [];
  /* readonly leavePolicyRules: LeavePolicyRuleItem[] = [
    {
      id: 'rule-1',
      title: 'Notice Period:',
      description:
        'Apply > 3 days in advance for PL; casual leave requires at least 24h prior notification.',
      icon: 'bell',
      iconColor: '#2563EB',
    },
    {
      id: 'rule-2',
      title: 'Medical Proof:',
      description:
        'Doctor certificate mandatory for sick leave extending beyond 2 consecutive working days.',
      icon: 'file-text',
      iconColor: '#D97706',
    },
    {
      id: 'rule-3',
      title: 'Carry-Over Limit:',
      description:
        'Maximum 8 days of unused PL can roll over to FY 2027. Remaining balance is encashed.',
      icon: 'refresh-cw',
      iconColor: '#059669',
    },
  ]; */

  // Shared Leave Applications & History
  readonly leaveApplications = this.leaveService.leaveApplications;

  // Table Filter & Pagination state
  readonly filterOptions = ['All', 'Pending Approval', 'Approved', 'Rejected'] as const;
  readonly selectedStatusFilter = signal<string>('All');
  readonly showFilterMenu = signal(false);
  readonly currentPage = signal(1);
  readonly pageSize = signal(25);

  readonly filteredRequests = computed(() => {
    const filter = this.selectedStatusFilter();
    const list = this.leaveApplications();
    if (filter === 'All') return list;
    const statusByFilter: Record<string, LeaveApplicationRecord['status']> = {
      'Pending Approval': 'Pending Approval',
      Approved: 'Approved',
      Rejected: 'Rejected',
    };
    const expectedStatus = statusByFilter[filter];
    return list.filter((item) => item.status === expectedStatus);
  });

  readonly paginatedRequests = computed(() => {
    const start = (this.currentPage() - 1) * this.pageSize();
    return this.filteredRequests().slice(start, start + this.pageSize());
  });

  // View Details Modal state
  readonly selectedRequest = signal<LeaveApplicationRecord | null>(null);

  @HostListener('document:click')
  onDocumentClick(): void {
    if (this.showFilterMenu()) {
      this.showFilterMenu.set(false);
    }
  }

  toggleFilterMenu(event: Event): void {
    event.stopPropagation();
    this.showFilterMenu.update((open) => !open);
  }

  onPageSizeChange(size: number): void { this.pageSize.set(size); this.currentPage.set(1); this.leaveService.loadMine(1, size); }
  onPageChange(page: number): void { this.currentPage.set(page); this.leaveService.loadMine(page, this.pageSize()); }

  applyStatusFilter(status: string): void {
    this.selectedStatusFilter.set(status);
    this.currentPage.set(1);
    this.showFilterMenu.set(false);
  }

  cancelRequest(item: LeaveApplicationRecord): void {
    if (item.status !== 'Pending Approval') return;
    if (!window.confirm('Cancel this pending leave request?')) return;
    this.leaveService.cancel(item.id, ok => this.notification.show(ok ? 'Leave cancellation recorded.' : 'Unable to cancel leave request.', ok ? 'success' : 'error'));
  }

  viewRequest(item: LeaveApplicationRecord): void {
    this.selectedRequest.set(item);
  }

  closeViewModal(): void {
    this.selectedRequest.set(null);
  }

  downloadPdf(section: string): void {
    this.notification.show(`${section} PDF download prepared.`, 'info');
  }
}
