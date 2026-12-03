import { CommonModule } from '@angular/common';
import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router } from '@angular/router';

import { ButtonComponent } from '../../../../shared/ui/button/button.component';
import { DataTableComponent } from '../../../../shared/ui/data-table/data-table.component';
import { DropdownComponent, DropdownOption } from '../../../../shared/ui/dropdown/dropdown.component';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import {
  AllocationStatus,
  ProjectAllocationItem,
  ProjectManagementService,
} from '../../data-access/project-management.service';

@Component({
  selector: 'app-project-edit',
  standalone: true,
  imports: [CommonModule, FormsModule, ButtonComponent, DataTableComponent, DropdownComponent, IconComponent],
  templateUrl: './project-edit.component.html',
  styleUrl: './project-edit.component.scss',
})
export class ProjectEditComponent implements OnInit {
  private readonly projectService = inject(ProjectManagementService);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);

  readonly activeTab = signal<'details' | 'allocation'>('details');
  readonly projectId = signal('');

  // Project Details state
  readonly projectName = signal('');
  readonly projectDescription = signal('');
  readonly projectManager = signal('');
  readonly selectedWorkTypes = signal<string[]>([]);
  readonly workTypeInput = signal('');
  readonly workTypeMenuOpen = signal(false);
  readonly startDate = signal('');
  readonly endDate = signal('');
  readonly submitted = signal(false);
  readonly errorMessage = signal('');

  // Employee Allocation table state
  readonly currentPage = signal(1);
  readonly pageSize = 5;

  // Add/Edit Allocation Modal state
  readonly allocationModalOpen = signal(false);
  readonly editingAllocationId = signal<string | null>(null);
  readonly modalEmployeeId = signal<string>('');
  readonly modalWorkType = signal<string>('');
  readonly modalStartDate = signal<string>('');
  readonly modalEndDate = signal<string>('');
  readonly modalStatus = signal<AllocationStatus>('Active');
  readonly modalError = signal<string>('');

  // Delete Allocation confirmation modal
  readonly deleteTarget = signal<ProjectAllocationItem | null>(null);

  readonly currentProject = computed(() =>
    this.projectService.getProjectById(this.projectId())
  );

  readonly allocations = computed(
    () => this.currentProject()?.allocations ?? []
  );

  readonly paginatedAllocations = computed(() => {
    const start = (this.currentPage() - 1) * this.pageSize;
    return this.allocations().slice(start, start + this.pageSize);
  });

  readonly managerOptions: DropdownOption[] = this.projectService.managerDirectory.map(
    (name) => ({ label: name, value: name })
  );

  readonly employeeOptions: DropdownOption[] = this.projectService.employeeDirectory.map(
    (emp) => ({ label: `${emp.name} (${emp.employeeCode})`, value: emp.id })
  );

  readonly statusOptions: DropdownOption[] = [
    { label: 'Active', value: 'Active' },
    { label: 'Inactive', value: 'Inactive' },
  ];

  readonly workTypeDropdownOptions = computed<DropdownOption[]>(() => {
    const combined = Array.from(
      new Set([
        ...this.selectedWorkTypes(),
        ...this.projectService.defaultWorkTypes,
      ])
    );
    return combined.map((item) => ({ label: item, value: item }));
  });

  readonly filteredWorkTypeSuggestions = computed(() => {
    const query = this.workTypeInput().trim().toLowerCase();
    const chosen = new Set(this.selectedWorkTypes().map((w) => w.toLowerCase()));
    return this.projectService.defaultWorkTypes.filter(
      (item) =>
        !chosen.has(item.toLowerCase()) &&
        (!query || item.toLowerCase().includes(query))
    );
  });

  ngOnInit(): void {
    const id = this.route.snapshot.paramMap.get('id') ?? '';
    const tabParam = this.route.snapshot.queryParamMap.get('tab');
    if (tabParam === 'allocation') {
      this.activeTab.set('allocation');
    }

    const project = this.projectService.getProjectById(id);
    if (!project) {
      void this.router.navigateByUrl('/projects');
      return;
    }

    this.projectId.set(project.id);
    this.projectName.set(project.name);
    this.projectDescription.set(project.description);
    this.projectManager.set(project.managers[0] ?? '');
    this.selectedWorkTypes.set([...project.workTypes]);
    this.startDate.set(project.startDate);
    this.endDate.set(project.endDate);
  }

  setTab(tab: 'details' | 'allocation'): void {
    this.activeTab.set(tab);
  }

  onManagerChange(val: string | number | null): void {
    this.projectManager.set(val ? String(val) : '');
  }

  onModalEmployeeChange(val: string | number | null): void {
    this.modalEmployeeId.set(val ? String(val) : '');
  }

  onModalWorkTypeChange(val: string | number | null): void {
    this.modalWorkType.set(val ? String(val) : '');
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
    this.submitted.set(true);
    this.errorMessage.set('');

    const name = this.projectName().trim();
    const description = this.projectDescription().trim();
    const manager = this.projectManager().trim();
    const startDate = this.startDate().trim();
    const endDate = this.endDate().trim();

    if (!name || !description || !manager || !startDate) {
      this.errorMessage.set('Please fill all mandatory fields marked with *.');
      return;
    }

    if (endDate && endDate < startDate) {
      this.errorMessage.set('End date cannot be earlier than Start date.');
      return;
    }

    this.projectService.updateProjectDetails(this.projectId(), {
      name,
      description,
      manager,
      workTypes: this.selectedWorkTypes(),
      startDate,
      endDate,
    });

    void this.router.navigateByUrl('/projects');
  }

  onPageChange(page: number): void {
    this.currentPage.set(page);
  }

  openAddAllocationModal(): void {
    const firstEmp = this.projectService.employeeDirectory[0];
    const defaultWt =
      this.selectedWorkTypes()[0] ?? this.projectService.defaultWorkTypes[0] ?? 'Full-Stack Dev';
    this.editingAllocationId.set(null);
    this.modalEmployeeId.set(firstEmp?.id ?? '');
    this.modalWorkType.set(defaultWt);
    this.modalStartDate.set(this.startDate() || '2026-08-01');
    this.modalEndDate.set(this.endDate() || '');
    this.modalStatus.set('Active');
    this.modalError.set('');
    this.allocationModalOpen.set(true);
  }

  openEditAllocationModal(item: ProjectAllocationItem): void {
    this.editingAllocationId.set(item.id);
    const matchingEmp = this.projectService.employeeDirectory.find(
      (e) => e.id === item.employeeId || e.employeeCode === item.employeeCode
    );
    this.modalEmployeeId.set(matchingEmp?.id ?? item.employeeId);
    this.modalWorkType.set(item.workType);
    this.modalStartDate.set(item.startDate);
    this.modalEndDate.set(item.endDate);
    this.modalStatus.set(item.status);
    this.modalError.set('');
    this.allocationModalOpen.set(true);
  }

  closeAllocationModal(): void {
    this.allocationModalOpen.set(false);
    this.modalError.set('');
  }

  saveAllocationModal(): void {
    const empId = this.modalEmployeeId();
    const workType = this.modalWorkType().trim();
    const startDate = this.modalStartDate().trim();
    const endDate = this.modalEndDate().trim();

    if (!empId || !workType || !startDate) {
      this.modalError.set('Employee, Work Type, and Start Date are required.');
      return;
    }
    if (endDate && endDate < startDate) {
      this.modalError.set('End Date cannot be earlier than Start Date.');
      return;
    }

    const existingItem = this.editingAllocationId()
      ? this.allocations().find((a) => a.id === this.editingAllocationId())
      : undefined;
    const directoryEmp = this.projectService.employeeDirectory.find(
      (e) => e.id === empId
    );

    const employeeName = directoryEmp?.name ?? existingItem?.employeeName ?? 'Employee';
    const employeeCode = directoryEmp?.employeeCode ?? existingItem?.employeeCode ?? 'EMP-000';
    const initials = directoryEmp?.initials ?? existingItem?.initials ?? 'EM';
    const avatarBg = directoryEmp?.avatarBg ?? existingItem?.avatarBg ?? '#E0E7FF';
    const avatarColor = directoryEmp?.avatarColor ?? existingItem?.avatarColor ?? '#1D4ED8';

    this.projectService.saveAllocation(this.projectId(), {
      id: this.editingAllocationId() ?? undefined,
      employeeId: directoryEmp?.id ?? existingItem?.employeeId ?? empId,
      employeeName,
      employeeCode,
      initials,
      avatarBg,
      avatarColor,
      workType,
      startDate,
      endDate,
      status: this.modalStatus(),
    });

    this.closeAllocationModal();
  }

  confirmDeleteAllocation(item: ProjectAllocationItem): void {
    this.deleteTarget.set(item);
  }

  cancelDeleteAllocation(): void {
    this.deleteTarget.set(null);
  }

  executeDeleteAllocation(): void {
    const target = this.deleteTarget();
    if (!target) return;
    this.projectService.removeAllocation(this.projectId(), target.id);
    this.deleteTarget.set(null);
    const totalPages = Math.max(1, Math.ceil(this.allocations().length / this.pageSize));
    if (this.currentPage() > totalPages) {
      this.currentPage.set(totalPages);
    }
  }

  getWorkTypeBadgeClass(workType: string): string {
    const key = workType.toLowerCase();
    if (key.includes('design') || key.includes('ui')) return 'wt-purple';
    if (key.includes('backend') || key.includes('lead')) return 'wt-green';
    if (key.includes('qa') || key.includes('test')) return 'wt-amber';
    if (key.includes('devops') || key.includes('cloud')) return 'wt-cyan';
    return 'wt-slate';
  }
}
