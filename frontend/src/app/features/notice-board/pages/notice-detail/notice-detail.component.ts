import { CommonModule, DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  OnInit,
  computed,
  inject,
  signal,
} from '@angular/core';
import { DomSanitizer, SafeHtml } from '@angular/platform-browser';
import { ActivatedRoute, Router } from '@angular/router';
import { NotificationService } from '../../../../core/services/notification.service';
import { AttachmentPreviewModalComponent } from '../../components/attachment-preview-modal/attachment-preview-modal.component';
import {
  EmployeeNoticeDetail,
  NoticeAttachmentDto,
  formatAttachmentSize,
} from '../../data-access/notice-board.models';
import { NoticeBoardService } from '../../data-access/notice-board.service';

@Component({
  selector: 'app-notice-detail',
  standalone: true,
  imports: [CommonModule, DatePipe, AttachmentPreviewModalComponent],
  templateUrl: './notice-detail.component.html',
  styleUrl: './notice-detail.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class NoticeDetailComponent implements OnInit {
  private readonly noticeService = inject(NoticeBoardService);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly sanitizer = inject(DomSanitizer);
  private readonly toast = inject(NotificationService);

  readonly loading = signal<boolean>(true);
  readonly error = signal<string | null>(null);
  readonly notice = signal<EmployeeNoticeDetail | null>(null);
  readonly previewAttachment = signal<NoticeAttachmentDto | null>(null);

  readonly safeMessageHtml = computed<SafeHtml>(() => {
    const html = this.notice()?.message || '';
    return this.sanitizer.bypassSecurityTrustHtml(html);
  });

  ngOnInit(): void {
    this.route.paramMap.subscribe((params) => {
      const id = params.get('id');
      if (!id) {
        void this.router.navigate(['/notice-board/my']);
        return;
      }
      this.loadDetail(id);
    });
  }

  private loadDetail(id: string): void {
    this.loading.set(true);
    this.error.set(null);
    this.noticeService.getMyNoticeDetail(id).subscribe({
      next: (detail) => {
        this.notice.set(detail);
        this.loading.set(false);
      },
      error: (err) => {
        this.loading.set(false);
        this.error.set(err?.message || 'Notice not found or is no longer active.');
      },
    });
  }

  backToBoard(): void {
    void this.router.navigate(['/notice-board/my']);
  }

  formatSize(bytes: number): string {
    return formatAttachmentSize(bytes);
  }

  openPreview(att: NoticeAttachmentDto): void {
    this.previewAttachment.set(att);
  }

  download(att: NoticeAttachmentDto): void {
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
      error: (err) => {
        this.toast.error(err?.message || 'Unable to download attachment.');
      },
    });
  }
}
