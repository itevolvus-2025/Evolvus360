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

import { AuthService } from '../../../../core/services/auth.service';
import { NotificationService } from '../../../../core/services/notification.service';
import { ButtonComponent } from '../../../../shared/ui/button/button.component';
import { DataTableComponent } from '../../../../shared/ui/data-table/data-table.component';
import { DropdownComponent, DropdownOption } from '../../../../shared/ui/dropdown/dropdown.component';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import { AssignEmployeeModalComponent } from '../../components/assign-employee-modal/assign-employee-modal.component';
import {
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
  imports: [
    CommonModule,
    RouterLink,
    ButtonComponent,
    DataTableComponent,
    DropdownComponent,
    IconComponent,
    AssignEmployeeModalComponent,
  ],
  templateUrl: './projects.component.html',
  styleUrl: './projects.component.scss',
})
export class ProjectsComponent {
  private readonly projectService = inject(ProjectManagementService);
  private readonly toast = inject(NotificationService);
  readonly auth = inject(AuthService);
  private readonly destroyRef = inject(DestroyRef);

  private readonly searchInput$ = new Subject<string>();

  readonly loading = signal(true);
  readonly loadError = signal('');

  readonly rawProjects = signal<EnrichedProjectView[]>([]);
  readonly totalItems = signal(0);
  readonly summary = signal<ProjectSummaryCounts>({ total: 0, active: 0, completed: 0 });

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

  readonly assigningProject = signal<ProjectTableRow | null>(null);
  readonly assigningMemberIds = computed(
    () => this.assigningProject()?.members.map((m) => m.employeeId) ?? []
  );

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

    this.loadProjects();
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

  openAssignModal(project: ProjectTableRow): void {
    this.assigningProject.set(project);
  }

  closeAssignModal(): void {
    this.assigningProject.set(null);
  }

  onEmployeesAssigned(): void {
    this.closeAssignModal();
    this.loadProjects();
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
