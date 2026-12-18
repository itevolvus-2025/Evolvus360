import {
  ChangeDetectionStrategy,
  Component,
  OnDestroy,
  effect,
  inject,
  input,
  output,
  signal,
} from '@angular/core';
import { DomSanitizer, SafeResourceUrl } from '@angular/platform-browser';
import { NotificationService } from '../../../../core/services/notification.service';
import { ModalComponent } from '../../../../shared/ui/modal/modal.component';
import { NoticeAttachmentDto, formatAttachmentSize } from '../../data-access/notice-board.models';
import { NoticeBoardService } from '../../data-access/notice-board.service';

@Component({
  selector: 'app-attachment-preview-modal',
  standalone: true,
  imports: [ModalComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: [
    `
      .preview-body {
        display: grid;
        gap: 12px;
        margin-top: 10px;
        min-width: min(760px, 85vw);
      }

      .preview-stage {
        border: 1px solid var(--border);
        border-radius: 10px;
        background: var(--surface-2);
        min-height: 360px;
        max-height: 70vh;
        display: grid;
        place-items: center;
        overflow: auto;
        padding: 12px;
      }

      .preview-img {
        max-width: 100%;
        max-height: 64vh;
        object-fit: contain;
        border-radius: 8px;
      }

      .preview-pdf {
        width: 100%;
        height: 64vh;
        border: none;
        border-radius: 8px;
      }
    `,
  ],
  template: `
    <app-modal
      [open]="attachment() !== null"
      [title]="attachment()?.original_file_name || 'Attachment Preview'"
      (closed)="close()"
    >
      @if (attachment(); as att) {
        <div class="preview-body">
          <div class="d-flex justify-content-between align-items-center flex-wrap gap-2 small text-muted">
            <span>{{ att.file_extension.toUpperCase() }} • {{ formatSize(att.file_size) }}</span>
            <button type="button" class="btn btn-sm btn-primary" (click)="download(att)">
              <i class="fa-solid fa-download me-1"></i>Download File
            </button>
          </div>

          <div class="preview-stage">
            @if (loading()) {
              <div class="text-muted">
                <div class="spinner-border text-primary spinner-border-sm me-2"></div>
                Loading attachment preview...
              </div>
            } @else if (error()) {
              <div class="text-danger">{{ error() }}</div>
            } @else if (isImage(att) && previewUrl()) {
              <img [src]="previewUrl()!" [alt]="att.original_file_name" class="preview-img" />
            } @else if (isPdf(att) && previewUrl()) {
              <iframe [src]="previewUrl()!" title="PDF preview" class="preview-pdf"></iframe>
            } @else {
              <div class="text-muted text-center p-4">
                Inline preview is supported for PNG, JPG, JPEG, and PDF files. Use Download to open this file.
              </div>
            }
          </div>
        </div>
      }
    </app-modal>
  `,
})
export class AttachmentPreviewModalComponent implements OnDestroy {
  private readonly noticeService = inject(NoticeBoardService);
  private readonly sanitizer = inject(DomSanitizer);
  private readonly toast = inject(NotificationService);

  readonly noticeId = input.required<string>();
  readonly attachment = input<NoticeAttachmentDto | null>(null);
  readonly closed = output<void>();

  readonly loading = signal<boolean>(false);
  readonly error = signal<string | null>(null);
  readonly previewUrl = signal<SafeResourceUrl | null>(null);

  private rawObjectUrl: string | null = null;

  constructor() {
    effect(() => {
      const att = this.attachment();
      const nid = this.noticeId();
      this.revokeObjectUrl();
      this.error.set(null);

      if (!att || !nid) return;
      if (!att.is_previewable) return;

      this.loading.set(true);
      this.noticeService.fetchAttachmentBlob(nid, att.id, true).subscribe({
        next: (blob) => {
          this.loading.set(false);
          const url = URL.createObjectURL(blob);
          this.rawObjectUrl = url;
          this.previewUrl.set(this.sanitizer.bypassSecurityTrustResourceUrl(url));
        },
        error: () => {
          this.loading.set(false);
          this.error.set('Unable to load attachment preview.');
        },
      });
    });
  }

  ngOnDestroy(): void {
    this.revokeObjectUrl();
  }

  close(): void {
    this.revokeObjectUrl();
    this.closed.emit();
  }

  isImage(att: NoticeAttachmentDto): boolean {
    return ['.png', '.jpg', '.jpeg'].includes(att.file_extension.toLowerCase());
  }

  isPdf(att: NoticeAttachmentDto): boolean {
    return att.file_extension.toLowerCase() === '.pdf';
  }

  formatSize(bytes: number): string {
    return formatAttachmentSize(bytes);
  }

  download(att: NoticeAttachmentDto): void {
    this.noticeService.fetchAttachmentBlob(this.noticeId(), att.id, false).subscribe({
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

  private revokeObjectUrl(): void {
    if (this.rawObjectUrl) {
      URL.revokeObjectURL(this.rawObjectUrl);
      this.rawObjectUrl = null;
    }
    this.previewUrl.set(null);
  }
}
