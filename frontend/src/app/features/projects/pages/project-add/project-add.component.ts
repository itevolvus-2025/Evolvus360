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
  readonly managers = signal<EmployeeOption[]>([]);
  readonly members = signal<EmployeeOption[]>([]);
  readonly selectedMemberIds = signal<string[]>([]);
  readonly memberSearchInput = signal('');
  readonly memberMenuOpen = signal(false);
  readonly memberPage = signal(0);
  readonly memberTotalPages = signal(1);
  readonly memberTotal = signal(0);
  readonly memberLoading = signal(false);
  private memberSearchTimer: ReturnType<typeof setTimeout> | null = null;
  readonly managerPage = signal(0);
  readonly managerTotalPages = signal(1);
  readonly managerTotal = signal(0);
  readonly managerLoading = signal(false);
  readonly managerSearchTimer = signal<ReturnType<typeof setTimeout> | null>(null);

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
    return this.managers();
  });

  readonly selectedManagersList = computed(() => {
    const map = new Map(this.employees().map((e) => [e.employee_id, e]));
    this.managers().forEach((employee) => map.set(employee.employee_id, employee));
    return this.selectedManagerIds()
      .map((id) => map.get(id))
      .filter((e): e is EmployeeOption => !!e);
  });
  readonly selectedMembersList = computed(() => {
    const map = new Map(this.employees().map((employee) => [employee.employee_id, employee]));
    this.members().forEach((employee) => map.set(employee.employee_id, employee));
    return this.selectedMemberIds().map((id) => map.get(id)).filter((employee): employee is EmployeeOption => !!employee);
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
    this.loadManagers(true);
    this.loadMembers(true);
  }

  @HostListener('document:click', ['$event'])
  onDocumentClick(event: MouseEvent): void {
    const target = event.target as HTMLElement | null;
    if (!target) return;
    const pickerBoxes = this.hostEl.nativeElement.querySelectorAll('.manager-multi-field');
    if (![...pickerBoxes].some((box) => box.contains(target))) {
      this.managerMenuOpen.set(false);
      this.memberMenuOpen.set(false);
    }
  }

  openManagerMenu(): void {
    this.managerMenuOpen.set(true);
  }

  onManagerSearchChange(query: string): void {
    this.managerSearchInput.set(query);
    const timer = this.managerSearchTimer();
    if (timer) clearTimeout(timer);
    this.managerSearchTimer.set(setTimeout(() => this.loadManagers(true), 300));
  }

  onManagerOptionsScroll(event: Event): void {
    const element = event.target as HTMLElement;
    if (element.scrollTop + element.clientHeight >= element.scrollHeight - 40) this.loadManagers(false);
  }

  loadMoreManagers(): void { this.loadManagers(false); }

  private loadManagers(reset: boolean): void {
    if (this.managerLoading()) return;
    const page = reset ? 1 : this.managerPage() + 1;
    if (!reset && page > this.managerTotalPages()) return;
    this.managerLoading.set(true);
    const search = this.managerSearchInput();
    if (reset) {
      this.managerPage.set(0);
      this.managers.set([]);
    }
    this.projectService.getEligibleManagers(search, page, 20)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (result) => {
          if (search !== this.managerSearchInput()) {
            this.managerLoading.set(false);
            this.loadManagers(true);
            return;
          }
          this.employees.update((current) => {
            const byId = new Map(current.map((row) => [row.employee_id, row]));
            result.items.forEach((row) => byId.set(row.employee_id, row));
            return [...byId.values()];
          });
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
        error: (err: Error) => {
          this.managerLoading.set(false);
          this.errorMessage.set(err.message || 'Unable to load eligible project managers.');
        },
      });
  }

  onMemberSearchChange(query: string): void {
    this.memberSearchInput.set(query);
    if (this.memberSearchTimer) clearTimeout(this.memberSearchTimer);
    this.memberSearchTimer = setTimeout(() => this.loadMembers(true), 300);
  }

  onMemberOptionsScroll(event: Event): void {
    const element = event.target as HTMLElement;
    if (element.scrollTop + element.clientHeight >= element.scrollHeight - 40) this.loadMembers(false);
  }

  loadMoreMembers(): void { this.loadMembers(false); }

  private loadMembers(reset: boolean): void {
    if (this.memberLoading()) return;
    const page = reset ? 1 : this.memberPage() + 1;
    if (!reset && page > this.memberTotalPages()) return;
    this.memberLoading.set(true);
    const search = this.memberSearchInput();
    if (reset) { this.memberPage.set(0); this.members.set([]); }
    this.projectService.getEligibleMembers(search, page, 20)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (result) => {
          if (search !== this.memberSearchInput()) {
            this.memberLoading.set(false);
            this.loadMembers(true);
            return;
          }
          this.employees.update((current) => {
            const byId = new Map(current.map((row) => [row.employee_id, row]));
            result.items.forEach((row) => byId.set(row.employee_id, row));
            return [...byId.values()];
          });
          this.members.update((current) => {
            const byId = new Map((reset ? [] : current).map((row) => [row.employee_id, row]));
            result.items.forEach((row) => byId.set(row.employee_id, row));
            return [...byId.values()];
          });
          this.memberPage.set(page);
          this.memberTotalPages.set(result.pagination.total_pages);
          this.memberTotal.set(result.pagination.total);
          this.memberLoading.set(false);
        },
        error: (error: Error) => { this.memberLoading.set(false); this.errorMessage.set(error.message || 'Unable to load eligible project members.'); },
      });
  }

  toggleMemberSelection(employeeId: string): void {
    this.selectedMemberIds.update((ids) => ids.includes(employeeId) ? ids.filter((id) => id !== employeeId) : [...ids, employeeId]);
  }

  isMemberSelected(employeeId: string): boolean { return this.selectedMemberIds().includes(employeeId); }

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
        employee_ids: this.selectedMemberIds(),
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
