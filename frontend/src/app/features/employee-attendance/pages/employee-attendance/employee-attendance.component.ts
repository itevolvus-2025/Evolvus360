import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  OnInit,
  ViewChild,
  computed,
  inject,
  signal,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import { ButtonComponent } from '../../../../shared/ui/button/button.component';
import { DataTableComponent } from '../../../../shared/ui/data-table';
import { NotificationService } from '../../../../core/services/notification.service';
import {
  BiometricMappingService,
  MappingEmployee,
  MappingRow,
} from '../../data-access/biometric-mapping.service';
import { EmployeeAttendanceService } from '../../data-access/employee-attendance.service';

export interface WeekDayHeader {
  index: number;
  label: string;
  isoDate: string;
}

@Component({
  selector: 'app-employee-attendance',
  standalone: true,
  imports: [CommonModule, IconComponent, ButtonComponent, DataTableComponent],
  templateUrl: './employee-attendance.component.html',
  styleUrl: './employee-attendance.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class EmployeeAttendanceComponent implements OnInit {
  private readonly attendanceService = inject(EmployeeAttendanceService);
  private readonly notification = inject(NotificationService);
  private readonly mappingApi = inject(BiometricMappingService);

  readonly importStep = signal(1);
  readonly mappingRows = signal<MappingRow[]>([]);
  readonly employeeOptions = signal<MappingEmployee[]>([]);
  readonly mappingSearch = signal('');
  readonly mappingReason = signal('');
  readonly importBusy = signal(false);
  readonly importError = signal('');
  readonly previewRowCount = signal(0);
  readonly autoMappedCount = signal(0);
  readonly importedAttendanceCount = signal(0);
  readonly skippedInactiveCount = signal(0);
  readonly importedDates = signal<string[]>([]);
  private pendingUploadedFile: File | null = null;

  readonly mappingCounts = computed(() =>
    this.mappingRows().reduce((counts, row) => {
      counts[row.status] = (counts[row.status] || 0) + 1;
      return counts;
    }, {} as Record<string, number>)
  );

  @ViewChild('excelInput') excelInput?: ElementRef<HTMLInputElement>;

  readonly searchQuery = signal('');
  readonly currentPage = signal(1);
  readonly pageSize = 10;
  readonly isLoading = signal(false);
  readonly loadError = signal('');
  readonly records = signal<ReturnType<EmployeeAttendanceService['toRows']>>([]);

  readonly weekStart = signal<Date>(this.currentMonday());

  ngOnInit(): void {
    this.loadWeek();
  }

  private currentMonday(): Date {
    const now = new Date();
    return this.mondayForDate(now);
  }

  private mondayForDate(d: Date): Date {
    const monday = new Date(d.getFullYear(), d.getMonth(), d.getDate());
    monday.setDate(monday.getDate() - ((monday.getDay() + 6) % 7));
    return monday;
  }

  loadWeek(): void {
    const start = this.weekStart();
    const date = `${start.getFullYear()}-${String(start.getMonth() + 1).padStart(2, '0')}-${String(start.getDate()).padStart(2, '0')}`;
    this.isLoading.set(true);
    this.loadError.set('');
    this.attendanceService.loadWeek(date).subscribe({
      next: (response) => {
        this.records.set(this.attendanceService.toRows(response.data));
        this.currentPage.set(1);
        this.isLoading.set(false);
      },
      error: (error) => {
        this.records.set([]);
        this.loadError.set(error.message || 'Could not load attendance.');
        this.isLoading.set(false);
      },
    });
  }

  readonly weekDayHeaders = computed<WeekDayHeader[]>(() => {
    const start = this.weekStart();
    const dayNames = ['MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT', 'SUN'];
    return dayNames.map((name, idx) => {
      const d = new Date(start);
      d.setDate(start.getDate() + idx);
      const dayNum = String(d.getDate()).padStart(2, '0');
      const iso = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${dayNum}`;
      return {
        index: idx,
        label: `${name} ${dayNum}`,
        isoDate: iso,
      };
    });
  });

  readonly weekRangeLabel = computed(() => {
    const start = this.weekStart();
    const end = new Date(start);
    end.setDate(start.getDate() + 6);
    return `${this.formatWeekDate(start)} - ${this.formatWeekDate(end)}`;
  });

  readonly filteredRecords = computed(() => {
    const query = this.searchQuery().trim().toLowerCase();
    const all = this.records();
    if (!query) return all;
    return all.filter((emp) =>
      `${emp.name} ${emp.code} ${emp.biometricCode ?? ''} ${emp.role}`
        .toLowerCase()
        .includes(query)
    );
  });

  readonly paginatedRecords = computed(() => {
    const start = (this.currentPage() - 1) * this.pageSize;
    return this.filteredRecords().slice(start, start + this.pageSize);
  });

  readonly totalEmployeesCount = computed(() => this.records().length);
  readonly presentTodayCount = computed(
    () =>
      this.records().filter(
        (e) =>
          e.days[this.todayIndex()] === 'Present' ||
          e.days[this.todayIndex()] === 'Late'
      ).length
  );
  readonly todayIndex = computed(() => {
    const today = new Date();
    const start = this.weekStart();
    const index = Math.round(
      (new Date(today.getFullYear(), today.getMonth(), today.getDate()).getTime() -
        start.getTime()) /
        86400000
    );
    return index >= 0 && index < 7 ? index : -1;
  });
  readonly onLeaveOrAbsentCount = computed(
    () =>
      this.records().filter((e) =>
        e.days.some((d) => d === 'Absent' || d === 'Leave')
      ).length
  );

  shiftWeek(deltaWeeks: number): void {
    this.weekStart.update((curr) => {
      const next = new Date(curr);
      next.setDate(curr.getDate() + deltaWeeks * 7);
      return next;
    });
    this.loadWeek();
  }

  onSearchChange(val: string): void {
    this.searchQuery.set(val);
    this.currentPage.set(1);
  }

  triggerExcelUpload(): void {
    this.excelInput?.nativeElement?.click();
  }

  dismissImportBanner(): void {
    this.importStep.set(1);
    this.importError.set('');
    this.pendingUploadedFile = null;
  }

  onExcelSelected(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    if (!file) return;

    const ext = file.name.split('.').pop()?.toLowerCase() || '';
    if (ext !== 'xlsx') {
      this.notification.show(
        'Please upload an .xlsx file with Employee Code and Employee Name columns.',
        'error'
      );
      input.value = '';
      return;
    }

    this.pendingUploadedFile = file;
    this.importStep.set(2);
    this.importBusy.set(true);
    this.importError.set('');
    this.mappingApi.preview(file).subscribe({
      next: (response) => {
        const data = response.data;
        this.mappingRows.set(data.employees);
        this.previewRowCount.set(data.row_count);
        this.autoMappedCount.set(data.auto_mapped_count);
        this.importedAttendanceCount.set(data.imported_attendance_count ?? 0);
        this.skippedInactiveCount.set(data.skipped_inactive ?? 0);
        this.importedDates.set(data.imported_dates ?? []);

        const allResolved =
          data.employees.length > 0 &&
          data.employees.every((row) => row.status === 'MAPPED');
        this.importStep.set(allResolved ? 4 : 3);
        this.importBusy.set(false);

        if (data.auto_mapped_count || data.imported_attendance_count) {
          const parts: string[] = [];
          if (data.auto_mapped_count) {
            parts.push(`${data.auto_mapped_count} active employee code(s) mapped`);
          }
          if (data.imported_attendance_count) {
            parts.push(`${data.imported_attendance_count} attendance record(s) saved`);
          }
          this.notification.show(parts.join(' and ') + '.', 'success');
        }

        if (data.imported_dates && data.imported_dates.length > 0) {
          const latestIso = data.imported_dates[data.imported_dates.length - 1];
          this.weekStart.set(this.mondayForDate(new Date(`${latestIso}T00:00:00`)));
        }
        this.loadWeek();
        this.loadMappingEmployees('');
      },
      error: (error) => {
        this.importError.set(error.message || 'Excel validation failed');
        this.importBusy.set(false);
        this.importStep.set(1);
      },
    });
    input.value = '';
  }

  loadMappingEmployees(query: string): void {
    this.mappingSearch.set(query);
    this.mappingApi.employees(query).subscribe({
      next: (response) => this.employeeOptions.set(response.data),
      error: (error) => this.importError.set(error.message),
    });
  }

  selectMapping(code: string, employeeId: string): void {
    this.mappingRows.update((rows) =>
      rows.map((row) =>
        row.biometric_employee_code === code
          ? { ...row, selectedId: employeeId, reviewed: false }
          : row
      )
    );
  }

  reviewMapping(code: string): void {
    this.mappingRows.update((rows) =>
      rows.map((row) =>
        row.biometric_employee_code === code
          ? { ...row, reviewed: !!row.selectedId }
          : row
      )
    );
  }

  confirmReviewedMappings(): void {
    const mappings = this.mappingRows()
      .filter((row) => row.reviewed && row.selectedId && row.status !== 'MAPPED')
      .map((row) => ({
        biometric_employee_code: row.biometric_employee_code,
        employee_id: row.selectedId!,
      }));

    if (!mappings.length || this.mappingReason().trim().length < 3) {
      this.importError.set('Review mappings and enter a reason before confirming.');
      return;
    }

    this.importBusy.set(true);
    this.importError.set('');
    this.mappingApi.confirm(mappings, this.mappingReason().trim()).subscribe({
      next: () => {
        this.mappingRows.update((rows) =>
          rows.map((row) => {
            const decision = mappings.find(
              (m) => m.biometric_employee_code === row.biometric_employee_code
            );
            return decision
              ? {
                  ...row,
                  status: 'MAPPED',
                  mapped_employee:
                    this.employeeOptions().find((e) => e.id === decision.employee_id) ||
                    null,
                }
              : row;
          })
        );

        if (this.pendingUploadedFile) {
          this.mappingApi.importAttendance(this.pendingUploadedFile).subscribe({
            next: (impRes) => {
              const summary = impRes.data;
              this.importedAttendanceCount.update(
                (prev) => prev + (summary.imported_count ?? 0)
              );
              this.importBusy.set(false);
              this.importStep.set(4);
              this.notification.show(
                `${mappings.length} mapping(s) confirmed and ${summary.imported_count} attendance record(s) saved.`,
                'success'
              );
              if (summary.dates && summary.dates.length > 0) {
                const latestIso = summary.dates[summary.dates.length - 1];
                this.weekStart.set(this.mondayForDate(new Date(`${latestIso}T00:00:00`)));
              }
              this.loadWeek();
            },
            error: (err) => {
              this.importBusy.set(false);
              this.importStep.set(4);
              this.importError.set(err.message || 'Mappings saved, but attendance import failed.');
            },
          });
          return;
        }

        this.importBusy.set(false);
        this.importStep.set(4);
        this.notification.show(`${mappings.length} biometric mappings confirmed.`, 'success');
        this.loadWeek();
      },
      error: (error) => {
        this.importBusy.set(false);
        this.importError.set(error.message);
      },
    });
  }

  private formatWeekDate(date: Date): string {
    return date.toLocaleDateString('en-US', {
      month: 'short',
      day: '2-digit',
      year: 'numeric',
    });
  }
}
