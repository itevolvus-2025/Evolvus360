import { CommonModule } from '@angular/common';
import {
  Component,
  DestroyRef,
  HostListener,
  computed,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { RouterLink } from '@angular/router';
import { Subject, debounceTime, distinctUntilChanged } from 'rxjs';

import { NotificationService } from '../../../../core/services/notification.service';
import { ButtonComponent } from '../../../../shared/ui/button/button.component';
import { DataTableComponent } from '../../../../shared/ui/data-table/data-table.component';
import { DropdownComponent, DropdownOption } from '../../../../shared/ui/dropdown/dropdown.component';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import {
  EmployeeConflict,
  EmployeeOption,
  EnrichedProjectView,
  ProjectManagementService,
  ProjectStatus,
  ProjectSummaryCounts,
} from '../../data-access/project-management.service';

export type ProjectFilterOption = 'All' | 'Active' | 'Completed' | 'Inactive' | 'On Hold';

const FILTER_TO_STATUS: Record<ProjectFilterOption, ProjectStatus | ''> = {
  All: '',
  Active: 'ACTIVE',
  Completed: 'COMPLETED',
  Inactive: 'INACTIVE',
  'On Hold': 'ON_HOLD',
};

export interface ProjectTableRow {
  id: string;
  name: string;
  description: string;
  managers: string[];
  timelineDisplay: string;
  status: ProjectStatus;
  statusLabel: string;
  members: Array<{
    employeeId: string;
    name: string;
    initials: string;
    avatarBg: string;
    avatarColor: string;
  }>;
}

@Component({
  selector: 'app-projects',
  standalone: true,
  imports: [CommonModule, RouterLink, ButtonComponent, DataTableComponent, DropdownComponent, IconComponent],
  templateUrl: './projects.component.html',
  styleUrl: './projects.component.scss',
})
export class ProjectsComponent {
  private readonly projectService = inject(ProjectManagementService);
  private readonly toast = inject(NotificationService);
  private readonly destroyRef = inject(DestroyRef);

  private readonly searchInput$ = new Subject<string>();
  private readonly employeeSearchInput$ = new Subject<string>();

  readonly loading = signal(true);
  readonly loadError = signal('');

  readonly rawProjects = signal<EnrichedProjectView[]>([]);
  readonly totalItems = signal(0);
  readonly summary = signal<ProjectSummaryCounts>({ total: 0, active: 0, completed: 0 });
  readonly employees = signal<EmployeeOption[]>([]);

  readonly searchQuery = signal('');
  readonly statusFilter = signal<ProjectFilterOption>('All');
  readonly showFilterMenu = signal(false);
  readonly currentPage = signal(1);
  readonly pageSize = signal(10);

  readonly statusOptions: ProjectFilterOption[] = [
    'All',
    'Active',
    'Completed',
    'Inactive',
    'On Hold',
  ];

  readonly pageSizeOptions: DropdownOption[] = [
    { label: '10 / page', value: 10 },
    { label: '20 / page', value: 20 },
    { label: '50 / page', value: 50 },
  ];

  // Assign Employee Modal State
  readonly assigningProject = signal<ProjectTableRow | null>(null);
  readonly employeeSearchQuery = signal('');
  readonly selectedEmployeeIds = signal<string[]>([]);
  readonly assignSaving = signal(false);
  readonly assignError = signal('');
  readonly assignConflicts = signal<EmployeeConflict[]>([]);
  readonly deleteTarget = signal<ProjectTableRow | null>(null);
  readonly deletingProjectId = signal<string | null>(null);

  readonly projects = computed<ProjectTableRow[]>(() =>
    this.rawProjects().map((item) => ({
      id: item.project.id,
      name: item.project.project_name,
      description: item.project.description ?? '',
      managers: item.managers.map((m) => m.name),
      timelineDisplay: item.timelineDisplay,
      status: item.project.status,
      statusLabel: this.projectService.formatStatusLabel(item.project.status),
      members: item.members.map((m) => {
        const palette = this.projectService.getAvatarPalette(m.employee_id || m.name);
        return {
          employeeId: m.employee_id,
          name: m.name,
          initials: this.projectService.getInitials(m.name),
          avatarBg: palette.bg,
          avatarColor: palette.color,
        };
      }),
    }))
  );

  readonly totalProjectsCount = computed(() => this.summary().total);
  readonly activeProjectsCount = computed(() => this.summary().active);
  readonly completedProjectsCount = computed(() => this.summary().completed);

  constructor() {
    this.searchInput$
      .pipe(debounceTime(300), distinctUntilChanged(), takeUntilDestroyed(this.destroyRef))
      .subscribe(() => {
        this.currentPage.set(1);
        this.loadProjects();
      });

    this.employeeSearchInput$
      .pipe(debounceTime(300), distinctUntilChanged(), takeUntilDestroyed(this.destroyRef))
      .subscribe((query) => {
        this.loadEmployees(query);
      });

    this.loadProjects();
    this.loadEmployees('');
  }

  @HostListener('document:click')
  onDocumentClick(): void {
    if (this.showFilterMenu()) {
      this.showFilterMenu.set(false);
    }
  }

  loadProjects(): void {
    this.loading.set(true);
    this.loadError.set('');

    const search = this.searchQuery().trim();
    const status = FILTER_TO_STATUS[this.statusFilter()];

    this.projectService
      .getProjectsWithDetails({
        search: search || undefined,
        status: status || undefined,
        page: this.currentPage(),
        page_size: this.pageSize(),
      })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (result) => {
          this.rawProjects.set(result.items);
          this.totalItems.set(result.total);
          this.summary.set(result.summary);
          this.loading.set(false);
        },
        error: (err: Error) => {
          this.loadError.set(err.message || 'Unable to load projects.');
          this.loading.set(false);
        },
      });
  }

  loadEmployees(search = ''): void {
    this.projectService
      .getEmployees(search, 1, 100)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (rows) => this.employees.set(rows),
        error: () => {
          // Silently handled if employee directory fails initially
        },
      });
  }

  onSearchChange(query: string): void {
    this.searchQuery.set(query);
    this.searchInput$.next(query);
  }

  onPageChange(page: number): void {
    this.currentPage.set(page);
    this.loadProjects();
  }

  onPageSizeChange(size: string | number | null): void {
    const parsed = Number(size) || 10;
    this.pageSize.set(parsed);
    this.currentPage.set(1);
    this.loadProjects();
  }

  toggleFilterMenu(event: Event): void {
    event.stopPropagation();
    this.showFilterMenu.update((v) => !v);
  }

  setStatusFilter(option: ProjectFilterOption): void {
    this.statusFilter.set(option);
    this.showFilterMenu.set(false);
    this.currentPage.set(1);
    this.loadProjects();
  }

  onEmployeeSearchInput(query: string): void {
    this.employeeSearchQuery.set(query);
    this.employeeSearchInput$.next(query);
  }

  openAssignModal(project: ProjectTableRow): void {
    this.assigningProject.set(project);
    this.employeeSearchQuery.set('');
    this.selectedEmployeeIds.set([]);
    this.assignError.set('');
    this.assignConflicts.set([]);
    this.loadEmployees('');
  }

  closeAssignModal(): void {
    this.assigningProject.set(null);
    this.employeeSearchQuery.set('');
    this.selectedEmployeeIds.set([]);
    this.assignError.set('');
    this.assignConflicts.set([]);
  }

  isAlreadyMember(employeeId: string): boolean {
    const proj = this.assigningProject();
    if (!proj) return false;
    return proj.members.some((m) => m.employeeId === employeeId);
  }

  isEmployeeSelected(employeeId: string): boolean {
    return this.selectedEmployeeIds().includes(employeeId);
  }

  toggleEmployeeSelection(employeeId: string): void {
    if (this.isAlreadyMember(employeeId)) return;
    this.selectedEmployeeIds.update((list) =>
      list.includes(employeeId)
        ? list.filter((id) => id !== employeeId)
        : [...list, employeeId]
    );
  }

  areAllFilteredSelected(): boolean {
    const assignable = this.employees().filter(
      (e) => !this.isAlreadyMember(e.employee_id)
    );
    if (assignable.length === 0) return false;
    return assignable.every((e) => this.selectedEmployeeIds().includes(e.employee_id));
  }

  toggleSelectAllFiltered(): void {
    const assignableIds = this.employees()
      .filter((e) => !this.isAlreadyMember(e.employee_id))
      .map((e) => e.employee_id);
    if (assignableIds.length === 0) return;

    const allSelected = assignableIds.every((id) =>
      this.selectedEmployeeIds().includes(id)
    );
    if (allSelected) {
      const removeSet = new Set(assignableIds);
      this.selectedEmployeeIds.update((list) => list.filter((id) => !removeSet.has(id)));
    } else {
      this.selectedEmployeeIds.update((list) =>
        Array.from(new Set([...list, ...assignableIds]))
      );
    }
  }

  confirmAssignEmployees(): void {
    const project = this.assigningProject();
    const ids = this.selectedEmployeeIds();
    if (!project) return;
    if (ids.length === 0) {
      this.assignError.set('Please select at least one employee to assign.');
      return;
    }

    this.assignSaving.set(true);
    this.assignError.set('');
    this.assignConflicts.set([]);

    this.projectService
      .assignProjectMembers(project.id, { employee_ids: ids })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: () => {
          this.assignSaving.set(false);
          this.toast.success('Employee(s) assigned to project successfully.');
          this.closeAssignModal();
          this.loadProjects();
        },
        error: (
          err: Error & {
            details?: { conflicts?: EmployeeConflict[]; detail?: { conflicts?: EmployeeConflict[] } };
          }
        ) => {
          this.assignSaving.set(false);
          const rows = err.details?.conflicts ?? err.details?.detail?.conflicts ?? [];
          this.assignConflicts.set(rows);
          this.assignError.set(
            rows.length > 0
              ? `${rows.length} employee assignment conflict(s) detected.`
              : err.message || 'Failed to assign employees.'
          );
        },
      });
  }

  openDeleteConfirmation(project: ProjectTableRow): void {
    this.deleteTarget.set(project);
  }

  closeDeleteConfirmation(): void {
    if (this.deletingProjectId()) return;
    this.deleteTarget.set(null);
  }

  confirmDeleteProject(): void {
    const project = this.deleteTarget();
    if (!project || this.deletingProjectId()) return;

    this.deletingProjectId.set(project.id);
    this.projectService
      .deleteProject(project.id)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (message) => {
          this.deletingProjectId.set(null);
          this.deleteTarget.set(null);
          this.toast.success(message || `Project "${project.name}" deleted successfully.`);
          if (this.projects().length === 1 && this.currentPage() > 1) {
            this.currentPage.update((page) => page - 1);
          }
          this.loadProjects();
        },
        error: (err: Error) => {
          this.deletingProjectId.set(null);
          this.toast.error(err.message || 'Unable to delete project.');
        },
      });
  }
}
