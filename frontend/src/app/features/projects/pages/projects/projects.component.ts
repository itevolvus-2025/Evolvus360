import {
  ChangeDetectionStrategy,
  Component,
  HostListener,
  computed,
  inject,
  signal,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterLink } from '@angular/router';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import { ButtonComponent } from '../../../../shared/ui/button/button.component';
import { DataTableComponent } from '../../../../shared/ui/data-table';
import { NotificationService } from '../../../../core/services/notification.service';
import {
  ProjectEmployeeDirectoryItem,
  ProjectManagementService,
  ProjectRecord,
  ProjectStatus,
} from '../../data-access/project-management.service';

@Component({
  selector: 'app-projects',
  standalone: true,
  imports: [CommonModule, RouterLink, IconComponent, ButtonComponent, DataTableComponent],
  templateUrl: './projects.component.html',
  styleUrl: './projects.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ProjectsComponent {
  readonly projectService = inject(ProjectManagementService);
  private readonly notification = inject(NotificationService);

  readonly searchQuery = signal('');
  readonly statusFilter = signal<'All' | ProjectStatus>('All');
  readonly statusOptions: Array<'All' | ProjectStatus> = ['All', 'Active', 'Completed'];
  readonly showFilterMenu = signal(false);
  readonly currentPage = signal(1);
  readonly pageSize = 10;

  readonly projects = this.projectService.projects;

  readonly totalProjectsCount = computed(() => this.projects().length);
  readonly activeProjectsCount = computed(
    () => this.projects().filter((p) => p.status === 'Active').length
  );
  readonly completedProjectsCount = computed(
    () => this.projects().filter((p) => p.status === 'Completed').length
  );

  readonly filteredProjects = computed(() => {
    const query = this.searchQuery().trim().toLowerCase();
    const filter = this.statusFilter();

    return this.projects().filter((p) => {
      if (filter !== 'All' && p.status !== filter) return false;
      if (query) {
        const hay = `${p.name} ${p.managers.join(' ')} ${p.description} ${p.status}`.toLowerCase();
        if (!hay.includes(query)) return false;
      }
      return true;
    });
  });

  readonly paginatedProjects = computed(() => {
    const start = (this.currentPage() - 1) * this.pageSize;
    return this.filteredProjects().slice(start, start + this.pageSize);
  });

  // Assign Employee Modal state
  readonly assigningProject = signal<ProjectRecord | null>(null);
  readonly employeeSearchQuery = signal('');
  readonly selectedEmployeeCodes = signal<string[]>([]);

  readonly filteredDirectoryEmployees = computed(() => {
    const q = this.employeeSearchQuery().trim().toLowerCase();
    const list = this.projectService.employeeDirectory;
    if (!q) return list;
    return list.filter((emp) =>
      `${emp.name} ${emp.employeeCode} ${emp.designation} ${emp.department}`
        .toLowerCase()
        .includes(q)
    );
  });

  readonly areAllFilteredSelected = computed(() => {
    const visible = this.filteredDirectoryEmployees();
    if (visible.length === 0) return false;
    const selected = this.selectedEmployeeCodes();
    return visible.every((emp) => selected.includes(emp.employeeCode));
  });

  @HostListener('document:click')
  onDocumentClick(): void {
    if (this.showFilterMenu()) {
      this.showFilterMenu.set(false);
    }
  }

  onSearchChange(val: string): void {
    this.searchQuery.set(val);
    this.currentPage.set(1);
  }

  toggleFilterMenu(event: Event): void {
    event.stopPropagation();
    this.showFilterMenu.update((v) => !v);
  }

  setStatusFilter(status: 'All' | ProjectStatus): void {
    this.statusFilter.set(status);
    this.currentPage.set(1);
    this.showFilterMenu.set(false);
  }

  openAssignModal(project: ProjectRecord): void {
    this.assigningProject.set(project);
    this.employeeSearchQuery.set('');
    this.selectedEmployeeCodes.set(
      project.allocations.map((a) => a.employeeCode)
    );
  }

  closeAssignModal(): void {
    this.assigningProject.set(null);
    this.employeeSearchQuery.set('');
    this.selectedEmployeeCodes.set([]);
  }

  isEmployeeSelected(code: string): boolean {
    return this.selectedEmployeeCodes().includes(code);
  }

  toggleEmployeeSelection(code: string): void {
    this.selectedEmployeeCodes.update((list) =>
      list.includes(code) ? list.filter((c) => c !== code) : [...list, code]
    );
  }

  toggleSelectAllFiltered(): void {
    const visibleCodes = this.filteredDirectoryEmployees().map((e) => e.employeeCode);
    if (this.areAllFilteredSelected()) {
      this.selectedEmployeeCodes.update((list) =>
        list.filter((c) => !visibleCodes.includes(c))
      );
      return;
    }
    this.selectedEmployeeCodes.update((list) => {
      const merged = new Set([...list, ...visibleCodes]);
      return Array.from(merged);
    });
  }

  confirmAssignEmployees(): void {
    const project = this.assigningProject();
    if (!project) return;

    const selectedCodes = this.selectedEmployeeCodes();
    const chosenEmployees: ProjectEmployeeDirectoryItem[] =
      this.projectService.employeeDirectory.filter((emp) =>
        selectedCodes.includes(emp.employeeCode)
      );

    this.projectService.assignEmployeesToProject(project.id, chosenEmployees);
    this.notification.show(
      `Assigned ${selectedCodes.length} employee(s) to ${project.name}.`,
      'success'
    );
    this.closeAssignModal();
  }
}
