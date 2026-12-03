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

import { NotificationService } from '../../../../core/services/notification.service';
import { ButtonComponent } from '../../../../shared/ui/button/button.component';
import { DataTableComponent } from '../../../../shared/ui/data-table/data-table.component';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import {
  EmployeeConflict,
  EmployeeOption,
  EnrichedProjectView,
  ProjectManagementService,
  ProjectStatus,
} from '../../data-access/project-management.service';

export type ProjectFilterOption = 'All' | 'Active' | 'Completed' | 'Inactive' | 'On Hold';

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
  imports: [CommonModule, RouterLink, ButtonComponent, DataTableComponent, IconComponent],
  templateUrl: './projects.component.html',
  styleUrl: './projects.component.scss',
})
export class ProjectsComponent {
  private readonly projectService = inject(ProjectManagementService);
  private readonly toast = inject(NotificationService);
  private readonly destroyRef = inject(DestroyRef);

  readonly loading = signal(true);
  readonly loadError = signal('');

  readonly rawProjects = signal<EnrichedProjectView[]>([]);
  readonly employees = signal<EmployeeOption[]>([]);

  readonly searchQuery = signal('');
  readonly statusFilter = signal<ProjectFilterOption>('All');
  readonly showFilterMenu = signal(false);
  readonly currentPage = signal(1);
  readonly pageSize = 10;

  readonly statusOptions: ProjectFilterOption[] = [
    'All',
    'Active',
    'Completed',
    'Inactive',
    'On Hold',
  ];

  // Assign Employee Modal State
  readonly assigningProject = signal<ProjectTableRow | null>(null);
  readonly employeeSearchQuery = signal('');
  readonly selectedEmployeeIds = signal<string[]>([]);
  readonly assignSaving = signal(false);
  readonly assignError = signal('');
  readonly assignConflicts = signal<EmployeeConflict[]>([]);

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

  readonly totalProjectsCount = computed(() => this.projects().length);
  readonly activeProjectsCount = computed(
    () => this.projects().filter((p) => p.status === 'ACTIVE').length
  );
  readonly completedProjectsCount = computed(
    () => this.projects().filter((p) => p.status === 'COMPLETED').length
  );

  readonly filteredProjects = computed(() => {
    const query = this.searchQuery().trim().toLowerCase();
    const filter = this.statusFilter();

    return this.projects().filter((project) => {
      if (filter !== 'All' && project.statusLabel !== filter) {
        return false;
      }
      if (!query) return true;
      return (
        project.name.toLowerCase().includes(query) ||
        project.description.toLowerCase().includes(query) ||
        project.managers.some((m) => m.toLowerCase().includes(query)) ||
        project.timelineDisplay.toLowerCase().includes(query) ||
        project.statusLabel.toLowerCase().includes(query)
      );
    });
  });

  readonly paginatedProjects = computed(() => {
    const start = (this.currentPage() - 1) * this.pageSize;
    return this.filteredProjects().slice(start, start + this.pageSize);
  });

  readonly filteredDirectoryEmployees = computed(() => {
    const query = this.employeeSearchQuery().trim().toLowerCase();
    if (!query) return this.employees();
    return this.employees().filter(
      (emp) =>
        emp.name.toLowerCase().includes(query) ||
        emp.employee_code.toLowerCase().includes(query) ||
        (emp.designation ?? '').toLowerCase().includes(query) ||
        (emp.department ?? '').toLowerCase().includes(query)
    );
  });

  constructor() {
    this.loadProjects();
    this.loadEmployees();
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
    this.projectService
      .getProjectsWithDetails({ page_size: 100 })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (rows) => {
          this.rawProjects.set(rows);
          this.loading.set(false);
        },
        error: (err: Error) => {
          this.loadError.set(err.message || 'Unable to load projects.');
          this.loading.set(false);
        },
      });
  }

  loadEmployees(): void {
    this.projectService
      .getEmployees('', 1, 100)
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
    this.currentPage.set(1);
  }

  toggleFilterMenu(event: Event): void {
    event.stopPropagation();
    this.showFilterMenu.update((v) => !v);
  }

  setStatusFilter(option: ProjectFilterOption): void {
    this.statusFilter.set(option);
    this.showFilterMenu.set(false);
    this.currentPage.set(1);
  }

  openAssignModal(project: ProjectTableRow): void {
    this.assigningProject.set(project);
    this.employeeSearchQuery.set('');
    this.selectedEmployeeIds.set([]);
    this.assignError.set('');
    this.assignConflicts.set([]);
    if (this.employees().length === 0) {
      this.loadEmployees();
    }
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
    const assignable = this.filteredDirectoryEmployees().filter(
      (e) => !this.isAlreadyMember(e.employee_id)
    );
    if (assignable.length === 0) return false;
    return assignable.every((e) => this.selectedEmployeeIds().includes(e.employee_id));
  }

  toggleSelectAllFiltered(): void {
    const assignableIds = this.filteredDirectoryEmployees()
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
}
