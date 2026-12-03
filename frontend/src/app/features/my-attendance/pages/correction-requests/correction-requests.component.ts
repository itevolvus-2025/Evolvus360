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
import {
  CorrectionRequestItem,
  MyAttendanceService,
} from '../../data-access/my-attendance.service';

@Component({
  selector: 'app-correction-requests',
  standalone: true,
  imports: [CommonModule, IconComponent, ButtonComponent, DataTableComponent],
  templateUrl: './correction-requests.component.html',
  styleUrl: './correction-requests.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class CorrectionRequestsComponent {
  readonly attendanceService = inject(MyAttendanceService);
  private readonly notification = inject(NotificationService);

  readonly searchQuery = signal('');
  readonly statusFilter = signal<'All' | 'Pending Approval' | 'Approved' | 'Rejected'>('All');
  readonly statusOptions: Array<'All' | 'Pending Approval' | 'Approved' | 'Rejected'> = [
    'All',
    'Pending Approval',
    'Approved',
    'Rejected',
  ];
  readonly showFilterMenu = signal(false);
  readonly currentPage = signal(1);
  readonly pageSize = 10;

  // Modal state
  readonly showCorrectionModal = signal(false);
  readonly correctDate = signal('2026-11-21');
  readonly startTime = signal('09:30');
  readonly endTime = signal('18:30');
  readonly reason = signal('');
  readonly reasonError = signal('');

  readonly totalCount = computed(() => this.attendanceService.correctionRequests().length);
  readonly pendingCount = computed(
    () =>
      this.attendanceService
        .correctionRequests()
        .filter((r) => r.status === 'Pending Approval').length
  );
  readonly approvedCount = computed(
    () =>
      this.attendanceService
        .correctionRequests()
        .filter((r) => r.status === 'Approved').length
  );

  readonly filteredRequests = computed(() => {
    const query = this.searchQuery().trim().toLowerCase();
    const filter = this.statusFilter();

    return this.attendanceService.correctionRequests().filter((item) => {
      if (filter !== 'All' && item.status !== filter) return false;
      if (query) {
        const hay = `${item.displayDate} ${item.reason} ${item.approver} ${item.status}`.toLowerCase();
        if (!hay.includes(query)) return false;
      }
      return true;
    });
  });

  readonly paginatedRequests = computed(() => {
    const start = (this.currentPage() - 1) * this.pageSize;
    return this.filteredRequests().slice(start, start + this.pageSize);
  });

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

  setStatusFilter(status: 'All' | 'Pending Approval' | 'Approved' | 'Rejected'): void {
    this.statusFilter.set(status);
    this.currentPage.set(1);
    this.showFilterMenu.set(false);
  }

  onSearchChange(query: string): void {
    this.searchQuery.set(query);
    this.currentPage.set(1);
  }

  openCorrectionModal(): void {
    this.correctDate.set('2026-11-21');
    this.startTime.set('09:30');
    this.endTime.set('18:30');
    this.reason.set('');
    this.reasonError.set('');
    this.showCorrectionModal.set(true);
  }

  closeCorrectionModal(): void {
    this.showCorrectionModal.set(false);
    this.reasonError.set('');
  }

  submitCorrection(): void {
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

    this.attendanceService.submitCorrectionRequest({
      correctDate: this.correctDate(),
      startTime: this.startTime(),
      endTime: this.endTime(),
      reason: this.reason(),
    });

    this.closeCorrectionModal();
    this.currentPage.set(1);
    this.notification.show('Correction request submitted to approver.', 'success');
  }

  cancelRequest(item: CorrectionRequestItem): void {
    this.attendanceService.cancelCorrectionRequest(item.id);
    this.notification.show('Correction request withdrawn.', 'info');
  }
}
