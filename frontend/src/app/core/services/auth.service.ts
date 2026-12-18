import { Injectable, OnDestroy, computed, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { Observable, catchError, defer, finalize, firstValueFrom, from, map, of, shareReplay, timeout } from 'rxjs';
import { User, UserRole } from '../models/hrms.models';
import { TokenResponse } from '../models/api.models';
import { ApiRequestError, ApiService } from './api.service';
import { API_ENDPOINTS } from '../constants/api-endpoints';
import { LoadingService } from './loading.service';

@Injectable({ providedIn: 'root' })
export class AuthService implements OnDestroy {
  private readonly router = inject(Router);
  private readonly apiService = inject(ApiService);
  private readonly loadingService = inject(LoadingService);

  private readonly sessionKey = 'hrms_session';
  private readonly tokenKey = 'access_token';
  private readonly refreshKey = 'refresh_token';
  private readonly expiryKey = 'token_expiry';
  private readonly temporaryPasswordKey = 'password_change_required';
  private readonly refreshLockKey = 'evolvus360_auth_refresh_lock';
  private readonly sessionStorageKeys = [this.sessionKey, this.tokenKey, this.refreshKey, this.expiryKey, this.temporaryPasswordKey];
  private readonly tabId = `${Date.now()}_${Math.random().toString(36).slice(2)}`;

  private readonly currentUser = signal<User | null>(this.restore());
  readonly user = this.currentUser.asReadonly();
  readonly isAuthenticated = computed(() => this.currentUser() !== null);
  readonly showLogoutModal = signal<boolean>(false);

  /** Active timeout handle for proactive background token refresh */
  private refreshTimer: ReturnType<typeof setTimeout> | null = null;

  /** In-flight token refresh observable mutex to prevent race conditions during rotation */
  private refreshInProgress$: Observable<TokenResponse | null> | null = null;

  /** Monotonic counter incremented on login/logout to discard stale in-flight refreshes */
  private authGeneration = 0;

  private readonly handleStorageEvent = (event: StorageEvent): void => {
    if (event.storageArea !== localStorage) return;
    if (event.key !== null && !this.sessionStorageKeys.includes(event.key)) return;

    const prevUser = this.currentUser();
    const nextUser = this.restore();

    if (!nextUser) {
      this.authGeneration++;
      this.clearRefreshTimer();
      this.loadingService.reset();
      this.showLogoutModal.set(false);
      this.currentUser.set(null);

      if (prevUser !== null && !this.isPublicRoute(this.router.url)) {
        void this.router.navigateByUrl('/auth/login');
      }
      return;
    }

    this.currentUser.set(nextUser);
    const expiryTimestamp = Number(this.getStoredItem(this.expiryKey));
    const remainingSeconds = Math.floor((expiryTimestamp - Date.now()) / 1000);
    if (Number.isFinite(expiryTimestamp) && remainingSeconds > 0) {
      this.scheduleTokenRefresh(remainingSeconds);
    }

    const cleanUrl = (this.router.url || '').split('?')[0].split('#')[0];
    if (prevUser === null && (cleanUrl === '/auth/login' || cleanUrl === '/auth')) {
      const target = this.getDefaultRoute();
      if (target && target !== '/auth/login') {
        void this.router.navigateByUrl(target);
      }
    }
  };

  constructor() {
    this.registerCrossTabSync();
    this.checkAndResumeSession();
  }

  ngOnDestroy(): void {
    if (typeof window !== 'undefined') {
      window.removeEventListener('storage', this.handleStorageEvent);
    }
    this.clearRefreshTimer();
  }

  /**
   * Check stored session and schedule token refresh or refresh immediately if near expiry
   */
  private checkAndResumeSession(): void {
    const refreshToken = this.getStoredItem(this.refreshKey);
    const accessToken = this.getStoredItem(this.tokenKey);
    const expiryStr = this.getStoredItem(this.expiryKey);

    if (this.getStoredItem(this.temporaryPasswordKey) === 'true') {
      const expiryTimestamp = Number(expiryStr);
      if (this.currentUser() && accessToken && Number.isFinite(expiryTimestamp) && expiryTimestamp > Date.now()) {
        return;
      }
      this.clearStoredSession();
      this.currentUser.set(null);
      return;
    }

    if (!this.currentUser() || !refreshToken || refreshToken === 'demo-hardcoded-session-token' || !accessToken) {
      this.clearStoredSession();
      this.currentUser.set(null);
      return;
    }

    const expiryTimestamp = Number(expiryStr);
    const remainingSeconds = Math.floor((expiryTimestamp - Date.now()) / 1000);

    if (Number.isFinite(expiryTimestamp) && remainingSeconds > 60) {
      this.scheduleTokenRefresh(remainingSeconds);
      this.refreshCurrentUser();
      return;
    }

    // Missing, invalid, or nearly expired access-token metadata must be refreshed.
    this.refreshToken().subscribe({
      error: (err) => console.warn('[AuthService] Startup token refresh error:', err),
    });
  }

  /**
   * Schedule automatic token refresh prior to access token expiry.
   * Refreshes 60 seconds before expiration (or 20% before for short-lived tokens).
   */
  scheduleTokenRefresh(expiresInSeconds: number): void {
    if (this.refreshTimer) {
      clearTimeout(this.refreshTimer);
      this.refreshTimer = null;
    }

    const bufferSeconds =
      expiresInSeconds > 120 ? 60 : Math.max(Math.floor(expiresInSeconds * 0.2), 5);
    const delayMs = Math.max((expiresInSeconds - bufferSeconds) * 1000, 5000);

    console.log(
      `[AuthService] Token expires in ${expiresInSeconds}s. Scheduled refresh in ${Math.round(
        delayMs / 1000
      )}s.`
    );

    this.refreshTimer = setTimeout(() => {
      console.log('[AuthService] Auto-refresh timer triggered. Fetching fresh access token...');
      this.refreshToken().subscribe({
        next: (data) => {
          if (data) {
            console.log('[AuthService] Token successfully refreshed and stored.');
          }
        },
        error: (err) => {
          console.error('[AuthService] Auto-refresh failed:', err);
        },
      });
    }, delayMs);
  }

  /**
   * Exchange the current refresh token for a new access token and rotated refresh token.
   * Coordinates across same-browser tabs via a lock so rotating tokens are never reused.
   * Endpoint: POST /api/v1/auth/refresh
   */
  refreshToken(): Observable<TokenResponse | null> {
    // If a refresh is already in-flight in this tab, return the shared observable
    if (this.refreshInProgress$) {
      return this.refreshInProgress$;
    }

    const initialRefreshToken = this.getStoredItem(this.refreshKey);
    if (!initialRefreshToken || initialRefreshToken === 'demo-hardcoded-session-token') {
      return of(null);
    }

    this.refreshInProgress$ = defer(() =>
      from(this.executeLockedRefresh(initialRefreshToken))
    ).pipe(
      shareReplay(1),
      finalize(() => {
        this.refreshInProgress$ = null;
      })
    );

    return this.refreshInProgress$;
  }

  private async executeLockedRefresh(initialRefreshToken: string): Promise<TokenResponse | null> {
    return this.runWithRefreshLock(async () => {
      const currentRefreshToken = this.getStoredItem(this.refreshKey);
      const currentAccessToken = this.getStoredItem(this.tokenKey);

      if (!currentRefreshToken || currentRefreshToken === 'demo-hardcoded-session-token') {
        this.currentUser.set(null);
        return null;
      }

      const expiryTimestamp = Number(this.getStoredItem(this.expiryKey));
      const remainingSeconds = Math.floor((expiryTimestamp - Date.now()) / 1000);

      // Another tab already rotated the refresh token while we waited on the lock.
      if (
        currentRefreshToken !== initialRefreshToken &&
        currentAccessToken &&
        (!Number.isFinite(expiryTimestamp) || remainingSeconds > 30)
      ) {
        const restoredUser = this.restore();
        if (restoredUser) {
          this.currentUser.set(restoredUser);
        }
        if (Number.isFinite(expiryTimestamp) && remainingSeconds > 0) {
          this.scheduleTokenRefresh(remainingSeconds);
        }
        return {
          access_token: currentAccessToken,
          refresh_token: currentRefreshToken,
          token_type: 'bearer',
          expires_in: Number.isFinite(expiryTimestamp) ? Math.max(remainingSeconds, 1) : 60,
          user: {
            id: String(restoredUser?.id ?? ''),
            email: restoredUser?.email ?? '',
            first_name: null,
            last_name: null,
            roles: restoredUser?.roles ?? [],
          },
          menus: restoredUser?.menus ?? [],
          permissions: restoredUser?.permissionCodes ?? restoredUser?.permissions ?? [],
        };
      }

      const generationAtStart = this.authGeneration;
      try {
        const response = await firstValueFrom(
          this.apiService
            .post<TokenResponse>(API_ENDPOINTS.auth.refresh, {
              refresh_token: currentRefreshToken,
            })
            .pipe(timeout(10000))
        );

        if (generationAtStart !== this.authGeneration) {
          return null;
        }

        if (response && response.data) {
          this.handleAuthSuccess(response.data);
          return response.data;
        }
        return null;
      } catch (err: unknown) {
        const msg = err instanceof Error ? err.message : String(err ?? '');
        const status = err instanceof ApiRequestError ? err.status : 0;
        console.warn('[AuthService] Refresh token call failed:', status, msg);

        // If refresh token is unauthorized, revoked, invalid, expired, or account is inactive -> log out cleanly
        if (
          status === 401 ||
          status === 403 ||
          msg.includes('401') ||
          msg.toLowerCase().includes('invalid refresh token') ||
          msg.toLowerCase().includes('revoked') ||
          msg.toLowerCase().includes('expired') ||
          msg.toLowerCase().includes('inactive')
        ) {
          this.logout();
        }
        throw err instanceof Error ? err : new Error(msg);
      }
    });
  }

  private async runWithRefreshLock<T>(fn: () => Promise<T>): Promise<T> {
    if (typeof navigator !== 'undefined' && navigator.locks?.request) {
      return navigator.locks.request('evolvus360_auth_refresh', fn);
    }

    const lockTimeoutMs = 12_000;
    const lockTtlMs = 30_000;
    const startTime = Date.now();
    let acquired = false;

    while (Date.now() - startTime < lockTimeoutMs) {
      const now = Date.now();
      const raw = this.safeLocalGet(this.refreshLockKey);
      let existing: { owner?: string; expiresAt?: number } | null = null;
      if (raw) {
        try {
          existing = JSON.parse(raw) as { owner?: string; expiresAt?: number };
        } catch {
          existing = null;
        }
      }

      if (!existing || !existing.expiresAt || existing.expiresAt <= now || existing.owner === this.tabId) {
        this.safeLocalSet(
          this.refreshLockKey,
          JSON.stringify({ owner: this.tabId, expiresAt: now + lockTtlMs })
        );
        // Let simultaneous tabs finish their writes, then confirm we still own
        // the lease before sending a single-use rotating refresh token.
        await new Promise((resolve) => setTimeout(resolve, 25));
        const verification = this.safeLocalGet(this.refreshLockKey);
        try {
          acquired = JSON.parse(verification ?? 'null')?.owner === this.tabId;
        } catch {
          acquired = false;
        }
        if (acquired) {
          break;
        }
      }

      await new Promise((resolve) => setTimeout(resolve, 50));
    }

    // Never refresh without the cross-tab lock: the backend rotates tokens and
    // treats reuse of the old token as a compromised session.
    if (!acquired) {
      throw new Error('Unable to acquire the cross-tab token refresh lock.');
    }

    try {
      return await fn();
    } finally {
      const raw = this.safeLocalGet(this.refreshLockKey);
      try {
        if (JSON.parse(raw ?? 'null')?.owner === this.tabId) {
          this.safeLocalRemove(this.refreshLockKey);
        }
      } catch {
        // Ignore malformed lock data; the lease expires automatically.
      }
    }
  }

  refreshCurrentUser(): void {
    const token = this.getStoredItem(this.tokenKey);
    if (!token) return;
    this.apiService.get<any>(API_ENDPOINTS.auth.me).subscribe({
      next: (res) => {
        const ctx = res?.data;
        if (!ctx?.user) return;
        const authUser = ctx.user;
        const fullName =
          [authUser.first_name, authUser.last_name].filter(Boolean).join(' ').trim() ||
          authUser.email;
        const primaryRole = (authUser.roles?.[0]?.name ?? '') as UserRole;
        const updated: User = {
          id: authUser.id,
          name: fullName,
          email: authUser.email,
          role: primaryRole,
          roles: authUser.roles ?? [],
          token,
          permissions: ctx.permissions ?? [],
          permissionCodes: ctx.permissions ?? [],
          menus: ctx.menus ?? [],
        };
        this.persistSession(updated);
      },
      error: () => { },
    });
  }

  /**
   * Process and store successful auth token bundle (from login or refresh).
   */
  private handleAuthSuccess(data: TokenResponse): void {
    if (data.password_change_required) {
      this.setStoredItem(this.temporaryPasswordKey, 'true');
    } else if (this.getStoredItem(this.temporaryPasswordKey)) {
      this.setStoredItem(this.temporaryPasswordKey, 'false');
    }
    if (data.access_token) {
      this.setStoredItem(this.tokenKey, data.access_token);
    }
    if (data.password_change_required) {
      this.setStoredItem(this.refreshKey, '');
    }
    if (data.refresh_token) {
      this.setStoredItem(this.refreshKey, data.refresh_token);
    }
    if (data.expires_in && !data.password_change_required) {
      const expiryTimestamp = Date.now() + data.expires_in * 1000;
      this.setStoredItem(this.expiryKey, String(expiryTimestamp));
      this.scheduleTokenRefresh(data.expires_in);
    } else if (data.expires_in) {
      const expiryTimestamp = Date.now() + data.expires_in * 1000;
      this.setStoredItem(this.expiryKey, String(expiryTimestamp));
      this.clearRefreshTimer();
    }

    const authUser = data.user;
    if (authUser) {
      const fullName =
        [authUser.first_name, authUser.last_name]
          .filter(Boolean)
          .join(' ')
          .trim() || authUser.email;

      const primaryRole = (authUser.roles?.[0]?.name ?? '') as UserRole;

      const user: User = {
        id: authUser.id,
        name: fullName,
        email: authUser.email,
        role: primaryRole,
        roles: authUser.roles ?? [],
        token: data.access_token,
        permissions: data.permissions ?? [],
        permissionCodes: data.permissions ?? [],
        menus: data.menus ?? [],
      };

      this.persistSession(user);
    }
  }

  /**
   * Authenticate with backend API.
   * Credentials must be validated against the backend database.
   */
  login(
    email: string,
    password: string
  ): Observable<{ success: boolean; message?: string; passwordChangeRequired?: boolean }> {
    if (!email || password.length < 8) {
      return of({
        success: false,
        message: 'Valid email and password (min 8 chars) are required.',
      });
    }

    const trimmedEmail = email.trim().toLowerCase();

    // Authenticate with real Backend API (/api/v1/auth/login)
    return this.apiService
      .post<TokenResponse>(API_ENDPOINTS.auth.login, {
        email: trimmedEmail,
        password,
      })
      .pipe(
        map((response) => {
          if (response && response.data) {
            this.authGeneration++;
            this.handleAuthSuccess(response.data);
            return { success: true, passwordChangeRequired: response.data.password_change_required === true };
          }

          return {
            success: false,
            message: response?.message || 'Sign in failed. Please check your details and try again.',
          };
        }),
        catchError((err: Error) => {
          return of({
            success: false,
            message: err.message || 'Authentication failed. Please verify your credentials.',
          });
        })
      );
  }

  openLogoutModal(): void {
    this.showLogoutModal.set(true);
  }

  closeLogoutModal(): void {
    this.showLogoutModal.set(false);
  }

  confirmLogout(): void {
    this.showLogoutModal.set(false);
    this.logout();
  }

  logout(redirect = true): void {
    this.authGeneration++;
    this.clearRefreshTimer();

    const refreshToken = this.getStoredItem(this.refreshKey);
    if (refreshToken && refreshToken !== 'demo-hardcoded-session-token') {
      this.apiService
        .post(API_ENDPOINTS.auth.logout, { refresh_token: refreshToken })
        .subscribe({
          error: () => { }, // Fire-and-forget
        });
    }

    this.loadingService.reset();
    this.clearStoredSession();
    this.currentUser.set(null);
    if (redirect) {
      void this.router.navigateByUrl('/auth/login');
    }
  }

  /**
   * Check whether the logged-in user holds the specified action permission.
   * Sidebar visibility comes from assigned menus, independently of this check.
   */
  hasPermission(permission: string): boolean {
    const user = this.currentUser();
    if (!user) return false;

    const permissionCodes = user.permissionCodes ?? user.permissions;
    if (!permissionCodes || !Array.isArray(permissionCodes) || permissionCodes.length === 0) {
      return false;
    }

    const normalize = (value: string) => value.trim().toLowerCase().replace(/-/g, '_');
    const targetNorm = normalize(permission);
    return permissionCodes.some((p) => {
      if (typeof p !== 'string') return false;
      const candidate = normalize(p);
      return candidate === targetNorm;
    });
  }

  /**
   * Returns a default route that the logged-in user is authorized to open.
   */
  getDefaultRoute(): string {
    const user = this.currentUser();
    if (!user) return '/auth/login';

    if (this.hasPermission('reports.view')) return '/dashboard';
    if (this.hasPermission('roles.manage')) return '/administration';
    if (this.hasPermission('employees.view')) return '/users';
    if (this.hasPermission('employees.approvals.view')) return '/approval-hub';
    if (this.hasPermission('projects.view')) return '/projects';
    if (this.hasPermission('employees.self.view')) return '/leave/request';
    if (this.hasPermission('attendance.self.view')) return '/my-attendance';
    if (this.hasPermission('sessions.self.view')) return '/session-management';
    if (this.hasPermission('attendance.team.view')) return '/employee-attendance';
    if (this.hasPermission('timesheets.view')) return '/timesheets';
    if (this.hasPermission('notices.manage') || this.hasPermission('notices.view')) return '/notice-board';

    return '/access-denied';
  }

  hasMenu(menuName: string): boolean {
    const menus = this.currentUser()?.menus ?? [];
    const norm = (v: string) =>
      v
        .toLowerCase()
        .replace(/\bmanagement\b/g, '')
        .replace(/[^a-z0-9]/g, '')
        .replace(/s$/, '');
    const target = norm(menuName);
    return menus.some((m) => norm(m.menu_name) === target);
  }

  /**
   * Check whether the user has at least one permission in the requested list.
   */
  hasAnyPermission(permissions: string[]): boolean {
    return permissions.some((p) => this.hasPermission(p));
  }

  /**
   * Request password recovery link for registered user account (POST /api/v1/auth/forgot-password)
   */
  forgotPassword(email: string): Observable<{ success: boolean; message: string }> {
    const trimmedEmail = email.trim().toLowerCase();
    return this.apiService
      .post<any>(API_ENDPOINTS.auth.forgotPassword, { email: trimmedEmail })
      .pipe(
        map((res) => ({
          success: true,
          message: res?.message || 'Password reset link has been sent to your email.',
          data: res?.data,
        })),
        catchError((err: Error) => {
          return of({
            success: false,
            message: err.message || 'Unable to process password recovery request. Please check your email.',
          });
        })
      );
  }

  /**
   * Submit new password using single-use reset token (POST /api/v1/auth/reset-password)
   */
  resetPassword(payload: {
    token: string;
    email?: string;
    new_password: string;
    confirm_password: string;
  }): Observable<{ success: boolean; message: string }> {
    return this.apiService
      .post<void>(API_ENDPOINTS.auth.resetPassword, payload)
      .pipe(
        map((res) => ({
          success: true,
          message: res?.message || 'Password reset successful. You can now sign in with your new password.',
        })),
        catchError((err: Error) => {
          return of({
            success: false,
            message: err.message || 'Password reset failed. The link may have expired or is invalid.',
          });
        })
      );
  }

  changeTemporaryPassword(payload: { new_password: string; confirm_password: string }): Observable<{ success: boolean; message: string }> {
    return this.apiService
      .post<void>(API_ENDPOINTS.auth.changeTemporaryPassword, payload)
      .pipe(
        map((res) => ({ success: true, message: (res as any)?.message || 'Password changed. Please sign in again.' })),
        catchError((err: Error) => of({ success: false, message: err.message || 'Unable to change the temporary password.' }))
      );
  }

  getAccessToken(): string | null {
    const token = this.getStoredItem(this.tokenKey);
    return token && token !== 'demo-hardcoded-session-token' ? token : null;
  }

  getRefreshToken(): string | null {
    const token = this.getStoredItem(this.refreshKey);
    return token && token !== 'demo-hardcoded-session-token' ? token : null;
  }

  isMockSession(): boolean {
    return this.getStoredItem(this.tokenKey) === 'demo-hardcoded-session-token';
  }

  isTemporaryPasswordChangeRequired(): boolean {
    return this.getStoredItem(this.temporaryPasswordKey) === 'true';
  }

  getTokenExpiry(): number | null {
    const val = this.getStoredItem(this.expiryKey);
    return val ? parseInt(val, 10) : null;
  }

  isTokenExpired(): boolean {
    const expiry = this.getTokenExpiry();
    if (!expiry) return false;
    return Date.now() >= expiry;
  }

  private persistSession(user: User): void {
    this.setStoredItem(this.sessionKey, JSON.stringify(user));
    this.currentUser.set(user);
  }

  private restore(): User | null {
    try {
      this.migrateLegacySessionStorage();
      const user = JSON.parse(this.getStoredItem(this.sessionKey) ?? 'null') as User | null;
      const temporaryPasswordChange = this.getStoredItem(this.temporaryPasswordKey) === 'true';
      if (!user || !this.getStoredItem(this.tokenKey) || (!temporaryPasswordChange && !this.getStoredItem(this.refreshKey))) {
        return null;
      }
      return user;
    } catch {
      return null;
    }
  }

  private migrateLegacySessionStorage(): void {
    if (typeof sessionStorage === 'undefined' || typeof localStorage === 'undefined') {
      return;
    }

    try {
      const hasLocalSession = Boolean(
        localStorage.getItem(this.sessionKey) &&
        localStorage.getItem(this.tokenKey) &&
        localStorage.getItem(this.refreshKey)
      );

      if (!hasLocalSession) {
        const legacySession = sessionStorage.getItem(this.sessionKey);
        const legacyToken = sessionStorage.getItem(this.tokenKey);
        const legacyRefresh = sessionStorage.getItem(this.refreshKey);
        const legacyExpiry = sessionStorage.getItem(this.expiryKey);

        if (legacySession && legacyToken && legacyRefresh) {
          localStorage.setItem(this.sessionKey, legacySession);
          localStorage.setItem(this.tokenKey, legacyToken);
          localStorage.setItem(this.refreshKey, legacyRefresh);
          if (legacyExpiry) {
            localStorage.setItem(this.expiryKey, legacyExpiry);
          }
        }
      }

      for (const key of this.sessionStorageKeys) {
        sessionStorage.removeItem(key);
      }
      localStorage.removeItem('auth_storage_mode');
      sessionStorage.removeItem('auth_storage_mode');
    } catch {
      // Ignore storage access errors in restricted browser contexts
    }
  }

  private registerCrossTabSync(): void {
    if (typeof window !== 'undefined') {
      window.addEventListener('storage', this.handleStorageEvent);
    }
  }

  private clearRefreshTimer(): void {
    if (this.refreshTimer) {
      clearTimeout(this.refreshTimer);
      this.refreshTimer = null;
    }
  }

  private isPublicRoute(url: string): boolean {
    const cleanUrl = (url || '').split('?')[0].split('#')[0];
    return (
      cleanUrl.startsWith('/auth') ||
      cleanUrl.startsWith('/onboarding') ||
      cleanUrl.startsWith('/upload-attendance') ||
      cleanUrl === '/forgot-password' ||
      cleanUrl === '/reset-password'
    );
  }

  private getStoredItem(key: string): string | null {
    return this.safeLocalGet(key);
  }

  private setStoredItem(key: string, value: string): void {
    this.safeLocalSet(key, value);
    try {
      sessionStorage.removeItem(key);
    } catch {
      // Ignore storage errors
    }
  }

  private clearStoredSession(): void {
    for (const key of this.sessionStorageKeys) {
      this.safeLocalRemove(key);
      try {
        sessionStorage.removeItem(key);
      } catch {
        // Ignore storage errors
      }
    }
    this.safeLocalRemove('auth_storage_mode');
    try {
      sessionStorage.removeItem('auth_storage_mode');
    } catch {
      // Ignore storage errors
    }
  }

  private safeLocalGet(key: string): string | null {
    try {
      return localStorage.getItem(key);
    } catch {
      return null;
    }
  }

  private safeLocalSet(key: string, value: string): void {
    try {
      localStorage.setItem(key, value);
    } catch {
      // Ignore storage quota/access errors
    }
  }

  private safeLocalRemove(key: string): void {
    try {
      localStorage.removeItem(key);
    } catch {
      // Ignore storage access errors
    }
  }
}
