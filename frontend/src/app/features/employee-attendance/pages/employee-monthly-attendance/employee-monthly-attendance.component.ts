import {
  ChangeDetectionStrategy,
  Component,
  OnInit,
  inject,
  signal,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { ActivatedRoute } from '@angular/router';
import { MonthlyAttendanceViewComponent } from '../../../../shared/ui/monthly-attendance-view/monthly-attendance-view.component';
import {
  MonthlyOptionApi,
  MyAttendanceDayApi,
  MyAttendanceEmployeeInfo,
  AttendanceHolidayApi,
} from '../../../my-attendance/data-access/my-attendance.service';
import { EmployeeAttendanceService } from '../../data-access/employee-attendance.service';

@Component({
  selector: 'app-employee-monthly-attendance',
  standalone: true,
  imports: [CommonModule, MonthlyAttendanceViewComponent],
  template: `
    <div class="employee-monthly-page">
      <app-monthly-attendance-view
        [selectedMonth]="selectedMonth()"
        [availableMonths]="availableMonths()"
        [isLoading]="isLoading()"
        [loadError]="loadError()"
        [hasEmployeeProfile]="hasEmployeeProfile()"
        emptyProfileMessage="Employee record could not be found."
        [employeeProfile]="employeeProfile()"
        [monthDaysMap]="monthDaysMap()"
        [weeklyOffDays]="weeklyOffDays()"
        [holidays]="holidays()"
        [showCorrectionActions]="false"
        (monthChange)="setMonth($event)"
        (retry)="loadMonth()"
      />
    </div>
  `,
  styles: [
    `
      .employee-monthly-page {
        padding-bottom: 24px;
      }
    `,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class EmployeeMonthlyAttendanceComponent implements OnInit {
  private readonly route = inject(ActivatedRoute);
  private readonly attendanceService = inject(EmployeeAttendanceService);

  private readonly now = new Date();
  private employeeId = '';

  readonly selectedMonth = signal(
    `${this.now.getFullYear()}-${String(this.now.getMonth() + 1).padStart(2, '0')}`
  );
  readonly availableMonths = signal<MonthlyOptionApi[]>([]);
  readonly isLoading = signal(false);
  readonly loadError = signal('');
  readonly hasEmployeeProfile = signal(true);
  readonly employeeProfile = signal<MyAttendanceEmployeeInfo | null>(null);
  readonly monthDaysMap = signal<Record<string, MyAttendanceDayApi>>({});
  readonly weeklyOffDays = signal<Array<'MONDAY'|'TUESDAY'|'WEDNESDAY'|'THURSDAY'|'FRIDAY'|'SATURDAY'|'SUNDAY'>>(['SUNDAY']);
  readonly holidays = signal<AttendanceHolidayApi[]>([]);

  ngOnInit(): void {
    this.route.paramMap.subscribe((params) => {
      const id = params.get('employeeId') || '';
      if (!id || id === this.employeeId) return;
      this.employeeId = id;
      this.loadMonth();
    });
  }

  loadMonth(): void {
    if (!this.employeeId) return;
    const month = this.selectedMonth();
    this.isLoading.set(true);
    this.loadError.set('');
    this.attendanceService.loadEmployeeMonthly(this.employeeId, month).subscribe({
      next: (res) => {
        const data = res.data;
        this.hasEmployeeProfile.set(data.has_employee_profile);
        this.employeeProfile.set(data.employee);
        this.availableMonths.set(data.available_months ?? []);
        this.monthDaysMap.set(data.days ?? {});
        this.weeklyOffDays.set(data.weekly_off_days ?? ['SUNDAY']);
        this.holidays.set(data.holidays ?? []);
        this.isLoading.set(false);
      },
      error: (err) => {
        this.monthDaysMap.set({});
        this.holidays.set([]);
        this.loadError.set(err.message || 'Could not load employee monthly attendance.');
        this.isLoading.set(false);
      },
    });
  }

  setMonth(monthVal: string): void {
    if (!monthVal || monthVal === this.selectedMonth()) return;
    this.selectedMonth.set(monthVal);
    this.loadMonth();
  }
}
