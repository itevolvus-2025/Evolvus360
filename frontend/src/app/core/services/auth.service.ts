import { Injectable, computed, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { Observable, catchError, finalize, map, of, shareReplay, throwError, timeout } from 'rxjs';
import { User, UserRole } from '../models/hrms.models';
import { TokenResponse } from '../models/api.models';
import { ApiRequestError, ApiService } from './api.service';
import { API_ENDPOINTS } from '../constants/api-endpoints';
import { LoadingService } from './loading.service';

@Injectable({ providedIn: 'root' })
export class AuthService {
  private readonly router = inject(Router);
  private readonly apiService = inject(ApiService);
  private readonly loadingService = inject(LoadingService);

  private readonly sessionKey = 'hrms_session';
  private readonly tokenKey = 'access_token';
  private readonly refreshKey = 'refresh_token';
  private readonly expiryKey = 'token_expiry';
  private readonly temporaryPasswordKey = 'password_change_required';
  private readonly sessionStorageKeys = [this.sessionKey, this.tokenKey, this.refreshKey, this.expiryKey, this.temporaryPasswordKey];

  private readonly currentUser = signal<User | null>(this.restore());
  readonly user = this.currentUser.asReadonly();
  readonly isAuthenticated = computed(() => this.currentUser() !== null);
  readonly showLogoutModal = signal<boolean>(false);

  /** Active timeout handle for proactive background token refresh */
  private refreshTimer: ReturnType<typeof setTimeout> | null = null;

  /** In-flight token refresh observable mutex to prevent race conditions during rotation */
  private refreshInProgress$: Observable<TokenResponse | null> | null = null;

  constructor() {
    this.clearLegacyLocalSession();
    this.checkAndResumeSession();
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
      if (accessToken && Number.isFinite(expiryTimestamp) && expiryTimestamp > Date.now()) {
        this.currentUser.set(this.restore());
        return;
      }
      this.clearStoredSession();
      this.currentUser.set(null);
      return;
    }

    if (!refreshToken || refreshToken === 'demo-hardcoded-session-token' || !accessToken) {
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
   * Endpoint: POST /api/v1/auth/refresh
   */
  refreshToken(): Observable<TokenResponse | null> {
    // If a refresh is already in-flight, return the shared observable
    if (this.refreshInProgress$) {
      return this.refreshInProgress$;
    }

    const refreshToken = this.getStoredItem(this.refreshKey);
    if (!refreshToken || refreshToken === 'demo-hardcoded-session-token') {
      return of(null);
    }

    this.refreshInProgress$ = this.apiService
      .post<TokenResponse>(API_ENDPOINTS.auth.refresh, { refresh_token: refreshToken })
      .pipe(
        timeout(10000),
        map((response) => {
          if (response && response.data) {
            this.handleAuthSuccess(response.data);
            return response.data;
          }
          return null;
        }),
        catchError((err: unknown) => {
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
          return throwError(() => (err instanceof Error ? err : new Error(msg)));
        }),
        shareReplay(1),
        finalize(() => {
          this.refreshInProgress$ = null;
        })
      );

    return this.refreshInProgress$;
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
      error: () => {},
    });
  }

  /**
   * Process and store successful auth token bundle (from login or refresh).
   */
  private handleAuthSuccess(data: TokenResponse): void {
    if (data.password_change_required) {
      this.setStoredItem(this.temporaryPasswordKey, 'true');
    } else {
      this.getStoredItem(this.temporaryPasswordKey) && this.setStoredItem(this.temporaryPasswordKey, 'false');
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
      if (this.refreshTimer) {
        clearTimeout(this.refreshTimer);
        this.refreshTimer = null;
      }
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

  logout(): void {
    if (this.refreshTimer) {
      clearTimeout(this.refreshTimer);
      this.refreshTimer = null;
    }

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
    void this.router.navigateByUrl('/auth/login');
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

  private clearLegacyLocalSession(): void {
    for (const key of this.sessionStorageKeys) {
      localStorage.removeItem(key);
    }
    localStorage.removeItem('auth_storage_mode');
  }

  private getStoredItem(key: string): string | null {
    return sessionStorage.getItem(key);
  }

  private setStoredItem(key: string, value: string): void {
    localStorage.removeItem(key);
    sessionStorage.setItem(key, value);
  }

  private clearStoredSession(): void {
    for (const key of this.sessionStorageKeys) {
      localStorage.removeItem(key);
      sessionStorage.removeItem(key);
    }
  }
}
