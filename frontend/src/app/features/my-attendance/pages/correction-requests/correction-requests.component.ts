import {
  ChangeDetectionStrategy,
  Component,
  HostListener,
  OnInit,
  computed,
  inject,
  signal,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import { ButtonComponent } from '../../../../shared/ui/button/button.component';
import { DataTableComponent } from '../../../../shared/ui/data-table';
import { NotificationService } from '../../../../core/services/notification.service';
import {
  CorrectionRequestItem,
  MyAttendanceService,
} from '../../data-access/my-attendance.service';

type StatusFilter = 'All' | 'Pending Approval' | 'Approved' | 'Rejected' | 'Withdrawn';

@Component({
  selector: 'app-correction-requests',
  standalone: true,
  imports: [CommonModule, IconComponent, ButtonComponent, DataTableComponent],
  templateUrl: './correction-requests.component.html',
  styleUrl: './correction-requests.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class CorrectionRequestsComponent implements OnInit {
  readonly attendanceService = inject(MyAttendanceService);
  private readonly notification = inject(NotificationService);

  readonly searchQuery = signal('');
  readonly statusFilter = signal<StatusFilter>('All');
  readonly statusOptions: Array<StatusFilter> = [
    'All',
    'Pending Approval',
    'Approved',
    'Rejected',
    'Withdrawn',
  ];
  readonly showFilterMenu = signal(false);
  readonly currentPage = signal(1);
  readonly pageSize = signal(25);

  // Modal state
  readonly showCorrectionModal = signal(false);
  readonly submitting = signal(false);
  readonly correctDate = signal(this.todayIso());
  readonly startTime = signal('09:00');
  readonly endTime = signal('18:00');
  readonly reason = signal('');
  readonly reasonError = signal('');

  ngOnInit(): void {
    this.loadRequests();
  }

  loadRequests(): void {
    this.attendanceService
      .loadMyCorrectionRequests({
        search: this.searchQuery(),
        status: this.statusFilter(),
        page: this.currentPage(),
        pageSize: this.pageSize(),
      })
      .subscribe();
  }

  private todayIso(): string {
    const now = new Date();
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
  }

  readonly totalCount = computed(() => this.attendanceService.correctionsSummary().total);
  readonly pendingCount = computed(() => this.attendanceService.correctionsSummary().pending);
  readonly approvedCount = computed(() => this.attendanceService.correctionsSummary().approved);

  readonly paginatedRequests = computed(() => this.attendanceService.correctionRequests());

  @HostListener('document:click')
  onDocumentClick(): void {
    if (this.showFilterMenu()) {
      this.showFilterMenu.set(false);
    }
  }

  toggleFilterMenu(event: Event): void {
    event.stopPropagation();
    this.showFilterMenu.update((v) => !v);
  }

  setStatusFilter(status: StatusFilter): void {
    this.statusFilter.set(status);
    this.currentPage.set(1);
    this.showFilterMenu.set(false);
    this.loadRequests();
  }

  onSearchChange(query: string): void {
    this.searchQuery.set(query);
    this.currentPage.set(1);
    this.loadRequests();
  }

  onPageChange(page: number): void {
    this.currentPage.set(page);
    this.loadRequests();
  }
  onPageSizeChange(size: number): void { this.pageSize.set(size); this.currentPage.set(1); this.loadRequests(); }

  openCorrectionModal(): void {
    this.correctDate.set(this.todayIso());
    this.startTime.set('09:00');
    this.endTime.set('18:00');
    this.reason.set('');
    this.reasonError.set('');
    this.showCorrectionModal.set(true);
  }

  closeCorrectionModal(): void {
    this.showCorrectionModal.set(false);
    this.reasonError.set('');
  }

  submitCorrection(): void {
    if (this.submitting()) return;
    if (!this.correctDate() || !this.startTime() || !this.endTime()) {
      this.notification.show('Please fill in date, start time, and end time.', 'error');
      return;
    }

    if (this.endTime() <= this.startTime()) {
      this.notification.show('End time must be after start time.', 'error');
      return;
    }

    if (!this.reason().trim()) {
      this.reasonError.set('Please explain why attendance correction is needed.');
      this.notification.show('Reason is required to submit a correction request.', 'error');
      return;
    }

    this.submitting.set(true);
    this.attendanceService
      .submitCorrectionRequest({
        correctDate: this.correctDate(),
        startTime: this.startTime(),
        endTime: this.endTime(),
        reason: this.reason(),
      })
      .subscribe({
        next: (res) => {
          this.submitting.set(false);
          this.closeCorrectionModal();
          this.currentPage.set(1);
          const approver = res.data?.approver || 'Project Manager';
          this.notification.show(`Correction request submitted to ${approver}.`, 'success');
          this.loadRequests();
        },
        error: (err) => {
          this.submitting.set(false);
          this.notification.show(
            err.message || 'Could not submit correction request.',
            'error'
          );
        },
      });
  }

  cancelRequest(item: CorrectionRequestItem): void {
    this.attendanceService.cancelCorrectionRequest(item.id).subscribe({
      next: () => {
        this.notification.show('Correction request withdrawn.', 'info');
        this.loadRequests();
      },
      error: (err) => {
        this.notification.show(
          err.message || 'Could not withdraw correction request.',
          'error'
        );
      },
    });
  }
}
