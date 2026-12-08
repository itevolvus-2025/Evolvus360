import { Component, ChangeDetectionStrategy, ElementRef, OnInit, ViewChild, computed, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterLink } from '@angular/router';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import { DataTableComponent } from '../../../../shared/ui/data-table';
import { NotificationService } from '../../../../core/services/notification.service';
import { EmployeeAttendanceService } from '../../data-access/employee-attendance.service';

export interface WeekDayHeader {
  index: number;
  label: string;
  isoDate: string;
}

@Component({
  selector: 'app-employee-attendance',
  standalone: true,
  imports: [CommonModule, RouterLink, IconComponent, DataTableComponent],
  templateUrl: './employee-attendance.component.html',
  styleUrl: './employee-attendance.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class EmployeeAttendanceComponent implements OnInit {
  private readonly attendanceService = inject(EmployeeAttendanceService);
  private readonly notification = inject(NotificationService);

  readonly importBusy = signal(false);
  readonly importError = signal('');
  readonly unmatchedDetails = signal<{ name: string; reason: string }[]>([]);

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
    this.importError.set('');
    this.unmatchedDetails.set([]);
  }

  onExcelSelected(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    if (!file) return;

    const ext = file.name.split('.').pop()?.toLowerCase() || '';
    if (ext !== 'xlsx') {
      const msg = 'Please upload a valid .xlsx Excel file.';
      this.importError.set(msg);
      this.unmatchedDetails.set([]);
      this.notification.show(msg, 'error');
      input.value = '';
      return;
    }

    this.importBusy.set(true);
    this.importError.set('');
    this.unmatchedDetails.set([]);
    this.attendanceService.importExcel(file).subscribe({
      next: (response) => {
        const data = response.data;
        this.importBusy.set(false);

        if (data.imported_count > 0) {
          this.notification.show(
            `${data.imported_count} attendance record(s) imported.`,
            'success'
          );
          if (data.dates && data.dates.length > 0) {
            const latestIso = data.dates[data.dates.length - 1];
            this.weekStart.set(this.mondayForDate(new Date(`${latestIso}T00:00:00`)));
          }
          this.loadWeek();
        }

        if (data.unmatched_names && data.unmatched_names.length > 0) {
          const msg = `Employee name(s) not matched: ${data.unmatched_names.join(', ')}`;
          this.unmatchedDetails.set(data.unmatched_details ?? []);
          this.importError.set(msg);
          this.notification.show(msg, 'error');
        } else if (data.imported_count === 0) {
          const msg = 'No matching active employee attendance records were found in the Excel sheet.';
          this.importError.set(msg);
          this.notification.show(msg, 'error');
        }
      },
      error: (error) => {
        this.importBusy.set(false);
        this.unmatchedDetails.set([]);
        const msg = error.message || 'Excel attendance import failed.';
        this.importError.set(msg);
        this.notification.show(msg, 'error');
      },
    });
    input.value = '';
  }

  private formatWeekDate(date: Date): string {
    return date.toLocaleDateString('en-US', {
      month: 'short',
      day: '2-digit',
      year: 'numeric',
    });
  }
}
