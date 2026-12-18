import { CommonModule, DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  OnDestroy,
  OnInit,
  computed,
  inject,
  signal,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { DomSanitizer, SafeHtml } from '@angular/platform-browser';
import { ActivatedRoute, Router } from '@angular/router';
import { NotificationService } from '../../../../core/services/notification.service';
import { DataTableComponent } from '../../../../shared/ui/data-table/data-table.component';
import { ModalComponent } from '../../../../shared/ui/modal/modal.component';
import { AttachmentPreviewModalComponent } from '../../components/attachment-preview-modal/attachment-preview-modal.component';
import {
  NoticeAdminDetail,
  NoticeAttachmentDto,
  NoticeRecipientReportItem,
  formatAttachmentSize,
} from '../../data-access/notice-board.models';
import { NoticeBoardService } from '../../data-access/notice-board.service';

@Component({
  selector: 'app-notice-admin-detail',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    DatePipe,
    DataTableComponent,
    ModalComponent,
    AttachmentPreviewModalComponent,
  ],
  templateUrl: './notice-admin-detail.component.html',
  styleUrl: './notice-admin-detail.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class NoticeAdminDetailComponent implements OnInit, OnDestroy {
  private readonly noticeService = inject(NoticeBoardService);
  private readonly toast = inject(NotificationService);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly sanitizer = inject(DomSanitizer);

  private pendingPollTimer: ReturnType<typeof setTimeout> | null = null;
  private pendingPollAttempts = 0;

  readonly loading = signal<boolean>(true);
  readonly notice = signal<NoticeAdminDetail | null>(null);
  readonly previewAttachment = signal<NoticeAttachmentDto | null>(null);

  readonly recipientPage = signal<number>(1);
  readonly recipientPageSize = signal<number>(25);
  readonly recipientSearch = signal<string>('');

  readonly retryingLogId = signal<string | null>(null);
  readonly retryingAll = signal<boolean>(false);

  // Deactivate modal
  readonly showDeactivateModal = signal<boolean>(false);
  deactivationReason = '';
  readonly deactivating = signal<boolean>(false);

  // Publish modal (if opening a DRAFT detail)
  readonly showPublishModal = signal<boolean>(false);
  readonly publishing = signal<boolean>(false);
  readonly estimatedRecipients = signal<number>(0);

  readonly safeMessageHtml = computed<SafeHtml>(() => {
    const html = this.notice()?.message || '';
    return this.sanitizer.bypassSecurityTrustHtml(html);
  });

  ngOnInit(): void {
    this.loadDetail();
  }

  ngOnDestroy(): void {
    this.clearPendingPoll();
  }

  private clearPendingPoll(): void {
    if (this.pendingPollTimer !== null) {
      clearTimeout(this.pendingPollTimer);
      this.pendingPollTimer = null;
    }
  }

  private schedulePendingPollIfNeeded(detail: NoticeAdminDetail): void {
    this.clearPendingPoll();
    if (
      detail.status === 'ACTIVE' &&
      detail.send_email &&
      (detail.metrics?.email_pending_count ?? 0) > 0 &&
      this.pendingPollAttempts < 12
    ) {
      this.pendingPollTimer = setTimeout(() => {
        this.pendingPollAttempts++;
        this.loadDetail(true);
      }, 5000);
    } else {
      this.pendingPollAttempts = 0;
    }
  }

  loadDetail(silent = false): void {
    const id = this.route.snapshot.paramMap.get('id');
    if (!id) {
      void this.router.navigate(['/notice-board']);
      return;
    }
    if (!silent) {
      this.loading.set(true);
    }
    this.noticeService
      .getNoticeAdminDetail(
        id,
        this.recipientPage(),
        this.recipientPageSize(),
        this.recipientSearch(),
        silent
      )
      .subscribe({
        next: (detail) => {
          this.notice.set(detail);
          this.loading.set(false);
          this.schedulePendingPollIfNeeded(detail);
          if (detail.status === 'DRAFT' && detail.recipient_filters) {
            this.noticeService.previewRecipients(detail.recipient_filters).subscribe({
              next: (preview) => this.estimatedRecipients.set(preview.total_recipients),
              error: () => this.estimatedRecipients.set(0),
            });
          }
        },
        error: (err) => {
          this.loading.set(false);
          if (!silent) {
            this.toast.error(err?.message || 'Unable to load notice details.');
            void this.router.navigate(['/notice-board']);
          }
        },
      });
  }

  editDraft(): void {
    const n = this.notice();
    if (!n || n.status !== 'DRAFT') return;
    void this.router.navigate(['/notice-board/edit', n.id]);
  }

  onRecipientSearchChange(value: string): void {
    this.recipientSearch.set(value);
    this.recipientPage.set(1);
    this.loadDetail();
  }

  onRecipientPageChange(page: number): void {
    this.recipientPage.set(page);
    this.loadDetail();
  }

  onRecipientPageSizeChange(size: number): void {
    this.recipientPageSize.set(size);
    this.recipientPage.set(1);
    this.loadDetail();
  }

  formatSize(bytes: number): string {
    return formatAttachmentSize(bytes);
  }

  openPreview(att: NoticeAttachmentDto): void {
    this.previewAttachment.set(att);
  }

  downloadAttachment(att: NoticeAttachmentDto): void {
    const n = this.notice();
    if (!n) return;
    this.noticeService.fetchAttachmentBlob(n.id, att.id, false).subscribe({
      next: (blob) => {
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = att.original_file_name;
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      },
      error: (err) => this.toast.error(err?.message || 'Failed to download attachment.'),
    });
  }

  retrySingleEmail(row: NoticeRecipientReportItem): void {
    const n = this.notice();
    if (!n || !row.email_log_id || this.retryingLogId()) return;
    this.retryingLogId.set(row.email_log_id);
    this.noticeService.retryEmail(n.id, row.email_log_id).subscribe({
      next: (res) => {
        this.retryingLogId.set(null);
        const status = String(res['email_status'] || '');
        if (status === 'SENT') {
          this.toast.success(`Email re-sent to ${row.email}.`);
        } else {
          this.toast.error(`Retry attempt finished with status: ${status || 'FAILED'}.`);
        }
        this.loadDetail();
      },
      error: (err) => {
        this.retryingLogId.set(null);
        this.toast.error(err?.message || 'Failed to retry email delivery.');
      },
    });
  }

  retryAllFailed(): void {
    const n = this.notice();
    if (!n || this.retryingAll()) return;
    this.retryingAll.set(true);
    this.noticeService.retryFailedEmails(n.id).subscribe({
      next: (res) => {
        this.retryingAll.set(false);
        this.toast.success(
          `Retried ${res.retried} failed email(s): ${res.sent} sent, ${res.failed} failed.`
        );
        this.loadDetail();
      },
      error: (err) => {
        this.retryingAll.set(false);
        this.toast.error(err?.message || 'Failed to retry failed emails.');
      },
    });
  }

  openPublishModal(): void {
    this.showPublishModal.set(true);
  }

  openDeactivate(): void {
    this.deactivationReason = '';
    this.showDeactivateModal.set(true);
  }

  closeDeactivate(): void {
    if (this.deactivating()) return;
    this.showDeactivateModal.set(false);
  }

  confirmDeactivate(): void {
    const n = this.notice();
    if (!n || this.deactivating()) return;
    const reason = this.deactivationReason.trim();
    if (!reason) {
      this.toast.error('Please enter a deactivation reason.');
      return;
    }
    this.deactivating.set(true);
    this.noticeService.deactivateNotice(n.id, reason).subscribe({
      next: (updated) => {
        this.deactivating.set(false);
        this.showDeactivateModal.set(false);
        this.notice.set(updated);
        this.toast.success('Notice deactivated successfully.');
      },
      error: (err) => {
        this.deactivating.set(false);
        this.toast.error(err?.message || 'Unable to deactivate notice.');
      },
    });
  }

  confirmPublishDraft(): void {
    const n = this.notice();
    if (!n || this.publishing()) return;
    this.publishing.set(true);
    this.noticeService.publishNotice(n.id).subscribe({
      next: (updated) => {
        this.publishing.set(false);
        this.showPublishModal.set(false);
        this.notice.set(updated);
        this.schedulePendingPollIfNeeded(updated);
        this.toast.success('Notice published successfully.');
      },
      error: (err) => {
        this.publishing.set(false);
        this.toast.error(err?.message || 'Unable to publish notice.');
      },
    });
  }
}
