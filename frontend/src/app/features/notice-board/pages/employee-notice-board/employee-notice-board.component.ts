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
import { Subject, debounceTime } from 'rxjs';
import { AuthService } from '../../../../core/services/auth.service';
import { NotificationService } from '../../../../core/services/notification.service';
import { EmptyStateComponent } from '../../../../shared/components/empty-state/empty-state.component';
import { PaginationComponent } from '../../../../shared/components/pagination/pagination.component';
import { EmployeeNoticeListItem } from '../../data-access/notice-board.models';
import { NoticeBoardService } from '../../data-access/notice-board.service';

@Component({
  selector: 'app-employee-notice-board',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    DatePipe,
    EmptyStateComponent,
    PaginationComponent,
  ],
  templateUrl: './employee-notice-board.component.html',
  styleUrl: './employee-notice-board.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class EmployeeNoticeBoardComponent implements OnInit {
  private readonly noticeService = inject(NoticeBoardService);
  private readonly toast = inject(NotificationService);
  private readonly router = inject(Router);
  readonly auth = inject(AuthService);

  readonly loading = signal<boolean>(false);
  readonly items = signal<EmployeeNoticeListItem[]>([]);
  readonly filter = signal<'all' | 'unread' | 'read'>('all');
  readonly unreadCount = signal<number>(0);
  readonly page = signal<number>(1);
  readonly pageSize = signal<number>(25);
  readonly total = signal<number>(0);
  readonly totalPages = signal<number>(1);

  search = '';
  private readonly search$ = new Subject<string>();

  constructor() {
    this.search$.pipe(debounceTime(300)).subscribe(() => {
      this.page.set(1);
      this.loadNotices();
    });
  }

  ngOnInit(): void {
    this.loadNotices();
  }

  setFilter(next: 'all' | 'unread' | 'read'): void {
    if (this.filter() === next) return;
    this.filter.set(next);
    this.page.set(1);
    this.loadNotices();
  }

  onSearchChange(value: string): void {
    this.search = value;
    this.search$.next(value);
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
      .listMyNotices({
        filter: this.filter(),
        search: this.search,
        page: this.page(),
        page_size: this.pageSize(),
      })
      .subscribe({
        next: (res) => {
          this.items.set(res.items ?? []);
          this.unreadCount.set(res.unread_count ?? 0);
          this.total.set(res.pagination?.total ?? 0);
          this.totalPages.set(res.pagination?.total_pages ?? 1);
          this.loading.set(false);
        },
        error: (err) => {
          this.loading.set(false);
          this.toast.error(err?.message || 'Failed to load notices.');
        },
      });
  }

  openNotice(item: EmployeeNoticeListItem): void {
    void this.router.navigate(['/notice-board/view', item.id]);
  }

  markAllRead(): void {
    this.noticeService.markAllNotificationsRead().subscribe({
      next: () => {
        this.toast.success('All notices marked as read.');
        this.loadNotices();
      },
      error: (err) => {
        this.toast.error(err?.message || 'Unable to mark notices as read.');
      },
    });
  }
}
