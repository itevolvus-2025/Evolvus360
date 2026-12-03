import { Injectable, OnDestroy, computed, signal } from '@angular/core';

export type WorkLocationOption = 'Office' | 'Work from Home' | 'Client Site';
export type SessionStatus = 'Completed' | 'Auto-Closed';

export interface WorkSessionHistoryItem {
  id: string;
  date: string;
  startTime: string;
  endTime: string;
  duration: string;
  location: WorkLocationOption;
  status: SessionStatus;
}

interface ActiveSessionStorage {
  startedAtMs: number;
  location: WorkLocationOption;
}

const ACTIVE_SESSION_STORAGE_KEY = 'evolvus_active_work_session';

@Injectable({ providedIn: 'root' })
export class SessionManagementService implements OnDestroy {
  readonly isRunning = signal(false);
  readonly activeLocation = signal<WorkLocationOption>('Office');
  readonly startedAtMs = signal<number | null>(null);
  readonly elapsedSeconds = signal(0);

  private ticker: ReturnType<typeof setInterval> | null = null;

  readonly timerDisplay = computed(() => {
    const total = this.elapsedSeconds();
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const seconds = total % 60;
    return [hours, minutes, seconds].map((v) => String(v).padStart(2, '0')).join(':');
  });

  readonly sessionHistory = signal<WorkSessionHistoryItem[]>([
    {
      id: 'sess-1',
      date: '28 Nov 2026',
      startTime: '09:04 AM',
      endTime: '05:42 PM',
      duration: '08h 38m',
      location: 'Office',
      status: 'Completed',
    },
    {
      id: 'sess-2',
      date: '27 Nov 2026',
      startTime: '09:15 AM',
      endTime: '06:10 PM',
      duration: '08h 55m',
      location: 'Work from Home',
      status: 'Completed',
    },
    {
      id: 'sess-3',
      date: '26 Nov 2026',
      startTime: '09:30 AM',
      endTime: '11:59 PM',
      duration: '14h 29m',
      location: 'Office',
      status: 'Auto-Closed',
    },
    {
      id: 'sess-4',
      date: '25 Nov 2026',
      startTime: '02:00 PM',
      endTime: '06:15 PM',
      duration: '04h 15m',
      location: 'Client Site',
      status: 'Completed',
    },
    {
      id: 'sess-5',
      date: '25 Nov 2026',
      startTime: '09:00 AM',
      endTime: '01:12 PM',
      duration: '04h 12m',
      location: 'Office',
      status: 'Completed',
    },
  ]);

  constructor() {
    this.restoreActiveSession();
  }

  ngOnDestroy(): void {
    this.stopTicker();
  }

  startSession(location: WorkLocationOption): void {
    const now = Date.now();
    this.activeLocation.set(location);
    this.startedAtMs.set(now);
    this.elapsedSeconds.set(0);
    this.isRunning.set(true);
    this.persistActiveSession({ startedAtMs: now, location });
    this.startTicker();
  }

  stopSession(): WorkSessionHistoryItem | null {
    if (!this.isRunning()) return null;

    const startMs = this.startedAtMs() ?? Date.now();
    const endMs = Date.now();
    const diffSeconds = Math.max(0, Math.floor((endMs - startMs) / 1000));
    const totalMinutes = Math.floor(diffSeconds / 60);
    const durHours = Math.floor(totalMinutes / 60);
    const durMins = totalMinutes % 60;

    const record: WorkSessionHistoryItem = {
      id: `sess-${endMs}`,
      date: this.formatDisplayDate(new Date(startMs)),
      startTime: this.formatDisplayTime(new Date(startMs)),
      endTime: this.formatDisplayTime(new Date(endMs)),
      duration: `${String(durHours).padStart(2, '0')}h ${String(durMins).padStart(2, '0')}m`,
      location: this.activeLocation(),
      status: 'Completed',
    };

    this.sessionHistory.update((items) => [record, ...items]);
    this.stopTicker();
    this.isRunning.set(false);
    this.startedAtMs.set(null);
    this.elapsedSeconds.set(0);
    this.clearActiveSessionStorage();
    return record;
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
    this.elapsedSeconds.set(Math.max(0, Math.floor((Date.now() - startMs) / 1000)));
  }

  private restoreActiveSession(): void {
    try {
      const raw = localStorage.getItem(ACTIVE_SESSION_STORAGE_KEY);
      if (!raw) return;
      const parsed = JSON.parse(raw) as ActiveSessionStorage;
      if (parsed?.startedAtMs && parsed?.location) {
        this.activeLocation.set(parsed.location);
        this.startedAtMs.set(parsed.startedAtMs);
        this.isRunning.set(true);
        this.startTicker();
      }
    } catch {
      this.clearActiveSessionStorage();
    }
  }

  private persistActiveSession(payload: ActiveSessionStorage): void {
    try {
      localStorage.setItem(ACTIVE_SESSION_STORAGE_KEY, JSON.stringify(payload));
    } catch {
      // Ignore storage quota issues
    }
  }

  private clearActiveSessionStorage(): void {
    try {
      localStorage.removeItem(ACTIVE_SESSION_STORAGE_KEY);
    } catch {
      // Ignore storage errors
    }
  }

  private formatDisplayDate(date: Date): string {
    return date.toLocaleDateString('en-GB', {
      day: '2-digit',
      month: 'short',
      year: 'numeric',
    });
  }

  private formatDisplayTime(date: Date): string {
    return date.toLocaleTimeString('en-US', {
      hour: '2-digit',
      minute: '2-digit',
      hour12: true,
    });
  }
}
