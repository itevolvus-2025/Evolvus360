import { Injectable, inject, signal } from '@angular/core';
import { Observable, catchError, map, of, throwError } from 'rxjs';
import { ApiService } from '../../../core/services/api.service';
import { API_ENDPOINTS } from '../../../core/constants/api-endpoints';
import { PermissionDto, RoleDto, RoleListResponse, RoleMenusDto, RolePermissionsDto, RoleUpdatePayload } from '../../../core/models/api.models';

export type RoleStatus = 'Active' | 'Inactive' | 'Deactive' | 'Pending';

export interface RoleRow {
  id: number | string;
  role: string;
  purpose: string;
  status: RoleStatus;
  scope: string;
  permissions?: string[];
  reasonForChange?: string;
  effectiveDate?: string;
  role_code?: string;
}

@Injectable({ providedIn: 'root' })
export class RoleService {
  private readonly apiService = inject(ApiService);

  /** Live dataset of roles backed by API and optimistic state */
  readonly roles = signal<RoleRow[]>([]);
  readonly totalRoleCount = signal(0);
  readonly totalRolePages = signal(1);

  listPermissions(): Observable<PermissionDto[]> {
    return this.apiService.get<PermissionDto[]>(API_ENDPOINTS.permissions.list).pipe(map((response) => response.data ?? []));
  }

  listMenus(): Observable<RoleMenusDto['menus']> {
    return this.apiService.get<RoleMenusDto['menus']>(API_ENDPOINTS.permissions.menus).pipe(map((response) => response.data ?? []));
  }

  getRolePermissions(id: string | number): Observable<RolePermissionsDto> {
    return this.apiService.get<RolePermissionsDto>(API_ENDPOINTS.roles.permissions(id)).pipe(map((response) => response.data!));
  }

  addRolePermissions(id: string | number, permissionIds: string[]): Observable<RolePermissionsDto> {
    return this.apiService.post<RolePermissionsDto>(API_ENDPOINTS.roles.permissions(id), { permission_ids: permissionIds }).pipe(map((response) => response.data!));
  }

  removeRolePermission(id: string | number, permissionId: string): Observable<RolePermissionsDto> {
    return this.apiService.delete<RolePermissionsDto>(API_ENDPOINTS.roles.permission(id, permissionId)).pipe(map((response) => response.data!));
  }

  replaceRolePermissions(id: string | number, permissionIds: string[]): Observable<RolePermissionsDto> {
    return this.apiService.put<RolePermissionsDto>(API_ENDPOINTS.roles.permissions(id), { permission_ids: permissionIds }).pipe(map((response) => response.data!));
  }

  getRoleMenus(id: string | number): Observable<RoleMenusDto> {
    return this.apiService.get<RoleMenusDto>(API_ENDPOINTS.roles.menus(id)).pipe(map((response) => response.data!));
  }

  replaceRoleMenus(id: string | number, menuIds: string[]): Observable<RoleMenusDto> {
    return this.apiService.put<RoleMenusDto>(API_ENDPOINTS.roles.menus(id), { menu_ids: menuIds }).pipe(map((response) => response.data!));
  }

  /** Loading state indicator */
  readonly isLoading = signal(false);
  readonly loadError = signal<string | null>(null);

  constructor() {
    this.loadRoles();
  }

  /**
   * Fetch roles from backend API (GET /api/v1/roles).
   */
  loadRoles(page = 1, pageSize = 10, search = ''): void {
    this.isLoading.set(true);
    this.loadError.set(null);
    const params: Record<string, any> = { page, page_size: pageSize };
    if (search && search.trim()) {
      params['search'] = search.trim();
    }
    this.apiService.get<RoleListResponse>(API_ENDPOINTS.roles.list, params).subscribe({
      next: (res) => {
        this.isLoading.set(false);
        const items = res?.data?.items;
        if (Array.isArray(items)) {
          const mapped: RoleRow[] = items.map((r: RoleDto) => ({
            id: r.id,
            role: this.formatRoleName(r.role || r.name || r.role_name || 'Role'),
            purpose: r.purpose || r.description || '',
            status: (r.status === 'Active' || r.status === 'ACTIVE' || r.is_active
              ? 'Active'
              : 'Deactive') as RoleStatus,
            scope: 'Department',
            permissions: r.permissions || [],
            effectiveDate: r.effective_date || r.effectiveDate || (r.created_at ? r.created_at.slice(0, 10) : ''),
            role_code: r.role_code,
          }));
          this.roles.set(mapped);
          this.totalRoleCount.set(res.data.pagination?.total ?? mapped.length);
          this.totalRolePages.set(res.data.pagination?.total_pages ?? Math.max(1, Math.ceil((res.data.pagination?.total ?? mapped.length) / pageSize)));
          console.log(`[RoleService] Loaded ${mapped.length} roles from backend API (Page ${page}, Total: ${this.totalRoleCount()}).`);
        } else {
          this.roles.set([]);
          this.totalRoleCount.set(0);
          this.totalRolePages.set(1);
        }
      },
      error: (err) => {
        this.isLoading.set(false);
        this.roles.set([]);
        this.totalRoleCount.set(0);
        this.totalRolePages.set(1);
        console.warn(
          '[RoleService] Could not load roles from backend API:',
          err.message
        );
      },
    });
  }

  getRoleById(id: number | string): RoleRow | undefined {
    return this.roles().find((r) => String(r.id) === String(id));
  }

  private formatRoleName(value: string): string {
    return value.trim().toLocaleLowerCase()
      .replace(/\b([\p{L}])/gu, (letter) => letter.toLocaleUpperCase());
  }

  /**
   * Fetch single role detail from backend API (GET /api/v1/roles/{id})
   */
  getRoleFromApi(id: number | string): Observable<RoleRow | null> {
    const isUuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(String(id));
    if (!isUuid || String(id).startsWith('temp_')) {
      const local = this.getRoleById(id);
      return of(local || null);
    }

    return this.apiService.get<RoleDto>(API_ENDPOINTS.roles.detail(id)).pipe(
      map((res) => {
        if (res && res.data) {
          const r = res.data;
          const mapped: RoleRow = {
            id: r.id,
            role: this.formatRoleName(r.role || r.name || r.role_name || 'Role'),
            purpose: r.purpose || r.description || '',
            status: (r.status === 'Active' || r.status === 'ACTIVE' || r.is_active
              ? 'Active'
              : 'Deactive') as RoleStatus,
            scope: 'Department',
            permissions: r.permissions || [],
            effectiveDate: r.effective_date || r.effectiveDate || (r.created_at ? r.created_at.slice(0, 10) : ''),
            role_code: r.role_code,
          };
          this.roles.update((list) => {
            const idx = list.findIndex((x) => String(x.id) === String(id));
            if (idx >= 0) {
              const updatedList = [...list];
              updatedList[idx] = { ...updatedList[idx], ...mapped };
              return updatedList;
            }
            return [mapped, ...list];
          });
          return mapped;
        }
        return this.getRoleById(id) || null;
      }),
      catchError((err) => {
        console.warn(`[RoleService] Could not fetch role ${id} from API, using local fallback:`, err.message);
        return of(this.getRoleById(id) || null);
      })
    );
  }

  /**
   * Create role with backend API sync (POST /api/v1/roles)
   * and optimistic local state.
   */
  addRole(roleData: Omit<RoleRow, 'id'>): Observable<RoleRow> {
    const tempId = `temp_${Date.now()}`;
    const newRole: RoleRow = {
      id: tempId,
      ...roleData,
    };

    // Optimistically update list
    this.roles.update((list) => [newRole, ...list]);

    // Send to Backend API
    return this.apiService
      .post<RoleDto>(API_ENDPOINTS.roles.create, {
        name: roleData.role.trim(),
        description: roleData.purpose?.trim(),
        permissions: [],
        status: roleData.status.toLowerCase() === 'active' ? 'active' : 'inactive',
      })
      .pipe(
        map((res) => {
          if (res?.data?.id) {
            const persisted: RoleRow = {
              ...newRole,
              id: res.data.id,
              role_code: res.data.role_code,
            };
            this.roles.update((list) =>
              list.map((r) => (r.id === tempId ? persisted : r))
            );
            this.totalRoleCount.update((count) => count + 1);
            console.log(`[RoleService] Role persisted to backend with ID ${res.data.id}`);
            return persisted;
          }
          return newRole;
        }),
        catchError((err: Error) => {
          console.warn('[RoleService] Backend create call failed, preserved locally:', err.message);
          this.roles.update((list) => list.filter((role) => role.id !== tempId));
          return throwError(() => err);
        })
      );
  }

  /**
   * Update role with backend API sync (PUT /api/v1/roles/{id})
   */
  updateRole(id: number | string, updated: Partial<RoleRow>): Observable<RoleRow> {
    const isUuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(String(id));

    // Update in-memory signals immediately for responsive UI
    this.roles.update((list) =>
      list.map((r) => (String(r.id) === String(id) ? { ...r, ...updated } : r))
    );

    const existing = this.getRoleById(id);
    const fallbackRole: RoleRow = {
      ...(existing || {
        id,
        role: updated.role || 'Role',
        purpose: updated.purpose || '',
        status: updated.status || 'Active',
        scope: 'Department',
        permissions: updated.permissions || [],
        effectiveDate: updated.effectiveDate || '',
      }),
      ...updated,
    };

    // If ID is not a backend UUID (e.g. offline mock or local), return local role
    if (!isUuid || String(id).startsWith('temp_')) {
      return of(fallbackRole);
    }

    const payload: RoleUpdatePayload = {
      name: updated.role?.trim(),
      description: updated.purpose?.trim(),
      permissions: Array.isArray(updated.permissions) ? updated.permissions : undefined,
      status: updated.status
        ? updated.status.toLowerCase() === 'active'
          ? 'active'
          : 'inactive'
        : undefined,
    };

    return this.apiService.put<RoleDto>(API_ENDPOINTS.roles.update(id), payload).pipe(
      map((res) => {
        if (res && res.data) {
          const r = res.data;
          const mapped: RoleRow = {
            id: r.id,
            role: this.formatRoleName(r.role || r.name || r.role_name || updated.role || 'Role'),
            purpose: r.purpose || r.description || updated.purpose || '',
            status: (r.status === 'Active' || r.status === 'ACTIVE' || r.is_active
              ? 'Active'
              : 'Deactive') as RoleStatus,
            scope: 'Department',
            permissions: r.permissions || updated.permissions || [],
            effectiveDate: r.effective_date || r.effectiveDate || updated.effectiveDate || (r.created_at ? r.created_at.slice(0, 10) : ''),
            role_code: r.role_code || existing?.role_code,
          };
          this.roles.update((list) =>
            list.map((item) => (String(item.id) === String(id) ? mapped : item))
          );
          console.log(`[RoleService] Role ${id} updated on backend successfully.`);
          return mapped;
        }
        return fallbackRole;
      }),
      catchError((err: Error) => {
        console.error(`[RoleService] Backend update failed for ${id}:`, err.message);
        return throwError(() => err);
      })
    );
  }

  /**
   * Delete / deactivate role with backend API sync (DELETE /api/v1/roles/{id})
   */
  deleteRole(id: number | string): Observable<boolean> {
    this.roles.update((list) => list.filter((r) => String(r.id) !== String(id)));

    const isUuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(String(id));
    if (isUuid) {
      return this.apiService.delete<void>(API_ENDPOINTS.roles.delete(id)).pipe(
        map(() => {
          this.totalRoleCount.update((count) => Math.max(0, count - 1));
          return true;
        }),
        catchError((err) => {
          console.warn(`[RoleService] Backend delete failed for ${id}:`, err.message);
          return of(false);
        })
      );
    }
    return of(true);
  }
}
