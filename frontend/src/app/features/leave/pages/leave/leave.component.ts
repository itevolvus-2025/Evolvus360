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

@Component({
  selector: 'app-leave',
  standalone: true,
  imports: [CommonModule, IconComponent, ButtonComponent, DataTableComponent],
  templateUrl: './leave.component.html',
  styleUrl: './leave.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LeaveComponent {
  private readonly notification = inject(NotificationService);

  // Top 4 KPI Cards (Matching Design)
  readonly kpiCards: LeaveMgmtKpiCard[] = [
    { key: 'total', count: '6', label: 'Total On Leave', icon: 'users' },
    { key: 'annual', count: '3', label: 'Annual Leave', icon: 'calendar' },
    { key: 'sick', count: '3', label: 'Sick Leave', icon: 'face-smile' },
    { key: 'other', count: '3', label: 'Other Leave', icon: 'briefcase' },
  ];

  // Dummy Leave Activity Records (Matching Screenshots)
  readonly records = signal<LeaveActivityRecord[]>([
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
        meta: '1.4 MB • St. Jude Medical Clinic • Digitally signed',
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
        meta: '420 KB • Signed by Team Lead',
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
  readonly pageSize = 10;

  // Details Modal state
  readonly selectedApplication = signal<LeaveActivityRecord | null>(null);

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
      if (tab !== 'All' && item.schedule !== tab) return false;
      if (status !== 'All' && item.status !== status) return false;
      if (query) {
        const haystack =
          `${item.employeeName} ${item.employeeCode} ${item.leaveType} ${item.designation} ${item.department} ${item.status}`.toLowerCase();
        if (!haystack.includes(query)) return false;
      }
      return true;
    });
  });

  readonly paginatedRecords = computed(() => {
    const start = (this.currentPage() - 1) * this.pageSize;
    return this.filteredRecords().slice(start, start + this.pageSize);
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
    this.records.update((list) =>
      list.map((item) => (item.id === id ? { ...item, status } : item))
    );
  }
}
