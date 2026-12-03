import {
  ChangeDetectionStrategy,
  Component,
  HostListener,
  computed,
  inject,
  signal,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { Router } from '@angular/router';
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
  private readonly router = inject(Router);
  private readonly leaveService = inject(LeaveService);
  private readonly notification = inject(NotificationService);
  readonly auth = inject(AuthService);

  // Dummy 8 KPI & Leave Balance Cards
  readonly summaryCards: LeaveSummaryCard[] = [
    {
      key: 'casual',
      count: '05',
      meta: '/ 07 Days Available',
      label: 'Casual Leaves',
      icon: 'umbrella',
      iconColor: '#3B82F6',
      iconBg: '#EFF6FF',
    },
    {
      key: 'sick',
      count: '03',
      meta: '/ 10 Days Available',
      label: 'Sick Leaves',
      icon: 'calendar-medical',
      iconColor: '#D97706',
      iconBg: '#FEF9C3',
    },
    {
      key: 'privilege',
      count: '06',
      meta: '/ 18 Days Available',
      label: 'Privilege Leaves',
      icon: 'calendar-check',
      iconColor: '#7C3AED',
      iconBg: '#F3E8FF',
    },
    {
      key: 'requested',
      count: '02',
      meta: 'Requests Submitted',
      label: 'Requested Leaves',
      icon: 'clipboard-check',
      iconColor: '#059669',
      iconBg: '#ECFDF5',
    },
    {
      key: 'pending',
      count: '12',
      meta: 'Awaiting Approval',
      label: 'Pending Leaves',
      icon: 'hourglass',
      iconColor: '#D97706',
      iconBg: '#FFF7ED',
    },
    {
      key: 'approved',
      count: '12',
      meta: 'Requests Approved',
      label: 'Approved Leaves',
      icon: 'check-circle',
      iconColor: '#16A34A',
      iconBg: '#ECFDF5',
    },
    {
      key: 'rejected',
      count: '12',
      meta: 'Requests Rejected',
      label: 'Rejected Leaves',
      icon: 'ban',
      iconColor: '#EF4444',
      iconBg: '#FEF2F2',
    },
    {
      key: 'available',
      count: '12',
      meta: 'Total Days Remaining',
      label: 'Available Leaves',
      icon: 'calendar-clock',
      iconColor: '#0D9488',
      iconBg: '#ECFEFF',
    },
  ];

  // Dummy Upcoming Holidays
  readonly upcomingHolidays: UpcomingHolidayItem[] = [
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
  ];

  // Dummy Leave Policy Rules
  readonly leavePolicyRules: LeavePolicyRuleItem[] = [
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
  ];

  // Shared Leave Applications & History
  readonly leaveApplications = this.leaveService.leaveApplications;

  // Table Filter & Pagination state
  readonly filterOptions = ['All', 'Pending Approval', 'Approved', 'Rejected'] as const;
  readonly selectedStatusFilter = signal<string>('All');
  readonly showFilterMenu = signal(false);
  readonly currentPage = signal(1);
  readonly pageSize = 10;

  readonly filteredRequests = computed(() => {
    const filter = this.selectedStatusFilter();
    const list = this.leaveApplications();
    if (filter === 'All') return list;
    return list.filter((item) => item.status === filter);
  });

  readonly paginatedRequests = computed(() => {
    const start = (this.currentPage() - 1) * this.pageSize;
    return this.filteredRequests().slice(start, start + this.pageSize);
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

  applyStatusFilter(status: string): void {
    this.selectedStatusFilter.set(status);
    this.currentPage.set(1);
    this.showFilterMenu.set(false);
  }

  reapplyLeave(item: LeaveApplicationRecord): void {
    void this.router.navigate(['/leave/request/apply'], {
      queryParams: { type: item.leaveType },
    });
  }

  cancelRequest(item: LeaveApplicationRecord): void {
    this.leaveService.cancelLeaveApplication(item.id);
    this.notification.show('Pending leave application cancelled.', 'info');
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
