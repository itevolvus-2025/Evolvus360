import { CommonModule } from '@angular/common';
import {
  Component,
  DestroyRef,
  ElementRef,
  HostListener,
  computed,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';

import { ApiRequestError } from '../../../../core/services/api.service';
import { NotificationService } from '../../../../core/services/notification.service';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import {
  EmployeeOption,
  ProjectManagementService,
} from '../../data-access/project-management.service';

@Component({
  selector: 'app-project-add',
  standalone: true,
  imports: [CommonModule, FormsModule, IconComponent],
  templateUrl: './project-add.component.html',
  styleUrl: './project-add.component.scss',
})
export class ProjectAddComponent {
  private readonly projectService = inject(ProjectManagementService);
  private readonly router = inject(Router);
  private readonly toast = inject(NotificationService);
  private readonly destroyRef = inject(DestroyRef);
  private readonly hostEl = inject(ElementRef<HTMLElement>);

  readonly employees = signal<EmployeeOption[]>([]);

  readonly projectName = signal('');
  readonly projectDescription = signal('');
  readonly selectedManagerIds = signal<string[]>([]);
  readonly managerSearchInput = signal('');
  readonly managerMenuOpen = signal(false);

  readonly selectedWorkTypes = signal<string[]>([]);
  readonly workTypeInput = signal('');
  readonly workTypeMenuOpen = signal(false);
  readonly startDate = signal('');
  readonly endDate = signal('');

  readonly submitted = signal(false);
  readonly saving = signal(false);
  readonly errorMessage = signal('');

  readonly filteredManagers = computed(() => {
    const query = this.managerSearchInput().trim().toLowerCase();
    return this.employees().filter(
      (emp) =>
        !query ||
        emp.name.toLowerCase().includes(query) ||
        emp.employee_code.toLowerCase().includes(query) ||
        (emp.designation ?? '').toLowerCase().includes(query)
    );
  });

  readonly selectedManagersList = computed(() => {
    const map = new Map(this.employees().map((e) => [e.employee_id, e]));
    return this.selectedManagerIds()
      .map((id) => map.get(id))
      .filter((e): e is EmployeeOption => !!e);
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

  @HostListener('document:click', ['$event'])
  onDocumentClick(event: MouseEvent): void {
    const target = event.target as HTMLElement | null;
    if (!target) return;
    const managerBox = this.hostEl.nativeElement.querySelector('.manager-multi-field');
    if (managerBox && !managerBox.contains(target)) {
      this.managerMenuOpen.set(false);
    }
  }

  openManagerMenu(): void {
    this.managerMenuOpen.set(true);
  }

  toggleManagerMenu(): void {
    this.managerMenuOpen.update((v) => !v);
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
    this.selectedManagerIds.update((list) => list.filter((id) => id !== employeeId));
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
    const managerIds = this.selectedManagerIds();
    const startDate = this.startDate().trim();
    const endDate = this.endDate().trim();

    if (!name || !description || managerIds.length === 0 || !startDate) {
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
        manager_employee_ids: managerIds,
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
