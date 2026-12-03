import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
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
  DayAttendanceStatus,
  EmployeeAttendanceService,
  EmployeeWeeklyAttendance,
} from '../../data-access/employee-attendance.service';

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
export class EmployeeAttendanceComponent {
  private readonly attendanceService = inject(EmployeeAttendanceService);
  private readonly notification = inject(NotificationService);

  @ViewChild('excelInput') excelInput?: ElementRef<HTMLInputElement>;

  readonly searchQuery = signal('');
  readonly currentPage = signal(1);
  readonly pageSize = 10;
  readonly lastSynced = signal('09:30 AM');

  // Default anchor week: Mon Nov 23, 2026 - Sun Nov 29, 2026
  readonly weekStart = signal<Date>(new Date(2026, 10, 23));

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

  readonly records = this.attendanceService.weeklyRecords;

  readonly filteredRecords = computed(() => {
    const query = this.searchQuery().trim().toLowerCase();
    const all = this.records();
    if (!query) return all;
    return all.filter((emp) =>
      `${emp.name} ${emp.code} ${emp.role} ${emp.project}`
        .toLowerCase()
        .includes(query)
    );
  });

  readonly paginatedRecords = computed(() => {
    const start = (this.currentPage() - 1) * this.pageSize;
    return this.filteredRecords().slice(start, start + this.pageSize);
  });

  // Top 3 KPI metrics derived from the attendance records
  readonly totalEmployeesCount = computed(() => this.records().length);
  readonly presentTodayCount = computed(
    () => this.records().filter((e) => e.days[4] === 'Present').length
  );
  readonly onLeaveOrAbsentCount = computed(
    () =>
      this.records().filter((e) =>
        e.days.some((d) => d === 'Absent' || d === 'Leave')
      ).length
  );

  // Request Correction Modal state
  readonly editingEmployee = signal<EmployeeWeeklyAttendance | null>(null);
  readonly correctionDate = signal('2026-11-27');
  readonly correctionInTime = signal('09:30');
  readonly correctionOutTime = signal('18:30');

  shiftWeek(deltaWeeks: number): void {
    this.weekStart.update((curr) => {
      const next = new Date(curr);
      next.setDate(curr.getDate() + deltaWeeks * 7);
      return next;
    });
  }

  onSearchChange(val: string): void {
    this.searchQuery.set(val);
    this.currentPage.set(1);
  }

  triggerExcelUpload(): void {
    this.excelInput?.nativeElement?.click();
  }

  onExcelSelected(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    if (!file) return;

    const ext = file.name.split('.').pop()?.toLowerCase() || '';
    if (!['xlsx', 'xls', 'csv'].includes(ext)) {
      this.notification.show('Please upload a valid .xlsx, .xls, or .csv file.', 'error');
      input.value = '';
      return;
    }

    const nowText = new Date().toLocaleTimeString('en-US', {
      hour: '2-digit',
      minute: '2-digit',
      hour12: true,
    });
    this.lastSynced.set(nowText);
    this.notification.show(`Attendance sheet "${file.name}" imported successfully.`, 'success');
    input.value = '';
  }

  openCorrectionModal(employee: EmployeeWeeklyAttendance): void {
    this.editingEmployee.set(employee);
    this.correctionDate.set(this.weekDayHeaders()[4]?.isoDate || '2026-11-27');
    this.correctionInTime.set('09:30');
    this.correctionOutTime.set('18:30');
  }

  closeCorrectionModal(): void {
    this.editingEmployee.set(null);
  }

  saveCorrection(): void {
    const employee = this.editingEmployee();
    if (!employee) return;

    if (!this.correctionDate() || !this.correctionInTime() || !this.correctionOutTime()) {
      this.notification.show('Please select day, in time, and out time.', 'error');
      return;
    }

    const workedMinutes = this.diffMinutes(
      this.correctionInTime(),
      this.correctionOutTime()
    );
    if (workedMinutes < 0) {
      this.notification.show('Out time must be after In time.', 'error');
      return;
    }

    const newStatus: DayAttendanceStatus =
      workedMinutes === 0 ? 'Absent' : workedMinutes < 300 ? 'Half' : 'Present';

    const matchedHeader = this.weekDayHeaders().find(
      (h) => h.isoDate === this.correctionDate()
    );
    const dayIdx = matchedHeader ? matchedHeader.index : 4;

    this.attendanceService.updateEmployeeDay(employee.id, dayIdx, newStatus);
    this.lastSynced.set(
      new Date().toLocaleTimeString('en-US', {
        hour: '2-digit',
        minute: '2-digit',
        hour12: true,
      })
    );
    this.notification.show(
      `Attendance updated for ${employee.name} (${newStatus}).`,
      'success'
    );
    this.closeCorrectionModal();
  }

  private diffMinutes(inTime: string, outTime: string): number {
    const [inH, inM] = inTime.split(':').map(Number);
    const [outH, outM] = outTime.split(':').map(Number);
    if ([inH, inM, outH, outM].some(Number.isNaN)) return 0;
    return outH * 60 + outM - (inH * 60 + inM);
  }

  private formatWeekDate(date: Date): string {
    return date.toLocaleDateString('en-US', {
      month: 'short',
      day: '2-digit',
      year: 'numeric',
    });
  }
}
