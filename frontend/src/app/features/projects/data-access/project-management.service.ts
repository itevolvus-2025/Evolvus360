import { Injectable, inject } from '@angular/core';
import { HttpParams } from '@angular/common/http';
import { Observable, catchError, forkJoin, map, of, switchMap } from 'rxjs';
import { ApiService } from '../../../core/services/api.service';
import { API_ENDPOINTS } from '../../../core/constants/api-endpoints';

export type ProjectStatus = 'ACTIVE' | 'INACTIVE' | 'COMPLETED' | 'ON_HOLD';

export interface ProjectRecord {
  id: string;
  project_name: string;
  description: string | null;
  start_date: string | null;
  end_date: string | null;
  status: ProjectStatus;
  created_by_user_id: string;
  created_at: string;
  updated_at: string;
}

export interface ProjectCreateRequest {
  project_name: string;
  description?: string | null;
  start_date?: string | null;
  end_date?: string | null;
  manager_employee_ids: string[];
  employee_ids: string[];
}

export interface ProjectUpdateRequest {
  project_name?: string;
  description?: string | null;
  start_date?: string | null;
  end_date?: string | null;
}

export interface ProjectStatusRequest {
  status: ProjectStatus;
}

export interface ManagerBatchRequest {
  manager_employee_ids: string[];
}

export interface EmployeeBatchRequest {
  employee_ids: string[];
  reason?: string | null;
}

export interface ProjectAssignment {
  employee_id: string;
  employee_code?: string;
  name: string;
  assigned_at: string;
  is_active?: boolean;
  reason?: string | null;
}

export interface ProjectDetails {
  project: ProjectRecord;
  managers: ProjectAssignment[];
  members: ProjectAssignment[];
}

export interface EmployeeProject {
  project: ProjectRecord;
  assigned_at: string;
  managers: ProjectAssignment[];
}

export interface ProjectListQuery {
  search?: string;
  status?: ProjectStatus | '';
  page?: number;
  page_size?: number;
}

export interface AssignmentListQuery {
  search?: string;
  is_active?: boolean | null;
  page?: number;
  page_size?: number;
}

export interface EmployeeOption {
  employee_id: string;
  name: string;
  employee_code: string;
  designation?: string;
  department?: string;
}

export interface EmployeeOptionPage {
  items: EmployeeOption[];
  pagination: { page: number; page_size: number; total: number; total_pages: number };
}

export interface EmployeeConflict {
  employee_id: string;
  employee_name: string;
  existing_project_id: string;
  existing_project_name: string;
  manager_names: string[];
  message: string;
}

export interface ConflictError {
  message?: string;
  conflicts: EmployeeConflict[];
}

export interface ProjectAllocationMeta {
  workType?: string;
  startDate?: string;
  endDate?: string;
}

export interface ProjectUiMeta {
  workTypes?: string[];
  allocations?: Record<string, ProjectAllocationMeta>;
}

export interface EnrichedProjectView {
  project: ProjectRecord;
  managers: ProjectAssignment[];
  members: ProjectAssignment[];
  timelineDisplay: string;
}

export interface ProjectSummaryCounts {
  total: number;
  active: number;
  completed: number;
}

export interface PaginatedProjectsResult {
  items: EnrichedProjectView[];
  total: number;
  page: number;
  size: number;
  summary: ProjectSummaryCounts;
}

interface RawPaginatedProjectResponse {
  statusCode: number;
  message: string;
  data: ProjectRecord[] | null;
  total?: number;
  page?: number;
  size?: number;
  summary?: ProjectSummaryCounts | null;
}

const UI_META_STORAGE_KEY = 'hrms_project_ui_meta_v1';

const AVATAR_PALETTES = [
  { bg: '#DBEAFE', color: '#1D4ED8' },
  { bg: '#E0E7FF', color: '#4338CA' },
  { bg: '#F3E8FF', color: '#7C3AED' },
  { bg: '#FEF3C7', color: '#B45309' },
  { bg: '#DCFCE7', color: '#15803D' },
  { bg: '#CFFAFE', color: '#0E7490' },
  { bg: '#FCE7F3', color: '#BE185D' },
];

@Injectable({ providedIn: 'root' })
export class ProjectManagementService {
  private readonly api = inject(ApiService);

  readonly defaultWorkTypes: string[] = [
    'Full-Stack Dev',
    'UI/UX Design',
    'Backend Lead',
    'QA Engineer',
    'DevOps & Cloud',
    'Bio',
    'Chemistry',
  ];

  createProject(payload: ProjectCreateRequest): Observable<ProjectRecord> {
    return this.api
      .post<ProjectRecord>(API_ENDPOINTS.projects.list, payload)
      .pipe(map((r) => r.data!));
  }

  getProjects(query: ProjectListQuery = {}): Observable<ProjectRecord[]> {
    return this.api
      .get<ProjectRecord[]>(API_ENDPOINTS.projects.list, this.params(query))
      .pipe(map((r) => r.data ?? []));
  }

  getProjectsWithDetails(query: ProjectListQuery = {}): Observable<PaginatedProjectsResult> {
    const page = query.page ?? 1;
    const pageSize = query.page_size ?? 10;
    return this.api
      .get<ProjectRecord[]>(API_ENDPOINTS.projects.list, this.params({ ...query, page, page_size: pageSize }))
      .pipe(
        switchMap((resp) => {
          const raw = resp as unknown as RawPaginatedProjectResponse;
          const projects = raw.data ?? [];
          const total = typeof raw.total === 'number' ? raw.total : projects.length;
          const summary: ProjectSummaryCounts = raw.summary ?? {
            total,
            active: projects.filter((p) => p.status === 'ACTIVE').length,
            completed: projects.filter((p) => p.status === 'COMPLETED').length,
          };
          if (projects.length === 0) {
            return of({
              items: [],
              total,
              page,
              size: pageSize,
              summary,
            });
          }
          return forkJoin(
            projects.map((proj) =>
              this.getProjectById(proj.id).pipe(
                map((details) => ({
                  project: details.project ?? proj,
                  managers: (details.managers ?? []).filter((m) => m.is_active !== false),
                  members: (details.members ?? []).filter((m) => m.is_active !== false),
                  timelineDisplay: this.formatTimeline(proj.start_date, proj.end_date),
                })),
                catchError(() =>
                  of({
                    project: proj,
                    managers: [],
                    members: [],
                    timelineDisplay: this.formatTimeline(proj.start_date, proj.end_date),
                  })
                )
              )
            )
          ).pipe(
            map((items) => ({
              items,
              total,
              page,
              size: pageSize,
              summary,
            }))
          );
        })
      );
  }

  getProjectById(id: string): Observable<ProjectDetails> {
    return this.api
      .get<ProjectDetails>(API_ENDPOINTS.projects.detail(id))
      .pipe(map((r) => r.data!));
  }

  updateProject(id: string, payload: ProjectUpdateRequest): Observable<ProjectRecord> {
    return this.api
      .put<ProjectRecord>(API_ENDPOINTS.projects.detail(id), payload)
      .pipe(map((r) => r.data!));
  }

  deleteProject(id: string): Observable<string> {
    return this.api
      .delete<void>(API_ENDPOINTS.projects.delete(id))
      .pipe(map((r) => r.message));
  }

  updateProjectStatus(id: string, payload: ProjectStatusRequest): Observable<ProjectRecord> {
    return this.api
      .patch<ProjectRecord>(API_ENDPOINTS.projects.status(id), payload)
      .pipe(map((r) => r.data!));
  }

  addProjectManagers(id: string, payload: ManagerBatchRequest): Observable<ProjectAssignment[]> {
    return this.api
      .post<ProjectAssignment[]>(API_ENDPOINTS.projects.managers(id), payload)
      .pipe(map((r) => r.data ?? []));
  }

  getProjectManagers(id: string, query: AssignmentListQuery = {}): Observable<ProjectAssignment[]> {
    return this.api
      .get<ProjectAssignment[]>(API_ENDPOINTS.projects.managers(id), this.params(query))
      .pipe(map((r) => r.data ?? []));
  }

  deactivateProjectManager(id: string, employeeId: string): Observable<string> {
    return this.api
      .delete<void>(API_ENDPOINTS.projects.manager(id, employeeId))
      .pipe(map((r) => r.message));
  }

  assignProjectMembers(id: string, payload: EmployeeBatchRequest): Observable<ProjectAssignment[]> {
    return this.api
      .post<ProjectAssignment[]>(API_ENDPOINTS.projects.members(id), payload)
      .pipe(map((r) => r.data ?? []));
  }

  getProjectMembers(id: string, query: AssignmentListQuery = {}): Observable<ProjectAssignment[]> {
    return this.api
      .get<ProjectAssignment[]>(API_ENDPOINTS.projects.members(id), this.params(query))
      .pipe(map((r) => r.data ?? []));
  }

  releaseProjectMember(id: string, employeeId: string, reason?: string): Observable<string> {
    const params = reason?.trim()
      ? new HttpParams().set('reason', reason.trim())
      : undefined;
    return this.api
      .delete<void>(API_ENDPOINTS.projects.member(id, employeeId), params)
      .pipe(map((r) => r.message));
  }

  getEmployeeProject(employeeId: string): Observable<EmployeeProject | null> {
    return this.api
      .get<EmployeeProject | null>(API_ENDPOINTS.projects.employeeProject(employeeId))
      .pipe(map((r) => r.data ?? null));
  }

  getEmployees(search = '', page = 1, pageSize = 100): Observable<EmployeeOption[]> {
    let params = new HttpParams().set('page', page).set('page_size', pageSize);
    if (search.trim()) params = params.set('search', search.trim());
    return this.api
      .get<{ items: Array<Record<string, unknown>> }>(API_ENDPOINTS.users.list, params)
      .pipe(
        map((r) =>
          (r.data?.items ?? []).map((row) => ({
            employee_id: String(row['employee_id'] ?? row['id']),
            name: [row['first_name'], row['middle_name'], row['last_name']]
              .filter(Boolean)
              .join(' '),
            employee_code: String(row['employee_code'] ?? ''),
            designation: String(row['designation'] ?? ''),
            department:
              typeof row['department'] === 'object' && row['department']
                ? String((row['department'] as Record<string, unknown>)['name'] ?? '')
                : String(row['department'] ?? ''),
          }))
        )
      );
  }

  getEligibleManagers(search = '', page = 1, pageSize = 20): Observable<EmployeeOptionPage> {
    return this.getEligibleEmployeeOptions(API_ENDPOINTS.projects.eligibleManagers, search, page, pageSize);
  }

  getEligibleMembers(search = '', page = 1, pageSize = 20): Observable<EmployeeOptionPage> {
    return this.getEligibleEmployeeOptions(API_ENDPOINTS.projects.eligibleMembers, search, page, pageSize);
  }

  private getEligibleEmployeeOptions(url: string, search: string, page: number, pageSize: number): Observable<EmployeeOptionPage> {
    const params = new HttpParams().set('search', search.trim()).set('page', page).set('page_size', pageSize);
    interface EligibleEmployeeDto extends EmployeeOption { first_name?: string; middle_name?: string | null; last_name?: string; }
    return this.api.get<{ items: EligibleEmployeeDto[]; pagination: EmployeeOptionPage['pagination'] }>(url, params).pipe(map((response) => ({
      items: (response.data?.items ?? []).map((row) => ({
        employee_id: row.employee_id,
        employee_code: row.employee_code,
        name: row.name || [row.first_name, row.middle_name, row.last_name].filter(Boolean).join(' '),
        designation: row.designation ?? '',
        department: row.department ?? '',
      })),
      pagination: response.data?.pagination ?? { page, page_size: pageSize, total: 0, total_pages: 0 },
    })));
  }

  /* ==========================================================================
     UI Presentation & Work-Type Metadata Helpers
     ========================================================================== */
  getProjectUiMeta(projectId: string): ProjectUiMeta {
    const store = this.readUiMetaStore();
    return store[projectId] ?? {};
  }

  saveProjectWorkTypes(projectId: string, workTypes: string[]): void {
    const store = this.readUiMetaStore();
    const current = store[projectId] ?? {};
    store[projectId] = { ...current, workTypes: [...workTypes] };
    this.writeUiMetaStore(store);
  }

  saveAllocationMeta(
    projectId: string,
    employeeId: string,
    meta: ProjectAllocationMeta
  ): void {
    const store = this.readUiMetaStore();
    const current = store[projectId] ?? {};
    const allocations = { ...(current.allocations ?? {}) };
    allocations[employeeId] = { ...(allocations[employeeId] ?? {}), ...meta };
    store[projectId] = { ...current, allocations };
    this.writeUiMetaStore(store);
  }

  formatTimeline(startIso?: string | null, endIso?: string | null): string {
    if (!startIso && !endIso) return '—';
    const startText = startIso ? this.formatShortDate(startIso) : '—';
    if (!endIso) return `${startText} – Ongoing`;
    return `${startText} – ${this.formatShortDate(endIso)}`;
  }

  formatShortDate(iso: string): string {
    if (!iso) return '—';
    const clean = iso.slice(0, 10);
    const parts = clean.split('-').map(Number);
    if (parts.length !== 3 || parts.some(Number.isNaN)) return iso;
    const d = new Date(parts[0], parts[1] - 1, parts[2]);
    return d.toLocaleDateString('en-GB', {
      day: '2-digit',
      month: 'short',
      year: 'numeric',
    });
  }

  formatStatusLabel(status: ProjectStatus | string): string {
    switch (status) {
      case 'ACTIVE':
        return 'Active';
      case 'COMPLETED':
        return 'Completed';
      case 'INACTIVE':
        return 'Inactive';
      case 'ON_HOLD':
        return 'On Hold';
      default:
        return status;
    }
  }

  getInitials(name: string): string {
    const parts = name.trim().split(/\s+/).filter(Boolean);
    if (parts.length === 0) return '?';
    if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
    return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
  }

  getAvatarPalette(seed: string): { bg: string; color: string } {
    let hash = 0;
    for (let i = 0; i < seed.length; i++) {
      hash = (hash * 31 + seed.charCodeAt(i)) >>> 0;
    }
    return AVATAR_PALETTES[hash % AVATAR_PALETTES.length];
  }

  private readUiMetaStore(): Record<string, ProjectUiMeta> {
    try {
      const raw = localStorage.getItem(UI_META_STORAGE_KEY);
      return raw ? (JSON.parse(raw) as Record<string, ProjectUiMeta>) : {};
    } catch {
      return {};
    }
  }

  private writeUiMetaStore(store: Record<string, ProjectUiMeta>): void {
    try {
      localStorage.setItem(UI_META_STORAGE_KEY, JSON.stringify(store));
    } catch {
      // Ignore storage quota errors
    }
  }

  private params(query: ProjectListQuery | AssignmentListQuery): HttpParams {
    let params = new HttpParams();
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined && value !== null && value !== '') {
        params = params.set(key, String(value));
      }
    }
    return params;
  }
}
