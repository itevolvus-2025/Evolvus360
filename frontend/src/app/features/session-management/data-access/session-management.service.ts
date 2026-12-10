import { Injectable, OnDestroy, computed, inject, signal } from '@angular/core';
import { Observable, tap } from 'rxjs';
import { ApiService } from '../../../core/services/api.service';
import { ApiResponse } from '../../../core/models/api.models';
import { environment } from '../../../../environments/environment';

export type WorkLocationOption = 'Office' | 'Work from Home' | 'Client Site';
export type SessionStatus = 'Completed' | 'Auto-Closed' | 'Running';

export interface WorkSessionHistoryItem {
  id: string;
  date: string;
  workDate?: string;
  startTime: string;
  endTime: string;
  startedAtMs?: number;
  endedAtMs?: number | null;
  durationMinutes?: number;
  duration: string;
  location: WorkLocationOption;
  status: SessionStatus;
}

export interface WorkSessionStateResponse {
  is_running: boolean;
  active_session: WorkSessionHistoryItem | null;
  elapsed_seconds: number;
  auto_close_seconds?: number;
  history: WorkSessionHistoryItem[];
}

export interface PaginatedWorkSessionsResponse {
  items: WorkSessionHistoryItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface SendOtpResponse {
  mode: 'start' | 'stop';
  location: WorkLocationOption;
  expires_in_seconds: number;
  sent_to: string;
}

export interface VerifyOtpResponse extends WorkSessionStateResponse {
  mode: 'start' | 'stop';
  session: WorkSessionHistoryItem;
}

@Injectable({ providedIn: 'root' })
export class SessionManagementService implements OnDestroy {
  private readonly api = inject(ApiService);
  private readonly rootUrl = `${environment.apiUrl.replace(/\/$/, '')}/work-sessions`;

  readonly isRunning = signal(false);
  readonly activeLocation = signal<WorkLocationOption>('Office');
  readonly startedAtMs = signal<number | null>(null);
  readonly elapsedSeconds = signal(0);
  readonly autoCloseSeconds = signal(9 * 3600);
  readonly isLoading = signal(false);
  readonly loadError = signal('');

  private ticker: ReturnType<typeof setInterval> | null = null;
  private autoCloseRefreshTriggered = false;

  readonly timerDisplay = computed(() => {
    const total = this.elapsedSeconds();
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const seconds = total % 60;
    return [hours, minutes, seconds].map((v) => String(v).padStart(2, '0')).join(':');
  });

  readonly sessionHistory = signal<WorkSessionHistoryItem[]>([]);
  readonly historyTotal = signal(0);

  ngOnDestroy(): void {
    this.stopTicker();
  }

  loadState(): void {
    this.isLoading.set(true);
    this.loadError.set('');
    this.api.get<WorkSessionStateResponse>(`${this.rootUrl}/current`).subscribe({
      next: (res) => {
        this.applyState(res.data);
        this.isLoading.set(false);
      },
      error: (err) => {
        this.loadError.set(err.message || 'Could not load session state.');
        this.isLoading.set(false);
      },
    });
  }

  loadHistory(params?: { search?: string; page?: number; pageSize?: number }): void {
    const query: Record<string, string | number> = {
      page: params?.page ?? 1,
      page_size: params?.pageSize ?? 10,
    };
    if (params?.search?.trim()) query['search'] = params.search.trim();
    this.api.get<PaginatedWorkSessionsResponse>(`${this.rootUrl}/history`, query).subscribe({
      next: (res) => {
        const items = res.data?.items ?? [];
        this.sessionHistory.set(items);
        this.historyTotal.set(res.data?.total ?? items.length);
      },
      error: (err) => this.loadError.set(err.message || 'Could not load session history.'),
    });
  }

  sendOtp(
    mode: 'start' | 'stop',
    location?: WorkLocationOption
  ): Observable<ApiResponse<SendOtpResponse>> {
    return this.api.post<SendOtpResponse>(`${this.rootUrl}/otp/send`, {
      mode,
      location: mode === 'start' ? location : undefined,
    });
  }

  verifyOtp(
    mode: 'start' | 'stop',
    otp: string,
    location?: WorkLocationOption
  ): Observable<ApiResponse<VerifyOtpResponse>> {
    return this.api
      .post<VerifyOtpResponse>(`${this.rootUrl}/otp/verify`, {
        mode,
        otp,
        location: mode === 'start' ? location : undefined,
      })
      .pipe(tap((res) => this.applyState(res.data)));
  }

  resetState(): void {
    this.stopTicker();
    this.isRunning.set(false);
    this.startedAtMs.set(null);
    this.elapsedSeconds.set(0);
    this.sessionHistory.set([]);
    this.loadError.set('');
  }

  private applyState(data: WorkSessionStateResponse): void {
    this.sessionHistory.set(data.history ?? []);
    if (data.auto_close_seconds && data.auto_close_seconds > 0) {
      this.autoCloseSeconds.set(data.auto_close_seconds);
    }
    if (data.is_running && data.active_session) {
      this.activeLocation.set(data.active_session.location);
      const startMs =
        data.active_session.startedAtMs ??
        Date.now() - Math.max(0, data.elapsed_seconds) * 1000;
      this.startedAtMs.set(startMs);
      this.elapsedSeconds.set(Math.max(0, data.elapsed_seconds));
      this.autoCloseRefreshTriggered = false;
      this.isRunning.set(true);
      this.startTicker();
    } else {
      this.stopTicker();
      this.autoCloseRefreshTriggered = false;
      this.isRunning.set(false);
      this.startedAtMs.set(null);
      this.elapsedSeconds.set(0);
    }
  }

  private startTicker(): void {
    this.stopTicker();
    this.syncElapsed();
    this.ticker = setInterval(() => {
      this.syncElapsed();
    }, 1000);
  }

  private stopTicker(): void {
    if (this.ticker) {
      clearInterval(this.ticker);
      this.ticker = null;
    }
  }

  private syncElapsed(): void {
    const startMs = this.startedAtMs();
    if (!startMs) return;
    const elapsed = Math.max(0, Math.floor((Date.now() - startMs) / 1000));
    this.elapsedSeconds.set(elapsed);
    if (
      this.isRunning() &&
      !this.autoCloseRefreshTriggered &&
      elapsed >= this.autoCloseSeconds()
    ) {
      this.autoCloseRefreshTriggered = true;
      this.loadState();
      this.loadHistory();
    }
  }
}
