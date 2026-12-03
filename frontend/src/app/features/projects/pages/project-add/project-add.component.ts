import { CommonModule } from '@angular/common';
import { Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';

import { ApiRequestError } from '../../../../core/services/api.service';
import { NotificationService } from '../../../../core/services/notification.service';
import { DropdownComponent, DropdownOption } from '../../../../shared/ui/dropdown/dropdown.component';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import {
  EmployeeOption,
  ProjectManagementService,
} from '../../data-access/project-management.service';

@Component({
  selector: 'app-project-add',
  standalone: true,
  imports: [CommonModule, FormsModule, DropdownComponent, IconComponent],
  templateUrl: './project-add.component.html',
  styleUrl: './project-add.component.scss',
})
export class ProjectAddComponent {
  private readonly projectService = inject(ProjectManagementService);
  private readonly router = inject(Router);
  private readonly toast = inject(NotificationService);
  private readonly destroyRef = inject(DestroyRef);

  readonly employees = signal<EmployeeOption[]>([]);

  readonly projectName = signal('');
  readonly projectDescription = signal('');
  readonly projectManager = signal('');
  readonly selectedWorkTypes = signal<string[]>([]);
  readonly workTypeInput = signal('');
  readonly workTypeMenuOpen = signal(false);
  readonly startDate = signal('');
  readonly endDate = signal('');

  readonly submitted = signal(false);
  readonly saving = signal(false);
  readonly errorMessage = signal('');

  readonly managerOptions = computed<DropdownOption[]>(() =>
    this.employees().map((emp) => ({
      label: emp.employee_code ? `${emp.name} (${emp.employee_code})` : emp.name,
      value: emp.employee_id,
    }))
  );

  readonly filteredWorkTypeSuggestions = computed(() => {
    const query = this.workTypeInput().trim().toLowerCase();
    const chosen = new Set(this.selectedWorkTypes().map((w) => w.toLowerCase()));
    return this.projectService.defaultWorkTypes.filter(
      (item) =>
        !chosen.has(item.toLowerCase()) &&
        (!query || item.toLowerCase().includes(query))
    );
  });

  constructor() {
    this.projectService
      .getEmployees('', 1, 100)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (rows) => this.employees.set(rows),
        error: (err: Error) => {
          this.errorMessage.set(err.message || 'Unable to load employees.');
        },
      });
  }

  onManagerChange(val: string | number | null): void {
    this.projectManager.set(val ? String(val) : '');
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

  submitProject(): void {
    if (this.saving()) return;
    this.submitted.set(true);
    this.errorMessage.set('');

    const name = this.projectName().trim();
    const description = this.projectDescription().trim();
    const managerId = this.projectManager().trim();
    const startDate = this.startDate().trim();
    const endDate = this.endDate().trim();

    if (!name || !description || !managerId || !startDate) {
      this.errorMessage.set('Please fill all mandatory fields marked with *.');
      return;
    }

    if (endDate && endDate < startDate) {
      this.errorMessage.set('End date cannot be earlier than Start date.');
      return;
    }

    this.saving.set(true);
    this.projectService
      .createProject({
        project_name: name,
        description,
        start_date: startDate,
        end_date: endDate || null,
        manager_employee_ids: [managerId],
        employee_ids: [],
      })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (created) => {
          this.saving.set(false);
          if (this.selectedWorkTypes().length > 0) {
            this.projectService.saveProjectWorkTypes(
              created.id,
              this.selectedWorkTypes()
            );
          }
          this.toast.success('Project created successfully.');
          void this.router.navigateByUrl('/projects');
        },
        error: (err: Error) => {
          this.saving.set(false);
          if (err instanceof ApiRequestError && Object.keys(err.fieldErrors).length > 0) {
            const firstErr = Object.entries(err.fieldErrors)
              .map(([k, v]) => `${k}: ${v}`)
              .join(' | ');
            this.errorMessage.set(firstErr);
          } else {
            this.errorMessage.set(err.message || 'Failed to create project.');
          }
          this.toast.error(err.message || 'Failed to create project.');
        },
      });
  }
}
