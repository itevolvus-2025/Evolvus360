import { Injectable, OnDestroy, computed, inject, signal } from '@angular/core';
import { NavigationEnd, Router } from '@angular/router';
import { Subscription, filter } from 'rxjs';

@Injectable({
  providedIn: 'root',
})
export class LoadingService implements OnDestroy {
  private readonly router = inject(Router);

  /** Count of active in-flight HTTP requests or manual loading tasks */
  private readonly activeRequests = signal<number>(0);

  /** Dynamic message to display in the loader */
  private readonly currentMessage = signal<string>('Loading, please wait...');

  /** Failsafe timer so stalled or aborted requests never trap the UI */
  private watchdogTimer: ReturnType<typeof setTimeout> | null = null;
  private readonly navSub: Subscription;

  /** Readonly signal indicating if any loading operation is currently ongoing */
  readonly isLoading = computed(() => this.activeRequests() > 0);

  /** Readonly signal for the current loading message */
  readonly message = computed(() => this.currentMessage());

  constructor() {
    this.navSub = this.router.events
      .pipe(filter((event) => event instanceof NavigationEnd))
      .subscribe((event) => {
        const url = (event as NavigationEnd).urlAfterRedirects || '';
        if (url.startsWith('/auth/') || url === '/access-denied') {
          this.reset();
        }
      });
  }

  ngOnDestroy(): void {
    this.navSub.unsubscribe();
    this.clearWatchdog();
  }

  /**
   * Start a loading operation. Increments active request count.
   * @param message Optional custom message for this operation
   */
  show(message?: string): void {
    if (message) {
      this.currentMessage.set(message);
    }
    this.activeRequests.update((count) => count + 1);
    this.armWatchdog();
  }

  /**
   * End a loading operation. Decrements active request count.
   */
  hide(): void {
    this.activeRequests.update((count) => {
      const next = count > 0 ? count - 1 : 0;
      if (next === 0) {
        this.currentMessage.set('Loading, please wait...');
        this.clearWatchdog();
      }
      return next;
    });
  }

  /**
   * Force reset all active loading operations
   */
  reset(): void {
    this.clearWatchdog();
    this.activeRequests.set(0);
    this.currentMessage.set('Loading, please wait...');
  }

  private armWatchdog(): void {
    this.clearWatchdog();
    this.watchdogTimer = setTimeout(() => {
      if (this.activeRequests() > 0) {
        console.warn('[LoadingService] Loader watchdog triggered; resetting stale loading state.');
        this.reset();
      }
    }, 12000);
  }

  private clearWatchdog(): void {
    if (this.watchdogTimer) {
      clearTimeout(this.watchdogTimer);
      this.watchdogTimer = null;
    }
  }
}
