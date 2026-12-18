import { CommonModule, DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  OnInit,
  inject,
  signal,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { AuthService } from '../../../../core/services/auth.service';
import { NotificationService } from '../../../../core/services/notification.service';
import { DataTableComponent } from '../../../../shared/ui/data-table/data-table.component';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import { ModalComponent } from '../../../../shared/ui/modal/modal.component';
import {
  NoticeAdminListItem,
  NoticeStatus,
  NoticeSummaryCards,
} from '../../data-access/notice-board.models';
import { NoticeBoardService } from '../../data-access/notice-board.service';

@Component({
  selector: 'app-notice-management',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    DatePipe,
    DataTableComponent,
    IconComponent,
    ModalComponent,
  ],
  templateUrl: './notice-management.component.html',
  styleUrl: './notice-management.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class NoticeManagementComponent implements OnInit {
  private readonly noticeService = inject(NoticeBoardService);
  private readonly toast = inject(NotificationService);
  private readonly router = inject(Router);
  readonly auth = inject(AuthService);

  readonly loading = signal<boolean>(false);
  readonly items = signal<NoticeAdminListItem[]>([]);
  readonly summary = signal<NoticeSummaryCards>({
    total_notices: 0,
    active_notices: 0,
    inactive_notices: 0,
    total_email_failures: 0,
  });

  readonly page = signal<number>(1);
  readonly pageSize = signal<number>(25);
  readonly total = signal<number>(0);
  readonly totalPages = signal<number>(1);
  readonly search = signal<string>('');

  statusFilter: NoticeStatus | '' = '';

  // Deactivate modal state
  readonly deactivateTarget = signal<NoticeAdminListItem | null>(null);
  deactivationReason = '';
  readonly deactivating = signal<boolean>(false);

  // Publish confirm modal state
  readonly publishTarget = signal<NoticeAdminListItem | null>(null);
  readonly publishRecipientPreview = signal<number | null>(null);
  readonly publishing = signal<boolean>(false);

  ngOnInit(): void {
    this.loadNotices();
  }

  onSearchChange(value: string): void {
    this.search.set(value);
    this.page.set(1);
    this.loadNotices();
  }

  applyFilters(): void {
    this.page.set(1);
    this.loadNotices();
  }

  clearFilters(): void {
    this.search.set('');
    this.statusFilter = '';
    this.page.set(1);
    this.loadNotices();
  }

  onPageChange(nextPage: number): void {
    this.page.set(nextPage);
    this.loadNotices();
  }

  onPageSizeChange(nextSize: number): void {
    this.pageSize.set(nextSize);
    this.page.set(1);
    this.loadNotices();
  }

  loadNotices(): void {
    this.loading.set(true);
    this.noticeService
      .listNotices({
        search: this.search(),
        status: this.statusFilter,
        page: this.page(),
        page_size: this.pageSize(),
      })
      .subscribe({
        next: (res) => {
          this.items.set(res.items ?? []);
          this.total.set(res.pagination?.total ?? 0);
          this.totalPages.set(res.pagination?.total_pages ?? 1);
          if (res.summary) {
            this.summary.set(res.summary);
          }
          this.loading.set(false);
        },
        error: (err) => {
          this.loading.set(false);
          this.toast.error(err?.message || 'Failed to load notices.');
        },
      });
  }

  serialNumber(index: number): number {
    return (this.page() - 1) * this.pageSize() + index + 1;
  }

  viewNotice(item: NoticeAdminListItem): void {
    void this.router.navigate(['/notice-board/manage', item.id]);
  }

  editDraft(item: NoticeAdminListItem): void {
    void this.router.navigate(['/notice-board/edit', item.id]);
  }

  openPublishConfirm(item: NoticeAdminListItem): void {
    this.publishTarget.set(item);
    this.publishRecipientPreview.set(null);
    this.noticeService.getNoticeAdminDetail(item.id, 1, 1).subscribe({
      next: (detail) => {
        this.noticeService.previewRecipients(detail.recipient_filters).subscribe({
          next: (preview) => this.publishRecipientPreview.set(preview.total_recipients),
          error: () => this.publishRecipientPreview.set(0),
        });
      },
      error: () => this.publishRecipientPreview.set(null),
    });
  }

  closePublishConfirm(): void {
    if (this.publishing()) return;
    this.publishTarget.set(null);
    this.publishRecipientPreview.set(null);
  }

  confirmPublish(): void {
    const target = this.publishTarget();
    if (!target || this.publishing()) return;
    this.publishing.set(true);
    this.noticeService.publishNotice(target.id).subscribe({
      next: () => {
        this.publishing.set(false);
        this.publishTarget.set(null);
        this.toast.success(`Notice "${target.title}" published successfully.`);
        this.loadNotices();
      },
      error: (err) => {
        this.publishing.set(false);
        this.toast.error(err?.message || 'Unable to publish notice.');
      },
    });
  }

  openDeactivateModal(item: NoticeAdminListItem): void {
    this.deactivateTarget.set(item);
    this.deactivationReason = '';
  }

  closeDeactivateModal(): void {
    if (this.deactivating()) return;
    this.deactivateTarget.set(null);
    this.deactivationReason = '';
  }

  confirmDeactivate(): void {
    const target = this.deactivateTarget();
    if (!target || this.deactivating()) return;
    const trimmedReason = this.deactivationReason.trim();
    if (!trimmedReason) {
      this.toast.error('Please enter a deactivation reason.');
      return;
    }
    this.deactivating.set(true);
    this.noticeService.deactivateNotice(target.id, trimmedReason).subscribe({
      next: () => {
        this.deactivating.set(false);
        this.deactivateTarget.set(null);
        this.deactivationReason = '';
        this.toast.success(`Notice "${target.title}" has been deactivated.`);
        this.loadNotices();
      },
      error: (err) => {
        this.deactivating.set(false);
        this.toast.error(err?.message || 'Unable to deactivate notice.');
      },
    });
  }

  formatAttachmentSummary(item: NoticeAdminListItem): string {
    if (item.attachment_count === 0) return 'None';
    if (item.attachment_names.length <= 2) {
      return `${item.attachment_count} (${item.attachment_names.join(', ')})`;
    }
    return `${item.attachment_count} files (${item.attachment_names.slice(0, 2).join(', ')} +${item.attachment_names.length - 2})`;
  }
}
