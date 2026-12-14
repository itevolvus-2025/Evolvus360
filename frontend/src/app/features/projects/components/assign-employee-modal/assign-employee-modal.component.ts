import { CommonModule } from '@angular/common';
import {
  Component,
  DestroyRef,
  OnInit,
  inject,
  input,
  output,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { Subject, debounceTime, distinctUntilChanged } from 'rxjs';

import { NotificationService } from '../../../../core/services/notification.service';
import { ButtonComponent } from '../../../../shared/ui/button/button.component';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import {
  EmployeeConflict,
  EmployeeOption,
  ProjectManagementService,
} from '../../data-access/project-management.service';

@Component({
  selector: 'app-assign-employee-modal',
  standalone: true,
  imports: [CommonModule, ButtonComponent, IconComponent],
  templateUrl: './assign-employee-modal.component.html',
  styleUrl: './assign-employee-modal.component.scss',
})
export class AssignEmployeeModalComponent implements OnInit {
  private readonly projectService = inject(ProjectManagementService);
  private readonly toast = inject(NotificationService);
  private readonly destroyRef = inject(DestroyRef);

  readonly projectId = input.required<string>();
  readonly projectName = input<string>('');
  readonly assignedEmployeeIds = input<string[]>([]);

  readonly closed = output<void>();
  readonly assigned = output<void>();

  private readonly employeeSearchInput$ = new Subject<string>();

  readonly employees = signal<EmployeeOption[]>([]);
  readonly employeePage = signal(0);
  readonly employeeTotalPages = signal(1);
  readonly employeeTotal = signal(0);
  readonly employeeOptionsLoading = signal(false);

  readonly employeeSearchQuery = signal('');
  readonly selectedEmployeeIds = signal<string[]>([]);
  readonly assignSaving = signal(false);
  readonly assignError = signal('');
  readonly assignConflicts = signal<EmployeeConflict[]>([]);

  ngOnInit(): void {
    this.employeeSearchInput$
      .pipe(debounceTime(300), distinctUntilChanged(), takeUntilDestroyed(this.destroyRef))
      .subscribe((query) => {
        this.loadEmployees(query, true);
      });

    this.loadEmployees('', true);
  }

  loadEmployees(search = '', reset = false): void {
    if (this.employeeOptionsLoading() && !reset) return;
    const page = reset ? 1 : this.employeePage() + 1;
    if (!reset && page > this.employeeTotalPages()) return;

    this.employeeOptionsLoading.set(true);
    const requestedSearch = search;

    this.projectService
      .getEligibleMembers(search, page, 20)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (result) => {
          if (requestedSearch !== this.employeeSearchQuery()) {
            this.employeeOptionsLoading.set(false);
            this.loadEmployees(this.employeeSearchQuery(), true);
            return;
          }
          this.employees.update((current) => {
            const byId = new Map((reset ? [] : current).map((row) => [row.employee_id, row]));
            result.items.forEach((row) => byId.set(row.employee_id, row));
            return [...byId.values()];
          });
          this.employeePage.set(page);
          this.employeeTotalPages.set(result.pagination.total_pages);
          this.employeeTotal.set(result.pagination.total);
          this.employeeOptionsLoading.set(false);
        },
        error: () => {
          this.employeeOptionsLoading.set(false);
        },
      });
  }

  onEmployeeSearchInput(query: string): void {
    this.employeeSearchQuery.set(query);
    this.employeeSearchInput$.next(query);
  }

  onEmployeeOptionsScroll(event: Event): void {
    const element = event.target as HTMLElement;
    if (element.scrollTop + element.clientHeight >= element.scrollHeight - 48) {
      this.loadEmployees(this.employeeSearchQuery());
    }
  }

  loadMoreEmployees(): void { this.loadEmployees(this.employeeSearchQuery()); }

  isAlreadyMember(employeeId: string): boolean {
    return this.assignedEmployeeIds().includes(employeeId);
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

  close(): void {
    if (!this.assignSaving()) {
      this.closed.emit();
    }
  }

  confirmAssignEmployees(): void {
    const pid = this.projectId();
    const ids = this.selectedEmployeeIds();
    if (!pid || this.assignSaving()) return;
    if (ids.length === 0) {
      this.assignError.set('Please select at least one employee to assign.');
      return;
    }

    this.assignSaving.set(true);
    this.assignError.set('');
    this.assignConflicts.set([]);

    this.projectService
      .assignProjectMembers(pid, { employee_ids: ids })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: () => {
          this.assignSaving.set(false);
          this.toast.success('Employee(s) assigned to project successfully.');
          this.assigned.emit();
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
