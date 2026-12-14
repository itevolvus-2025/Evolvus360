import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  OnInit,
  ViewChild,
  inject,
  signal,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterLink } from '@angular/router';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import { ButtonComponent } from '../../../../shared/ui/button/button.component';
import { DataTableComponent } from '../../../../shared/ui/data-table';
import { NotificationService } from '../../../../core/services/notification.service';
import {
  AttendanceImportResult,
  AttendanceReminderConfig,
  AttendanceUploadLogItem,
  EmployeeAttendanceService,
  PendingUploadStatus,
} from '../../data-access/employee-attendance.service';

@Component({
  selector: 'app-upload-attendance',
  standalone: true,
  imports: [CommonModule, RouterLink, IconComponent, ButtonComponent, DataTableComponent],
  templateUrl: './upload-attendance.component.html',
  styleUrl: './upload-attendance.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class UploadAttendanceComponent implements OnInit {
  private readonly attendanceService = inject(EmployeeAttendanceService);
  private readonly notification = inject(NotificationService);

  @ViewChild('excelInput') excelInput?: ElementRef<HTMLInputElement>;

  readonly selectedFile = signal<File | null>(null);
  readonly isDragging = signal(false);
  readonly isUploading = signal(false);
  readonly uploadError = signal('');
  readonly importResult = signal<AttendanceImportResult | null>(null);

  readonly reminderConfig = signal<AttendanceReminderConfig | null>(null);
  readonly reminderLoading = signal(false);
  readonly sendingReminder = signal(false);
  readonly reminderFeedback = signal('');

  readonly pendingStatus = signal<PendingUploadStatus | null>(null);
  readonly pendingLoading = signal(false);
  readonly sendingPendingReminder = signal(false);
  readonly pendingFeedback = signal('');

  readonly uploadHistory = signal<AttendanceUploadLogItem[]>([]);
  readonly historyLoading = signal(false);
  readonly historySearch = signal('');
  readonly historyPage = signal(1);
  readonly historyPageSize = signal(25);
  readonly historyTotal = signal(0);

  ngOnInit(): void {
    this.loadReminderConfig();
    this.loadPendingStatus();
    this.loadUploadHistory();
  }

  loadReminderConfig(): void {
    this.reminderLoading.set(true);
    this.attendanceService.getReminderConfig().subscribe({
      next: (res) => {
        this.reminderConfig.set(res.data);
        this.reminderLoading.set(false);
      },
      error: () => {
        this.reminderLoading.set(false);
      },
    });
  }

  loadPendingStatus(): void {
    this.pendingLoading.set(true);
    this.attendanceService.getPendingUploadStatus().subscribe({
      next: (res) => {
        this.pendingStatus.set(res.data);
        this.pendingLoading.set(false);
      },
      error: () => {
        this.pendingLoading.set(false);
      },
    });
  }

  loadUploadHistory(): void {
    this.historyLoading.set(true);
    this.attendanceService
      .getUploadHistory({
        search: this.historySearch(),
        page: this.historyPage(),
        pageSize: this.historyPageSize(),
      })
      .subscribe({
        next: (res) => {
          this.uploadHistory.set(res.data?.items ?? []);
          this.historyTotal.set(res.data?.total ?? 0);
          this.historyLoading.set(false);
        },
        error: () => {
          this.historyLoading.set(false);
        },
      });
  }

  onHistorySearchChange(val: string): void {
    this.historySearch.set(val);
    this.historyPage.set(1);
    this.loadUploadHistory();
  }

  onHistoryPageChange(page: number): void {
    this.historyPage.set(page);
    this.loadUploadHistory();
  }
  onHistoryPageSizeChange(size: number): void { this.historyPageSize.set(size); this.historyPage.set(1); this.loadUploadHistory(); }

  triggerFileBrowse(): void {
    this.excelInput?.nativeElement?.click();
  }

  onFileSelected(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    if (file) {
      this.pickFile(file);
    }
    input.value = '';
  }

  onDragOver(event: DragEvent): void {
    event.preventDefault();
    this.isDragging.set(true);
  }

  onDragLeave(event: DragEvent): void {
    event.preventDefault();
    this.isDragging.set(false);
  }

  onDrop(event: DragEvent): void {
    event.preventDefault();
    this.isDragging.set(false);
    const file = event.dataTransfer?.files?.[0];
    if (file) {
      this.pickFile(file);
    }
  }

  clearFile(): void {
    this.selectedFile.set(null);
    this.uploadError.set('');
    this.importResult.set(null);
  }

  private pickFile(file: File): void {
    const ext = file.name.split('.').pop()?.toLowerCase() || '';
    if (ext !== 'xlsx') {
      const msg = 'Please select a valid .xlsx Excel workbook.';
      this.uploadError.set(msg);
      this.selectedFile.set(null);
      this.notification.show(msg, 'error');
      return;
    }
    this.selectedFile.set(file);
    this.uploadError.set('');
    this.importResult.set(null);
  }

  submitUpload(): void {
    const file = this.selectedFile();
    if (!file || this.isUploading()) return;

    this.isUploading.set(true);
    this.uploadError.set('');
    this.importResult.set(null);

    this.attendanceService.importExcel(file).subscribe({
      next: (res) => {
        const data = res.data;
        this.isUploading.set(false);
        this.importResult.set(data);

        if (data.imported_count > 0) {
          this.notification.show(
            `${data.imported_count} attendance record(s) imported successfully.`,
            'success'
          );
          this.loadUploadHistory();
          this.loadPendingStatus();
        }

        if (data.unmatched_names && data.unmatched_names.length > 0) {
          const msg = `Employee name(s) not matched: ${data.unmatched_names.join(', ')}`;
          this.uploadError.set(msg);
          this.notification.show(msg, 'error');
        } else if (data.imported_count === 0) {
          const msg =
            'No matching active employee attendance records were found in the Excel sheet.';
          this.uploadError.set(msg);
          this.notification.show(msg, 'error');
        }
      },
      error: (err) => {
        this.isUploading.set(false);
        const msg = err.message || 'Excel attendance import failed.';
        this.uploadError.set(msg);
        this.notification.show(msg, 'error');
      },
    });
  }

  sendReminderNow(): void {
    if (this.sendingReminder()) return;
    this.sendingReminder.set(true);
    this.reminderFeedback.set('');
    this.attendanceService.sendUploadReminder().subscribe({
      next: (res) => {
        const data = res.data;
        this.sendingReminder.set(false);
        if (!data.recipients || data.recipients.length === 0) {
          const msg =
            'No HR recipients found. Add an active HR role user or configure ATTENDANCE_REMINDER_EMAILS in backend .env.';
          this.reminderFeedback.set(msg);
          this.notification.show(msg, 'error');
          return;
        }
        const msg = `Sent ${data.sent_count} email(s) (${data.failed_count} failed) to: ${data.recipients.join(', ')}`;
        this.reminderFeedback.set(msg);
        this.notification.show(
          data.failed_count === 0
            ? `Reminder email sent to ${data.sent_count} HR recipient(s).`
            : `Sent ${data.sent_count}, failed ${data.failed_count}. Check email service configuration.`,
          data.failed_count === 0 ? 'success' : 'error'
        );
      },
      error: (err) => {
        this.sendingReminder.set(false);
        const msg = err.message || 'Could not send reminder email.';
        this.reminderFeedback.set(msg);
        this.notification.show(msg, 'error');
      },
    });
  }

  sendPendingReminderNow(): void {
    if (this.sendingPendingReminder()) return;
    this.sendingPendingReminder.set(true);
    this.pendingFeedback.set('');
    this.attendanceService.sendPendingUploadReminder().subscribe({
      next: (res) => {
        const data = res.data;
        this.sendingPendingReminder.set(false);
        if (data.status === 'up_to_date') {
          const msg = 'All recent working days have attendance uploads recorded. No pending alert needed.';
          this.pendingFeedback.set(msg);
          this.notification.show(msg, 'success');
          return;
        }
        if (!data.recipients || data.recipients.length === 0) {
          const msg = 'No HR recipients configured for pending upload alerts.';
          this.pendingFeedback.set(msg);
          this.notification.show(msg, 'error');
          return;
        }
        const msg = `Sent pending reminder (${data.pending_dates.length} day(s) pending) to ${data.sent_count} HR recipient(s).`;
        this.pendingFeedback.set(msg);
        this.notification.show(msg, data.failed_count === 0 ? 'success' : 'error');
        this.loadPendingStatus();
      },
      error: (err) => {
        this.sendingPendingReminder.set(false);
        const msg = err.message || 'Could not send pending upload reminder.';
        this.pendingFeedback.set(msg);
        this.notification.show(msg, 'error');
      },
    });
  }

  formatFileSize(bytes: number): string {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }
}
