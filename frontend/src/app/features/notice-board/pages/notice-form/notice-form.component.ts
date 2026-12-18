import { CommonModule } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  OnInit,
  computed,
  inject,
  signal,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router } from '@angular/router';
import { concatMap, from, lastValueFrom, toArray } from 'rxjs';
import { AuthService } from '../../../../core/services/auth.service';
import { NotificationService } from '../../../../core/services/notification.service';
import { ModalComponent } from '../../../../shared/ui/modal/modal.component';
import { RecipientSelectorComponent } from '../../components/recipient-selector/recipient-selector.component';
import { RichTextEditorComponent } from '../../components/rich-text-editor/rich-text-editor.component';
import {
  NOTICE_ALLOWED_EXTENSIONS,
  NOTICE_MAX_ATTACHMENTS,
  NOTICE_MAX_FILE_SIZE_BYTES,
  NOTICE_MAX_TITLE_LENGTH,
  NoticeAttachmentDto,
  RecipientSelection,
  formatAttachmentSize,
} from '../../data-access/notice-board.models';
import { NoticeBoardService } from '../../data-access/notice-board.service';

export interface NoticeDraftEntry {
  localId: string;
  title: string;
  message: string;
  sendEmail: boolean;
  recipients: RecipientSelection;
  recipientCount: number;
  existingAttachments: NoticeAttachmentDto[];
  queuedFiles: File[];
  isDragOver: boolean;
}

@Component({
  selector: 'app-notice-form',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    RichTextEditorComponent,
    RecipientSelectorComponent,
    ModalComponent,
  ],
  templateUrl: './notice-form.component.html',
  styleUrl: './notice-form.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class NoticeFormComponent implements OnInit {
  private readonly auth = inject(AuthService);
  private readonly noticeService = inject(NoticeBoardService);
  private readonly toast = inject(NotificationService);
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);

  readonly isGlobalManager = computed(() => this.auth.hasPermission('notices.manage'));

  readonly maxTitleLength = NOTICE_MAX_TITLE_LENGTH;
  readonly maxAttachments = NOTICE_MAX_ATTACHMENTS;
  readonly maxFileSizeBytes = NOTICE_MAX_FILE_SIZE_BYTES;
  readonly maxBatchNotices = 25;
  readonly acceptExtensions = NOTICE_ALLOWED_EXTENSIONS.join(',');

  readonly noticeId = signal<string | null>(null);
  readonly isEditMode = computed(() => this.noticeId() !== null);
  readonly loadingDraft = signal<boolean>(false);
  readonly saving = signal<boolean>(false);
  readonly showPublishConfirm = signal<boolean>(false);
  readonly submitted = signal<boolean>(false);

  private nextLocalCounter = 1;
  readonly entries = signal<NoticeDraftEntry[]>([this.createEmptyEntry()]);

  readonly isBatchMode = computed(() => !this.isEditMode() && this.entries().length > 1);

  ngOnInit(): void {
    const id = this.route.snapshot.paramMap.get('id');
    if (id) {
      this.noticeId.set(id);
      this.loadDraft(id);
    }
  }

  private createEmptyEntry(seedRecipients?: RecipientSelection, seedSendEmail = true): NoticeDraftEntry {
    const isGlobal = this.auth.hasPermission('notices.manage');
    const recipients: RecipientSelection = seedRecipients
      ? {
          all_active_users: isGlobal ? seedRecipients.all_active_users : false,
          user_ids: [...seedRecipients.user_ids],
          department_ids: [...seedRecipients.department_ids],
          user_type_ids: [...seedRecipients.user_type_ids],
          role_ids: [...seedRecipients.role_ids],
          project_ids: [...(seedRecipients.project_ids ?? [])],
        }
      : {
          all_active_users: isGlobal,
          user_ids: [],
          department_ids: [],
          user_type_ids: [],
          role_ids: [],
          project_ids: [],
        };

    return {
      localId: `notice-entry-${this.nextLocalCounter++}`,
      title: '',
      message: '',
      sendEmail: seedSendEmail,
      recipients,
      recipientCount: 0,
      existingAttachments: [],
      queuedFiles: [],
      isDragOver: false,
    };
  }

  private loadDraft(id: string): void {
    this.loadingDraft.set(true);
    this.noticeService.getNoticeAdminDetail(id, 1, 1).subscribe({
      next: (detail) => {
        if (detail.status !== 'DRAFT') {
          this.toast.error('Only draft notices can be edited.');
          void this.router.navigate(['/notice-board/manage', id]);
          return;
        }
        const entry: NoticeDraftEntry = {
          localId: `notice-entry-${this.nextLocalCounter++}`,
          title: detail.title,
          message: detail.message,
          sendEmail: detail.send_email,
          recipients: detail.recipient_filters
            ? {
                all_active_users: Boolean(detail.recipient_filters.all_active_users),
                user_ids: detail.recipient_filters.user_ids ?? [],
                department_ids: detail.recipient_filters.department_ids ?? [],
                user_type_ids: detail.recipient_filters.user_type_ids ?? [],
                role_ids: detail.recipient_filters.role_ids ?? [],
                project_ids: detail.recipient_filters.project_ids ?? [],
              }
            : {
                all_active_users: this.isGlobalManager(),
                user_ids: [],
                department_ids: [],
                user_type_ids: [],
                role_ids: [],
                project_ids: [],
              },
          recipientCount: 0,
          existingAttachments: detail.attachments ?? [],
          queuedFiles: [],
          isDragOver: false,
        };
        this.entries.set([entry]);
        this.loadingDraft.set(false);
      },
      error: (err) => {
        this.loadingDraft.set(false);
        this.toast.error(err?.message || 'Unable to load notice draft.');
        void this.router.navigate(['/notice-board']);
      },
    });
  }

  addNoticeEntry(): void {
    if (this.isEditMode()) return;
    if (this.entries().length >= this.maxBatchNotices) {
      this.toast.error(`You can add up to ${this.maxBatchNotices} notices at a time.`);
      return;
    }
    const first = this.entries()[0];
    this.entries.update((prev) => [
      ...prev,
      this.createEmptyEntry(first?.recipients, first?.sendEmail ?? true),
    ]);
  }

  duplicateNoticeEntry(localId: string): void {
    if (this.isEditMode()) return;
    if (this.entries().length >= this.maxBatchNotices) {
      this.toast.error(`You can add up to ${this.maxBatchNotices} notices at a time.`);
      return;
    }
    const source = this.entries().find((item) => item.localId === localId);
    if (!source) return;
    const copy = this.createEmptyEntry(source.recipients, source.sendEmail);
    copy.title = source.title ? `${source.title} (Copy)`.slice(0, this.maxTitleLength) : '';
    copy.message = source.message;
    copy.recipientCount = source.recipientCount;
    this.entries.update((prev) => [...prev, copy]);
  }

  removeNoticeEntry(localId: string): void {
    if (this.entries().length <= 1) return;
    this.entries.update((prev) => prev.filter((item) => item.localId !== localId));
  }

  applyFirstRecipientsToAll(): void {
    const list = this.entries();
    if (list.length <= 1) return;
    const first = list[0];
    this.entries.update((prev) =>
      prev.map((item, idx) =>
        idx === 0
          ? item
          : {
              ...item,
              sendEmail: first.sendEmail,
              recipients: {
                all_active_users: this.isGlobalManager() ? first.recipients.all_active_users : false,
                user_ids: [...first.recipients.user_ids],
                department_ids: [...first.recipients.department_ids],
                user_type_ids: [...first.recipients.user_type_ids],
                role_ids: [...first.recipients.role_ids],
                project_ids: [...(first.recipients.project_ids ?? [])],
              },
              recipientCount: first.recipientCount,
            }
      )
    );
    this.toast.success('Applied Notice #1 recipients and email setting to all notices.');
  }

  private patchEntry(localId: string, updater: (item: NoticeDraftEntry) => NoticeDraftEntry): void {
    this.entries.update((prev) =>
      prev.map((item) => (item.localId === localId ? updater(item) : item))
    );
  }

  updateTitle(localId: string, title: string): void {
    this.patchEntry(localId, (item) => ({ ...item, title }));
  }

  updateMessage(localId: string, message: string): void {
    this.patchEntry(localId, (item) => ({ ...item, message }));
  }

  updateRecipients(localId: string, recipients: RecipientSelection): void {
    this.patchEntry(localId, (item) => ({ ...item, recipients }));
  }

  updateRecipientCount(localId: string, recipientCount: number): void {
    this.patchEntry(localId, (item) => ({ ...item, recipientCount }));
  }

  updateSendEmail(localId: string, sendEmail: boolean): void {
    this.patchEntry(localId, (item) => ({ ...item, sendEmail }));
  }

  totalAttachmentsFor(entry: NoticeDraftEntry): number {
    return entry.existingAttachments.length + entry.queuedFiles.length;
  }

  onDragOver(localId: string, event: DragEvent): void {
    event.preventDefault();
    event.stopPropagation();
    this.patchEntry(localId, (item) => ({ ...item, isDragOver: true }));
  }

  onDragLeave(localId: string, event: DragEvent): void {
    event.preventDefault();
    event.stopPropagation();
    this.patchEntry(localId, (item) => ({ ...item, isDragOver: false }));
  }

  onDrop(localId: string, event: DragEvent): void {
    event.preventDefault();
    event.stopPropagation();
    this.patchEntry(localId, (item) => ({ ...item, isDragOver: false }));
    const files = event.dataTransfer?.files;
    if (files && files.length > 0) {
      this.addFiles(localId, Array.from(files));
    }
  }

  onFileInputChange(localId: string, event: Event): void {
    const input = event.target as HTMLInputElement;
    if (input.files && input.files.length > 0) {
      this.addFiles(localId, Array.from(input.files));
    }
    input.value = '';
  }

  private addFiles(localId: string, files: File[]): void {
    const entry = this.entries().find((item) => item.localId === localId);
    if (!entry) return;
    const currentTotal = this.totalAttachmentsFor(entry);
    const availableSlots = this.maxAttachments - currentTotal;
    if (availableSlots <= 0) {
      this.toast.error(`Maximum ${this.maxAttachments} attachments are allowed per notice.`);
      return;
    }

    const accepted: File[] = [];
    for (const file of files) {
      if (accepted.length >= availableSlots) {
        this.toast.error(`Only ${this.maxAttachments} attachments can be attached per notice.`);
        break;
      }
      const ext = this.getFileExtension(file.name);
      if (!NOTICE_ALLOWED_EXTENSIONS.includes(ext as (typeof NOTICE_ALLOWED_EXTENSIONS)[number])) {
        this.toast.error(`Unsupported file type "${file.name}".`);
        continue;
      }
      if (file.size === 0) {
        this.toast.error(`File "${file.name}" is empty.`);
        continue;
      }
      if (file.size > this.maxFileSizeBytes) {
        this.toast.error(`File "${file.name}" exceeds the 10 MB size limit.`);
        continue;
      }
      const duplicateQueued = entry.queuedFiles.some(
        (f) => f.name === file.name && f.size === file.size
      );
      if (!duplicateQueued) {
        accepted.push(file);
      }
    }

    if (accepted.length > 0) {
      this.patchEntry(localId, (item) => ({
        ...item,
        queuedFiles: [...item.queuedFiles, ...accepted],
      }));
    }
  }

  removeQueuedFile(localId: string, index: number): void {
    this.patchEntry(localId, (item) => ({
      ...item,
      queuedFiles: item.queuedFiles.filter((_, idx) => idx !== index),
    }));
  }

  removeExistingAttachment(localId: string, attachment: NoticeAttachmentDto): void {
    const id = this.noticeId();
    if (!id) return;
    this.noticeService.deleteAttachment(id, attachment.id).subscribe({
      next: () => {
        this.patchEntry(localId, (item) => ({
          ...item,
          existingAttachments: item.existingAttachments.filter(
            (att) => att.id !== attachment.id
          ),
        }));
        this.toast.success(`Removed "${attachment.original_file_name}".`);
      },
      error: (err) => {
        this.toast.error(err?.message || 'Unable to remove attachment.');
      },
    });
  }

  formatSize(bytes: number): string {
    return formatAttachmentSize(bytes);
  }

  getFileExtension(fileName: string): string {
    const dot = fileName.lastIndexOf('.');
    return dot >= 0 ? fileName.slice(dot).toLowerCase() : '';
  }

  getTitleError(entry: NoticeDraftEntry): string | null {
    const trimmed = entry.title.trim();
    if (!trimmed) return 'Notice title is required.';
    if (trimmed.length > this.maxTitleLength) {
      return `Notice title cannot exceed ${this.maxTitleLength} characters.`;
    }
    return null;
  }

  getMessageError(entry: NoticeDraftEntry): string | null {
    const plain = entry.message
      .replace(/<[^>]+>/g, ' ')
      .replace(/&nbsp;/g, ' ')
      .trim();
    if (!plain) return 'Notice message is required.';
    return null;
  }

  getRecipientError(entry: NoticeDraftEntry): string | null {
    const sel = entry.recipients;
    if (
      !sel.all_active_users &&
      sel.project_ids.length === 0 &&
      sel.user_ids.length === 0 &&
      sel.department_ids.length === 0 &&
      sel.user_type_ids.length === 0 &&
      sel.role_ids.length === 0
    ) {
      return this.isGlobalManager()
        ? 'Select All Active Users or at least one recipient criteria.'
        : 'Select at least one managed project or project member.';
    }
    if (entry.recipientCount === 0) {
      return 'No active recipients match your selection.';
    }
    return null;
  }

  validateAll(requireRecipientsCount = false): boolean {
    this.submitted.set(true);
    const list = this.entries();
    for (let i = 0; i < list.length; i++) {
      const entry = list[i];
      const prefix = list.length > 1 ? `Notice #${i + 1}: ` : '';
      const titleErr = this.getTitleError(entry);
      if (titleErr) {
        this.toast.error(`${prefix}${titleErr}`);
        return false;
      }
      const msgErr = this.getMessageError(entry);
      if (msgErr) {
        this.toast.error(`${prefix}${msgErr}`);
        return false;
      }
      const sel = entry.recipients;
      const hasAnyCriteria =
        sel.all_active_users ||
        sel.project_ids.length > 0 ||
        sel.user_ids.length > 0 ||
        sel.department_ids.length > 0 ||
        sel.user_type_ids.length > 0 ||
        sel.role_ids.length > 0;
      if (!hasAnyCriteria) {
        this.toast.error(`${prefix}Please select recipients.`);
        return false;
      }
      if (requireRecipientsCount && entry.recipientCount === 0) {
        this.toast.error(`${prefix}No active recipients matched the selected criteria.`);
        return false;
      }
    }
    return true;
  }

  cancel(): void {
    void this.router.navigate(['/notice-board']);
  }

  async saveAsDraft(): Promise<void> {
    if (this.saving() || !this.validateAll(false)) return;
    await this.persistNotices(false);
  }

  openPublishDialog(): void {
    if (this.saving() || !this.validateAll(true)) return;
    this.showPublishConfirm.set(true);
  }

  closePublishDialog(): void {
    if (this.saving()) return;
    this.showPublishConfirm.set(false);
  }

  async confirmPublish(): Promise<void> {
    if (this.saving()) return;
    await this.persistNotices(true);
  }

  private async persistNotices(publishAfterSave: boolean): Promise<void> {
    this.saving.set(true);
    const list = this.entries();
    try {
      if (list.length === 1) {
        const entry = list[0];
        const payload = {
          title: entry.title.trim(),
          message: entry.message,
          recipients: entry.recipients,
          send_email: entry.sendEmail,
        };
        const saved = this.noticeId()
          ? await lastValueFrom(this.noticeService.updateNotice(this.noticeId()!, payload))
          : await lastValueFrom(this.noticeService.createNotice(payload));

        this.noticeId.set(saved.id);
        await this.uploadPendingFiles(entry, saved.id);

        if (publishAfterSave) {
          const published = await lastValueFrom(this.noticeService.publishNotice(saved.id));
          this.showPublishConfirm.set(false);
          this.saving.set(false);
          this.toast.success(
            `Notice "${published.title}" published to ${published.metrics.total_recipients} recipient(s).`
          );
          void this.router.navigate(['/notice-board/manage', published.id]);
        } else {
          this.saving.set(false);
          this.toast.success(`Draft "${saved.title}" saved successfully.`);
          void this.router.navigate(['/notice-board']);
        }
        return;
      }

      // Multi-notice batch save or publish
      const payloads = list.map((entry) => ({
        title: entry.title.trim(),
        message: entry.message,
        recipients: entry.recipients,
        send_email: entry.sendEmail,
      }));
      const createdDrafts = await lastValueFrom(this.noticeService.createNoticesBulk(payloads));

      for (let i = 0; i < createdDrafts.length; i++) {
        await this.uploadPendingFiles(list[i], createdDrafts[i].id);
      }

      if (publishAfterSave) {
        const ids = createdDrafts.map((d) => d.id);
        await lastValueFrom(this.noticeService.publishNoticesBulk(ids));
        this.showPublishConfirm.set(false);
        this.saving.set(false);
        this.toast.success(`${createdDrafts.length} notices published successfully.`);
        void this.router.navigate(['/notice-board']);
      } else {
        this.saving.set(false);
        this.toast.success(`${createdDrafts.length} notice drafts saved successfully.`);
        void this.router.navigate(['/notice-board']);
      }
    } catch (err: unknown) {
      this.saving.set(false);
      this.showPublishConfirm.set(false);
      const message =
        err && typeof err === 'object' && 'message' in err
          ? String((err as { message: unknown }).message)
          : 'Unable to save notice.';
      this.toast.error(message);
    }
  }

  private async uploadPendingFiles(entry: NoticeDraftEntry, noticeId: string): Promise<void> {
    if (!entry.queuedFiles.length) return;
    const uploaded = await lastValueFrom(
      from(entry.queuedFiles).pipe(
        concatMap((file) => this.noticeService.uploadAttachment(noticeId, file)),
        toArray()
      )
    );
    this.patchEntry(entry.localId, (item) => ({
      ...item,
      existingAttachments: [...item.existingAttachments, ...uploaded],
      queuedFiles: [],
    }));
  }
}
