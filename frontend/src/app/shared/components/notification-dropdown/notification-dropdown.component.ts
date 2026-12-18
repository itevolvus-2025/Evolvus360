import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  HostListener,
  inject,
  signal,
} from '@angular/core';
import { Router } from '@angular/router';
import { NotificationService } from '../../../core/services/notification.service';
import { NoticeNotificationItem } from '../../../features/notice-board/data-access/notice-board.models';
import { NoticeBoardService } from '../../../features/notice-board/data-access/notice-board.service';

@Component({
  selector: 'app-notification-dropdown',
  standalone: true,
  imports: [DatePipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: [
    `
      :host {
        display: inline-flex;
        font-family: var(--font-family-sans);
      }

      :host button {
        font-family: inherit;
      }

      .notif-wrap {
        position: relative;
        display: inline-flex;
        align-items: center;
      }

      .bell-btn {
        position: relative;
        width: 38px;
        height: 38px;
        border-radius: 10px;
        border: 1px solid var(--border);
        background: var(--surface);
        color: var(--text);
        display: inline-flex;
        align-items: center;
        justify-content: center;
        cursor: pointer;
        transition: background 0.15s ease, border-color 0.15s ease;
      }

      .bell-btn:hover {
        background: var(--surface-2);
        border-color: rgba(37, 99, 235, 0.35);
      }

      .bell-badge {
        position: absolute;
        top: -5px;
        right: -5px;
        min-width: 18px;
        height: 18px;
        padding: 0 5px;
        border-radius: 999px;
        background: #dc2626;
        color: #ffffff;
        font-size: 0.65rem;
        font-weight: 700;
        line-height: 18px;
        text-align: center;
        border: 2px solid var(--surface);
      }

      .notif-panel {
        position: absolute;
        top: calc(100% + 8px);
        right: 0;
        width: min(390px, 92vw);
        background: var(--surface);
        border: 1px solid var(--border);
        border-radius: 14px;
        box-shadow: 0 18px 42px rgba(15, 23, 42, 0.16);
        z-index: 1200;
        overflow: hidden;
      }

      .notif-head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
        padding: 12px 16px;
        border-bottom: 1px solid var(--border);
        background: var(--surface-2);
      }

      .notif-title-group {
        display: flex;
        align-items: center;
        gap: 8px;
      }

      .notif-title {
        font-weight: 600;
        font-size: 0.925rem;
        color: var(--text);
      }

      .notif-unread-pill {
        padding: 2px 8px;
        border-radius: 999px;
        background: #fef2f2;
        color: #dc2626;
        font-size: 0.72rem;
        font-weight: 700;
      }

      .mark-all-btn {
        background: none;
        border: none;
        padding: 0;
        color: var(--primary);
        font-size: 0.78rem;
        font-weight: 600;
        cursor: pointer;
      }

      .mark-all-btn:hover:not(:disabled) {
        text-decoration: underline;
      }

      .mark-all-btn:disabled {
        opacity: 0.5;
        cursor: not-allowed;
      }

      .notif-list {
        max-height: 360px;
        overflow-y: auto;
        display: grid;
      }

      .notif-item {
        width: 100%;
        text-align: left;
        background: var(--surface);
        border: none;
        border-bottom: 1px solid var(--border);
        padding: 12px 16px;
        display: flex;
        align-items: flex-start;
        gap: 10px;
        cursor: pointer;
        transition: background 0.12s ease;
      }

      .notif-item:last-child {
        border-bottom: none;
      }

      .notif-item:hover {
        background: var(--surface-2);
      }

      .notif-item--unread {
        background: rgba(37, 99, 235, 0.05);
      }

      .status-dot {
        width: 8px;
        height: 8px;
        border-radius: 999px;
        margin-top: 6px;
        flex-shrink: 0;
        background: var(--border);
      }

      .status-dot--unread {
        background: #dc2626;
      }

      .item-content {
        min-width: 0;
        flex: 1;
        display: grid;
        gap: 3px;
      }

      .item-title {
        font-size: 0.85rem;
        font-weight: 600;
        color: var(--text);
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }

      .item-preview {
        font-size: 0.78rem;
        color: var(--muted);
        display: -webkit-box;
        -webkit-line-clamp: 2;
        -webkit-box-orient: vertical;
        overflow: hidden;
      }

      .item-time {
        font-size: 0.72rem;
        color: var(--muted);
      }

      .notif-empty {
        padding: 28px 16px;
        text-align: center;
        color: var(--muted);
        font-size: 0.84rem;
      }

      .notif-foot {
        padding: 10px 16px;
        border-top: 1px solid var(--border);
        background: var(--surface-2);
        text-align: center;
      }

      .view-all-btn {
        background: none;
        border: none;
        padding: 0;
        color: var(--primary);
        font-size: 0.82rem;
        font-weight: 600;
        cursor: pointer;
      }

      .view-all-btn:hover {
        text-decoration: underline;
      }
    `,
  ],
  template: `
    <div class="notif-wrap">
      <button
        type="button"
        class="bell-btn"
        aria-label="Notifications"
        [attr.aria-expanded]="open()"
        (click)="toggleDropdown()"
      >
        <i class="fa-regular fa-bell"></i>
        @if (noticeService.unreadCount() > 0) {
          <span class="bell-badge">{{ noticeService.badgeLabel() }}</span>
        }
      </button>

      @if (open()) {
        <section class="notif-panel" role="dialog" aria-label="Notifications">
          <header class="notif-head">
            <div class="notif-title-group">
              <span class="notif-title">Notifications</span>
              @if (noticeService.unreadCount() > 0) {
                <span class="notif-unread-pill">
                  {{ noticeService.badgeLabel() }} unread
                </span>
              }
            </div>

            @if (noticeService.unreadCount() > 0) {
              <button
                type="button"
                class="mark-all-btn"
                [disabled]="markingAll()"
                (click)="markAllRead()"
              >
                {{ markingAll() ? 'Marking...' : 'Mark All as Read' }}
              </button>
            }
          </header>

          <div class="notif-list">
            @if (noticeService.notifications().length === 0) {
              <div class="notif-empty">
                No active notice notifications right now.
              </div>
            } @else {
              @for (item of noticeService.notifications(); track item.notice_id) {
                <button
                  type="button"
                  class="notif-item"
                  [class.notif-item--unread]="!item.is_read"
                  (click)="openNotification(item)"
                >
                  <span
                    class="status-dot"
                    [class.status-dot--unread]="!item.is_read"
                    [title]="item.is_read ? 'Read' : 'Unread'"
                  ></span>
                  <div class="item-content">
                    <div class="item-title">{{ item.title }}</div>
                    <div class="item-preview">{{ item.message_preview }}</div>
                    @if (item.published_at) {
                      <div class="item-time">
                        {{ item.published_at | date: 'dd MMM yyyy, hh:mm a' }}
                      </div>
                    }
                  </div>
                </button>
              }
            }
          </div>

          <footer class="notif-foot">
            <button type="button" class="view-all-btn" (click)="viewAllNotifications()">
              View All Notifications
            </button>
          </footer>
        </section>
      }
    </div>
  `,
})
export class NotificationDropdownComponent {
  readonly noticeService = inject(NoticeBoardService);
  private readonly router = inject(Router);
  private readonly toast = inject(NotificationService);
  private readonly elementRef = inject(ElementRef<HTMLElement>);

  readonly open = signal<boolean>(false);
  readonly markingAll = signal<boolean>(false);

  toggleDropdown(): void {
    const next = !this.open();
    this.open.set(next);
    if (next) {
      this.noticeService.refreshNotifications();
    }
  }

  openNotification(item: NoticeNotificationItem): void {
    this.open.set(false);
    void this.router.navigate(['/notice-board/view', item.notice_id]);
  }

  markAllRead(): void {
    if (this.markingAll()) return;
    this.markingAll.set(true);
    this.noticeService.markAllNotificationsRead().subscribe({
      next: () => {
        this.markingAll.set(false);
        this.noticeService.refreshNotifications();
      },
      error: (err) => {
        this.markingAll.set(false);
        this.toast.error(err?.message || 'Unable to mark notifications as read.');
      },
    });
  }

  viewAllNotifications(): void {
    this.open.set(false);
    void this.router.navigate(['/notice-board/my']);
  }

  @HostListener('document:click', ['$event'])
  onDocumentClick(event: MouseEvent): void {
    if (!this.open()) return;
    const target = event.target as Node | null;
    if (target && !this.elementRef.nativeElement.contains(target)) {
      this.open.set(false);
    }
  }

  @HostListener('document:keydown.escape')
  onEscape(): void {
    if (this.open()) {
      this.open.set(false);
    }
  }
}
