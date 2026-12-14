import { CommonModule } from '@angular/common';
import {
  Component,
  DestroyRef,
  ElementRef,
  HostListener,
  OnInit,
  computed,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router } from '@angular/router';
import { Observable, catchError, forkJoin, of } from 'rxjs';

import { NotificationService } from '../../../../core/services/notification.service';
import { ButtonComponent } from '../../../../shared/ui/button/button.component';
import { DataTableComponent } from '../../../../shared/ui/data-table/data-table.component';
import { DropdownOption } from '../../../../shared/ui/dropdown/dropdown.component';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import { AssignEmployeeModalComponent } from '../../components/assign-employee-modal/assign-employee-modal.component';
import {
  EmployeeOption,
  ProjectAssignment,
  ProjectDetails,
  ProjectManagementService,
  ProjectStatus,
} from '../../data-access/project-management.service';

export interface AllocationRowView {
  employeeId: string;
  employeeName: string;
  employeeCode: string;
  initials: string;
  avatarBg: string;
  avatarColor: string;
  workType: string;
  startDate: string;
  endDate: string;
  status: 'Active' | 'Inactive';
}

@Component({
  selector: 'app-project-edit',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    ButtonComponent,
    DataTableComponent,
    IconComponent,
    AssignEmployeeModalComponent,
  ],
  templateUrl: './project-edit.component.html',
  styleUrl: './project-edit.component.scss',
})
export class ProjectEditComponent implements OnInit {
  private readonly projectService = inject(ProjectManagementService);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly toast = inject(NotificationService);
  private readonly destroyRef = inject(DestroyRef);
  private readonly hostEl = inject(ElementRef<HTMLElement>);

  readonly activeTab = signal<'details' | 'allocation'>('details');
  readonly projectId = signal('');
  readonly loading = signal(true);
  readonly saving = signal(false);

  readonly employees = signal<EmployeeOption[]>([]);
  readonly managers = signal<EmployeeOption[]>([]);
  readonly managerPage = signal(0);
  readonly managerTotalPages = signal(1);
  readonly managerTotal = signal(0);
  readonly managerLoading = signal(false);
  private managerSearchTimer: ReturnType<typeof setTimeout> | null = null;
  readonly currentManagers = signal<ProjectAssignment[]>([]);
  readonly currentMembers = signal<ProjectAssignment[]>([]);

  // Project Details state
  readonly projectName = signal('');
  readonly projectDescription = signal('');
  readonly selectedManagerIds = signal<string[]>([]);
  readonly initialManagerIds = signal<string[]>([]);
  readonly managerSearchInput = signal('');
  readonly managerMenuOpen = signal(false);

  readonly projectStatus = signal<ProjectStatus>('ACTIVE');
  readonly initialStatus = signal<ProjectStatus>('ACTIVE');
  readonly selectedWorkTypes = signal<string[]>([]);
  readonly workTypeInput = signal('');
  readonly workTypeMenuOpen = signal(false);
  readonly startDate = signal('');
  readonly endDate = signal('');
  readonly submitted = signal(false);
  readonly errorMessage = signal('');

  // Employee Allocation table state
  readonly currentPage = signal(1);
  readonly pageSize = signal(25);

  // Assign Employee Modal state (opened by "+ Add Allocation" topbar button)
  readonly assignModalOpen = signal(false);
  readonly assignedMemberIds = computed(() =>
    this.currentMembers().map((m) => m.employee_id)
  );

  // Remove Allocation confirmation modal
  readonly deleteTarget = signal<AllocationRowView | null>(null);
  readonly deleteSaving = signal(false);
  readonly deleteReason = signal('');
  readonly deleteError = signal('');

  readonly managerDetachTarget = signal<ProjectAssignment | null>(null);
  readonly managerDetachSaving = signal(false);

  readonly filteredManagers = computed(() => {
    if (this.managers().length > 0 || this.managerSearchInput().trim()) {
      return this.managers();
    }
    return this.employees();
  });

  readonly selectedManagersList = computed(() => {
    const empMap = new Map(this.employees().map((e) => [e.employee_id, e]));
    this.managers().forEach((e) => empMap.set(e.employee_id, e));
    const mgrMap = new Map(this.currentManagers().map((m) => [m.employee_id, m]));
    return this.selectedManagerIds().map((id) => {
      const emp = empMap.get(id);
      if (emp) {
        return { employee_id: id, name: emp.name };
      }
      const existingMgr = mgrMap.get(id);
      return { employee_id: id, name: existingMgr?.name ?? id };
    });
  });

  readonly projectStatusOptions: DropdownOption[] = [
    { label: 'Active', value: 'ACTIVE' },
    { label: 'Completed', value: 'COMPLETED' },
    { label: 'On Hold', value: 'ON_HOLD' },
    { label: 'Inactive', value: 'INACTIVE' },
  ];

  readonly filteredWorkTypeSuggestions = computed(() => {
    const query = this.workTypeInput().trim().toLowerCase();
    const chosen = new Set(this.selectedWorkTypes().map((w) => w.toLowerCase()));
    return this.projectService.defaultWorkTypes.filter(
      (item) =>
        !chosen.has(item.toLowerCase()) &&
        (!query || item.toLowerCase().includes(query))
    );
  });

  readonly allocations = computed<AllocationRowView[]>(() => {
    const pid = this.projectId();
    const uiMeta = pid ? this.projectService.getProjectUiMeta(pid) : {};
    const empMap = new Map(this.employees().map((e) => [e.employee_id, e]));

    return this.currentMembers().map((member) => {
      const empInfo = empMap.get(member.employee_id);
      const savedMeta = uiMeta.allocations?.[member.employee_id];
      const palette = this.projectService.getAvatarPalette(
        member.employee_id || member.name
      );
      const assignedDate = member.assigned_at
        ? member.assigned_at.slice(0, 10)
        : this.startDate() || '';

      return {
        employeeId: member.employee_id,
        employeeName: member.name,
        employeeCode: member.employee_code || empInfo?.employee_code || 'EMP',
        initials: this.projectService.getInitials(member.name),
        avatarBg: palette.bg,
        avatarColor: palette.color,
        workType:
          savedMeta?.workType ||
          empInfo?.designation ||
          this.selectedWorkTypes()[0] ||
          'Project Member',
        startDate: savedMeta?.startDate || assignedDate || '—',
        endDate: savedMeta?.endDate ?? this.endDate() ?? '',
        status: member.is_active === false ? 'Inactive' : 'Active',
      };
    });
  });

  readonly paginatedAllocations = computed(() => {
    const start = (this.currentPage() - 1) * this.pageSize();
    return this.allocations().slice(start, start + this.pageSize());
  });

  ngOnInit(): void {
    const id = this.route.snapshot.paramMap.get('id') ?? '';
    const tabParam = this.route.snapshot.queryParamMap.get('tab');
    if (tabParam === 'allocation') {
      this.activeTab.set('allocation');
    }

    if (!id) {
      void this.router.navigateByUrl('/projects');
      return;
    }

    this.projectId.set(id);
    this.loadInitialData(id);
    this.loadManagers(true);
  }

  @HostListener('document:click', ['$event'])
  onDocumentClick(event: MouseEvent): void {
    const target = event.target as HTMLElement | null;
    if (!target) return;
    const managerBox = this.hostEl.nativeElement.querySelector('.manager-multi-field');
    if (managerBox && !managerBox.contains(target)) {
      this.managerMenuOpen.set(false);
    }
  }

  private loadInitialData(id: string): void {
    this.loading.set(true);
    this.errorMessage.set('');

    forkJoin({
      details: this.projectService.getProjectById(id),
      employees: this.projectService.getEmployees('', 1, 100).pipe(catchError(() => of([]))),
    })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: ({ details, employees }) => {
          this.employees.set(employees);
          this.applyProjectDetails(details);
          this.loading.set(false);
        },
        error: (err: Error) => {
          this.loading.set(false);
          this.errorMessage.set(err.message || 'Unable to load project details.');
          this.toast.error(err.message || 'Unable to load project details.');
        },
      });
  }

  private reloadProject(id: string): void {
    this.projectService
      .getProjectById(id)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (details) => this.applyProjectDetails(details),
        error: (err: Error) => this.toast.error(err.message || 'Unable to refresh project.'),
      });
  }

  private applyProjectDetails(details: ProjectDetails): void {
    const proj = details.project;
    const activeManagers = (details.managers ?? []).filter((m) => m.is_active !== false);
    const activeMembers = (details.members ?? []).filter((m) => m.is_active !== false);
    const uiMeta = this.projectService.getProjectUiMeta(proj.id);

    this.currentManagers.set(activeManagers);
    this.currentMembers.set(activeMembers);

    const maxPage = Math.max(1, Math.ceil(activeMembers.length / this.pageSize()));
    if (this.currentPage() > maxPage) {
      this.currentPage.set(maxPage);
    }

    this.projectName.set(proj.project_name);
    this.projectDescription.set(proj.description ?? '');
    this.startDate.set(proj.start_date ?? '');
    this.endDate.set(proj.end_date ?? '');

    const status = (proj.status as ProjectStatus) || 'ACTIVE';
    this.projectStatus.set(status);
    this.initialStatus.set(status);

    const mgrIds = activeManagers.map((m) => m.employee_id);
    this.selectedManagerIds.set([...mgrIds]);
    this.initialManagerIds.set([...mgrIds]);

    this.selectedWorkTypes.set([...(uiMeta.workTypes ?? [])]);
  }

  setTab(tab: 'details' | 'allocation'): void {
    this.activeTab.set(tab);
  }

  openManagerMenu(): void {
    this.managerMenuOpen.set(true);
    if (this.managers().length === 0) {
      this.loadManagers(true);
    }
  }

  toggleManagerMenu(): void {
    this.managerMenuOpen.update((v) => !v);
    if (this.managerMenuOpen() && this.managers().length === 0) {
      this.loadManagers(true);
    }
  }

  onManagerSearchChange(query: string): void {
    this.managerSearchInput.set(query);
    if (this.managerSearchTimer) clearTimeout(this.managerSearchTimer);
    this.managerSearchTimer = setTimeout(() => this.loadManagers(true), 300);
  }

  onManagerOptionsScroll(event: Event): void {
    const element = event.target as HTMLElement;
    if (element.scrollTop + element.clientHeight >= element.scrollHeight - 40) {
      this.loadManagers(false);
    }
  }

  loadMoreManagers(): void { this.loadManagers(false); }

  private loadManagers(reset: boolean): void {
    if (this.managerLoading() && !reset) return;
    const page = reset ? 1 : this.managerPage() + 1;
    if (!reset && page > this.managerTotalPages()) return;
    this.managerLoading.set(true);
    const search = this.managerSearchInput();
    if (reset) {
      this.managerPage.set(0);
      this.managers.set([]);
    }
    this.projectService
      .getEligibleManagers(search, page, 20)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (result) => {
          if (search !== this.managerSearchInput()) {
            this.managerLoading.set(false);
            this.loadManagers(true);
            return;
          }
          this.managers.update((current) => {
            const byId = new Map(current.map((row) => [row.employee_id, row]));
            result.items.forEach((row) => byId.set(row.employee_id, row));
            return [...byId.values()];
          });
          this.managerPage.set(page);
          this.managerTotalPages.set(result.pagination.total_pages);
          this.managerTotal.set(result.pagination.total);
          this.managerLoading.set(false);
        },
        error: () => {
          this.managerLoading.set(false);
        },
      });
  }

  isManagerSelected(employeeId: string): boolean {
    return this.selectedManagerIds().includes(employeeId);
  }

  toggleManagerSelection(employeeId: string): void {
    this.selectedManagerIds.update((list) =>
      list.includes(employeeId)
        ? list.filter((id) => id !== employeeId)
        : [...list, employeeId]
    );
  }

  removeManager(employeeId: string): void {
    const activeManager = this.currentManagers().find((manager) => manager.employee_id === employeeId);
    if (activeManager) {
      this.managerDetachTarget.set(activeManager);
      return;
    }
    this.selectedManagerIds.update((list) => list.filter((id) => id !== employeeId));
  }

  cancelManagerDetach(): void {
    if (!this.managerDetachSaving()) this.managerDetachTarget.set(null);
  }

  confirmManagerDetach(): void {
    const target = this.managerDetachTarget();
    if (!target || this.managerDetachSaving()) return;
    this.managerDetachSaving.set(true);
    this.projectService
      .deactivateProjectManager(this.projectId(), target.employee_id)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (message) => {
          this.managerDetachSaving.set(false);
          this.managerDetachTarget.set(null);
          this.currentManagers.update((items) =>
            items.filter((item) => item.employee_id !== target.employee_id)
          );
          this.selectedManagerIds.update((items) =>
            items.filter((id) => id !== target.employee_id)
          );
          this.initialManagerIds.update((items) =>
            items.filter((id) => id !== target.employee_id)
          );
          this.toast.success(message || `${target.name} detached from project.`);
        },
        error: (err: Error) => {
          this.managerDetachSaving.set(false);
          this.toast.error(err.message || 'Unable to detach project manager.');
        },
      });
  }

  onProjectStatusChange(val: string | number | null): void {
    const nextStatus = (val ? String(val) : 'ACTIVE') as ProjectStatus;
    this.projectStatus.set(nextStatus);
  }

  toggleWorkTypeMenu(): void {
    this.workTypeMenuOpen.update((v) => !v);
  }

  openWorkTypeMenu(): void {
    this.workTypeMenuOpen.set(true);
  }

  closeWorkTypeMenuDelayed(): void {
    setTimeout(() => {
      this.workTypeMenuOpen.set(false);
    }, 150);
  }

  addWorkType(raw?: string): void {
    const value = (raw ?? this.workTypeInput()).trim();
    if (!value) return;
    const exists = this.selectedWorkTypes().some(
      (w) => w.toLowerCase() === value.toLowerCase()
    );
    if (!exists) {
      this.selectedWorkTypes.update((list) => [...list, value]);
    }
    this.workTypeInput.set('');
  }

  onWorkTypeKeydown(event: KeyboardEvent): void {
    if (event.key === 'Enter') {
      event.preventDefault();
      this.addWorkType();
    } else if (event.key === 'Escape') {
      this.workTypeMenuOpen.set(false);
    }
  }

  removeWorkType(item: string): void {
    this.selectedWorkTypes.update((list) => list.filter((w) => w !== item));
  }

  updateProject(): void {
    if (this.saving()) return;
    this.submitted.set(true);
    this.errorMessage.set('');

    const id = this.projectId();
    const name = this.projectName().trim();
    const description = this.projectDescription().trim();
    const selectedMgrs = this.selectedManagerIds();
    const startDate = this.startDate().trim();
    const endDate = this.endDate().trim();

    if (!name || !description || selectedMgrs.length === 0 || !startDate) {
      this.errorMessage.set('Please fill all mandatory fields marked with *.');
      return;
    }

    if (endDate && endDate < startDate) {
      this.errorMessage.set('End date cannot be earlier than Start date.');
      return;
    }

    this.saving.set(true);
    const ops: Observable<unknown>[] = [
      this.projectService.updateProject(id, {
        project_name: name,
        description,
        start_date: startDate,
        end_date: endDate || null,
      }),
    ];

    if (this.projectStatus() !== this.initialStatus()) {
      ops.push(
        this.projectService.updateProjectStatus(id, {
          status: this.projectStatus(),
        })
      );
    }

    const initialSet = new Set(this.initialManagerIds());
    const selectedSet = new Set(selectedMgrs);
    const toAdd = selectedMgrs.filter((mgrId) => !initialSet.has(mgrId));
    const toRemove = this.initialManagerIds().filter((mgrId) => !selectedSet.has(mgrId));

    for (const mgrId of toRemove) {
      ops.push(
        this.projectService
          .deactivateProjectManager(id, mgrId)
          .pipe(catchError(() => of(undefined)))
      );
    }

    if (toAdd.length > 0) {
      ops.push(
        this.projectService.addProjectManagers(id, {
          manager_employee_ids: toAdd,
        })
      );
    }

    forkJoin(ops)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: () => {
          this.saving.set(false);
          this.projectService.saveProjectWorkTypes(id, this.selectedWorkTypes());
          this.toast.success('Project updated successfully.');
          void this.router.navigateByUrl('/projects');
        },
        error: (err: Error) => {
          this.saving.set(false);
          this.errorMessage.set(err.message || 'Failed to update project.');
          this.toast.error(err.message || 'Failed to update project.');
        },
      });
  }

  onPageChange(page: number): void {
    this.currentPage.set(page);
  }

  openAddAllocationModal(): void {
    this.assignModalOpen.set(true);
  }

  onAllocationAssigned(): void {
    this.assignModalOpen.set(false);
    this.reloadProject(this.projectId());
  }

  confirmDeleteAllocation(item: AllocationRowView): void {
    this.deleteTarget.set(item);
    this.deleteReason.set('');
    this.deleteError.set('');
  }

  cancelDeleteAllocation(): void {
    if (!this.deleteSaving()) {
      this.deleteTarget.set(null);
      this.deleteError.set('');
    }
  }

  executeDeleteAllocation(): void {
    const target = this.deleteTarget();
    if (!target || this.deleteSaving()) return;

    const pid = this.projectId();
    this.deleteSaving.set(true);
    this.deleteError.set('');

    this.projectService
      .releaseProjectMember(pid, target.employeeId, this.deleteReason())
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (message) => {
          this.deleteSaving.set(false);
          this.deleteTarget.set(null);
          this.currentMembers.update((list) =>
            list.filter((m) => m.employee_id !== target.employeeId)
          );
          const remaining = this.currentMembers().length;
          const maxPage = Math.max(1, Math.ceil(remaining / this.pageSize()));
          if (this.currentPage() > maxPage) {
            this.currentPage.set(maxPage);
          }
          this.toast.success(message || `${target.employeeName} released from project.`);
          this.reloadProject(pid);
        },
        error: (err: Error) => {
          this.deleteSaving.set(false);
          const msg = err.message || 'Failed to remove employee allocation.';
          this.deleteError.set(msg);
          this.toast.error(msg);
        },
      });
  }
}
