import { HttpClient, HttpHeaders, HttpParams } from '@angular/common/http';
import { Injectable, OnDestroy, computed, inject, signal } from '@angular/core';
import { Observable, catchError, map, of, tap } from 'rxjs';
import { API_ENDPOINTS } from '../../../core/constants/api-endpoints';
import { ApiResponse } from '../../../core/models/api.models';
import { ApiService } from '../../../core/services/api.service';
import { AuthService } from '../../../core/services/auth.service';
import {
  EmployeeNoticeDetail,
  EmployeeNoticeListResponse,
  NoticeAccessSummary,
  NoticeAdminDetail,
  NoticeAdminListResponse,
  NoticeAttachmentDto,
  NoticeNotificationItem,
  NoticeNotificationsResponse,
  NoticeStatus,
  RecipientGroupOption,
  RecipientPreviewResponse,
  RecipientSelection,
  RecipientUserOption,
} from './notice-board.models';

@Injectable({ providedIn: 'root' })
export class NoticeBoardService implements OnDestroy {
  private readonly api = inject(ApiService);
  private readonly http = inject(HttpClient);
  private readonly auth = inject(AuthService);

  private pollTimer: ReturnType<typeof setInterval> | null = null;
  private isDestroyed = false;

  readonly unreadCount = signal<number>(0);
  readonly notifications = signal<NoticeNotificationItem[]>([]);
  readonly notificationsLoading = signal<boolean>(false);
  readonly accessSummary = signal<NoticeAccessSummary | null>(null);
  readonly badgeLabel = computed(() => {
    const count = this.unreadCount();
    return count > 99 ? '99+' : String(count);
  });
  readonly isGlobalNoticeManager = computed(() => {
    if (!this.auth.isAuthenticated()) return false;
    return (
      this.accessSummary()?.can_manage_global ?? this.auth.hasPermission('notices.manage')
    );
  });
  readonly canManageNotices = computed(() => {
    if (!this.auth.isAuthenticated()) return false;
    if (this.auth.hasPermission('notices.manage')) return true;
    const summary = this.accessSummary();
    if (summary) return summary.can_manage;
    return false;
  });

  ngOnDestroy(): void {
    this.isDestroyed = true;
    this.stopNotificationPolling();
  }

  /** Start background notification polling (45s default) for authenticated users. */
  startNotificationPolling(intervalMs = 45000): void {
    this.stopNotificationPolling();
    if (!this.canViewNotifications()) {
      return;
    }

    this.refreshAccessSummary();
    this.refreshNotifications();
    this.pollTimer = setInterval(() => {
      if (this.isDestroyed) return;
      if (!this.canViewNotifications()) {
        this.stopNotificationPolling();
        return;
      }
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') {
        return;
      }
      this.refreshAccessSummary();
    this.refreshNotifications();
    }, intervalMs);
  }

  stopNotificationPolling(): void {
    if (this.pollTimer !== null) {
      clearInterval(this.pollTimer);
      this.pollTimer = null;
    }
  }

  resetNotifications(): void {
    this.stopNotificationPolling();
    this.unreadCount.set(0);
    this.notifications.set([]);
    this.accessSummary.set(null);
  }

  refreshAccessSummary(): void {
    if (!this.canViewNotifications()) return;
    const headers = new HttpHeaders({ 'X-Skip-Loading': 'true' });
    this.http
      .get<ApiResponse<NoticeAccessSummary>>(API_ENDPOINTS.notices.access, { headers })
      .pipe(catchError(() => of(null)))
      .subscribe((res) => {
        if (res?.data) {
          this.accessSummary.set(res.data);
        }
      });
  }

  private canViewNotifications(): boolean {
    return (
      this.auth.isAuthenticated() &&
      this.auth.hasAnyPermission(['notices.view', 'notices.manage', 'notices.project.manage'])
    );
  }

  refreshNotifications(limit = 10): void {
    if (!this.canViewNotifications()) return;

    this.notificationsLoading.set(true);
    const headers = new HttpHeaders({ 'X-Skip-Loading': 'true' });
    const params = new HttpParams().set('limit', String(limit));
    this.http
      .get<ApiResponse<NoticeNotificationsResponse>>(API_ENDPOINTS.notices.notifications, {
        headers,
        params,
      })
      .pipe(
        catchError(() => of(null))
      )
      .subscribe((res) => {
        this.notificationsLoading.set(false);
        if (!res?.data) return;
        this.unreadCount.set(res.data.unread_count ?? 0);
        this.notifications.set(res.data.items ?? []);
      });
  }

  markAllNotificationsRead(): Observable<{ marked_read: number; unread_count: number }> {
    return this.api
      .post<{ marked_read: number; unread_count: number }>(
        API_ENDPOINTS.notices.markAllNotificationsRead,
        {}
      )
      .pipe(
        map((res) => res.data),
        tap(() => {
          this.unreadCount.set(0);
          this.notifications.update((items) =>
            items.map((item) => ({
              ...item,
              is_read: true,
              read_at: item.read_at ?? new Date().toISOString(),
            }))
          );
        })
      );
  }

  // ==================== HR / Admin Management ====================

  listNotices(params: {
    search?: string;
    status?: NoticeStatus | '';
    published_from?: string;
    published_to?: string;
    page?: number;
    page_size?: number;
  }): Observable<NoticeAdminListResponse> {
    const query: Record<string, string | number> = {
      page: params.page ?? 1,
      page_size: params.page_size ?? 10,
    };
    if (params.search?.trim()) query['search'] = params.search.trim();
    if (params.status) query['status'] = params.status;
    if (params.published_from) query['published_from'] = params.published_from;
    if (params.published_to) query['published_to'] = params.published_to;

    return this.api
      .get<NoticeAdminListResponse>(API_ENDPOINTS.notices.list, query)
      .pipe(map((res) => res.data));
  }

  getNoticeAdminDetail(
    id: string,
    recipientPage = 1,
    recipientPageSize = 20,
    recipientSearch = '',
    silent = false
  ): Observable<NoticeAdminDetail> {
    if (silent) {
      let params = new HttpParams()
        .set('recipient_page', String(recipientPage))
        .set('recipient_page_size', String(recipientPageSize));
      if (recipientSearch.trim()) {
        params = params.set('recipient_search', recipientSearch.trim());
      }
      return this.http
        .get<ApiResponse<NoticeAdminDetail>>(API_ENDPOINTS.notices.detail(id), {
          headers: new HttpHeaders({ 'X-Skip-Loading': 'true' }),
          params,
        })
        .pipe(map((res) => res.data));
    }

    const query: Record<string, string | number> = {
      recipient_page: recipientPage,
      recipient_page_size: recipientPageSize,
    };
    if (recipientSearch.trim()) query['recipient_search'] = recipientSearch.trim();
    return this.api
      .get<NoticeAdminDetail>(API_ENDPOINTS.notices.detail(id), query)
      .pipe(map((res) => res.data));
  }

  createNotice(payload: {
    title: string;
    message: string;
    recipients: RecipientSelection;
    send_email: boolean;
  }): Observable<NoticeAdminDetail> {
    return this.api
      .post<NoticeAdminDetail>(API_ENDPOINTS.notices.create, payload)
      .pipe(map((res) => res.data));
  }

  createNoticesBulk(
    notices: Array<{
      title: string;
      message: string;
      recipients: RecipientSelection;
      send_email: boolean;
    }>
  ): Observable<NoticeAdminDetail[]> {
    return this.api
      .post<NoticeAdminDetail[]>(API_ENDPOINTS.notices.bulkCreate, { notices })
      .pipe(map((res) => res.data ?? []));
  }

  publishNoticesBulk(noticeIds: string[]): Observable<NoticeAdminDetail[]> {
    return this.api
      .post<NoticeAdminDetail[]>(API_ENDPOINTS.notices.bulkPublish, {
        notice_ids: noticeIds,
      })
      .pipe(
        map((res) => res.data ?? []),
        tap(() => this.refreshNotifications())
      );
  }

  updateNotice(
    id: string,
    payload: {
      title?: string;
      message?: string;
      recipients?: RecipientSelection;
      send_email?: boolean;
    }
  ): Observable<NoticeAdminDetail> {
    return this.api
      .put<NoticeAdminDetail>(API_ENDPOINTS.notices.update(id), payload)
      .pipe(map((res) => res.data));
  }

  uploadAttachment(noticeId: string, file: File): Observable<NoticeAttachmentDto> {
    const formData = new FormData();
    formData.append('file', file, file.name);
    return this.api
      .postForm<NoticeAttachmentDto>(API_ENDPOINTS.notices.uploadAttachment(noticeId), formData)
      .pipe(map((res) => res.data));
  }

  deleteAttachment(noticeId: string, attachmentId: string): Observable<unknown> {
    return this.api.delete(API_ENDPOINTS.notices.deleteAttachment(noticeId, attachmentId));
  }

  publishNotice(id: string): Observable<NoticeAdminDetail> {
    return this.api
      .post<NoticeAdminDetail>(API_ENDPOINTS.notices.publish(id), {})
      .pipe(
        map((res) => res.data),
        tap(() => this.refreshNotifications())
      );
  }

  deactivateNotice(id: string, reason: string): Observable<NoticeAdminDetail> {
    return this.api
      .post<NoticeAdminDetail>(API_ENDPOINTS.notices.deactivate(id), { reason })
      .pipe(
        map((res) => res.data),
        tap(() => this.refreshNotifications())
      );
  }

  retryEmail(noticeId: string, emailLogId: string): Observable<Record<string, unknown>> {
    return this.api
      .post<Record<string, unknown>>(API_ENDPOINTS.notices.retryEmail(noticeId, emailLogId), {})
      .pipe(map((res) => res.data));
  }

  retryFailedEmails(
    noticeId: string
  ): Observable<{ retried: number; sent: number; failed: number }> {
    return this.api
      .post<{ retried: number; sent: number; failed: number }>(
        API_ENDPOINTS.notices.retryFailedEmails(noticeId),
        {}
      )
      .pipe(map((res) => res.data));
  }

  previewRecipients(recipients: RecipientSelection): Observable<RecipientPreviewResponse> {
    return this.http
      .post<ApiResponse<RecipientPreviewResponse>>(
        API_ENDPOINTS.notices.previewRecipients,
        { recipients },
        { headers: new HttpHeaders({ 'X-Skip-Loading': 'true' }) }
      )
      .pipe(map((res) => res.data));
  }

  getRecipientProjectOptions(): Observable<RecipientGroupOption[]> {
    return this.api
      .get<Array<{ id: string; name: string; member_count?: number }>>(
        API_ENDPOINTS.notices.recipientOptionsProjects
      )
      .pipe(
        map((res) =>
          (res.data ?? []).map((item) => ({
            id: String(item.id),
            name: item.name,
            member_count: item.member_count ?? 0,
          }))
        ),
        catchError(() => of([]))
      );
  }

  getRecipientUserOptions(search = ''): Observable<RecipientUserOption[]> {
    const query: Record<string, string> = {};
    if (search.trim()) query['search'] = search.trim();
    return this.api
      .get<RecipientUserOption[]>(API_ENDPOINTS.notices.recipientOptionsUsers, query)
      .pipe(
        map((res) => res.data ?? []),
        catchError(() => of([]))
      );
  }

  getDepartmentOptions(): Observable<RecipientGroupOption[]> {
    return this.api
      .get<Array<{ id: string | number; name: string; code?: string }>>(
        API_ENDPOINTS.masterData.departments
      )
      .pipe(
        map((res) =>
          (res.data ?? []).map((item) => ({
            id: String(item.id),
            name: item.name,
            code: item.code,
          }))
        ),
        catchError(() => of([]))
      );
  }

  getUserTypeOptions(): Observable<RecipientGroupOption[]> {
    return this.api
      .get<Array<{ id: string | number; name?: string; type_name?: string; is_active?: boolean }>>(
        API_ENDPOINTS.masterData.userTypes
      )
      .pipe(
        map((res) =>
          (res.data ?? [])
            .filter((item) => item.is_active !== false)
            .map((item) => ({
              id: String(item.id),
              name: item.type_name ?? item.name ?? 'User Type',
            }))
        ),
        catchError(() => of([]))
      );
  }

  getRoleOptions(): Observable<RecipientGroupOption[]> {
    return this.api
      .get<Array<{ id: string | number; name?: string; role_name?: string; code?: string }>>(
        API_ENDPOINTS.masterData.roles
      )
      .pipe(
        map((res) =>
          (res.data ?? []).map((item) => ({
            id: String(item.id),
            name: item.name ?? item.role_name ?? 'Role',
            code: item.code,
          }))
        ),
        catchError(() => of([]))
      );
  }

  // ==================== Employee Notice Board ====================

  listMyNotices(params: {
    filter?: 'all' | 'unread' | 'read';
    search?: string;
    page?: number;
    page_size?: number;
  }): Observable<EmployeeNoticeListResponse> {
    const query: Record<string, string | number> = {
      filter: params.filter ?? 'all',
      page: params.page ?? 1,
      page_size: params.page_size ?? 10,
    };
    if (params.search?.trim()) query['search'] = params.search.trim();

    return this.api
      .get<EmployeeNoticeListResponse>(API_ENDPOINTS.notices.my, query)
      .pipe(
        map((res) => res.data),
        tap((data) => {
          if (typeof data?.unread_count === 'number') {
            this.unreadCount.set(data.unread_count);
          }
        })
      );
  }

  getMyNoticeDetail(id: string): Observable<EmployeeNoticeDetail> {
    return this.api
      .get<EmployeeNoticeDetail>(API_ENDPOINTS.notices.myDetail(id))
      .pipe(
        map((res) => res.data),
        tap(() => this.refreshNotifications())
      );
  }

  fetchAttachmentBlob(noticeId: string, attachmentId: string, preview = false): Observable<Blob> {
    return this.api.getBlob(
      API_ENDPOINTS.notices.downloadAttachment(noticeId, attachmentId, preview)
    );
  }
}
