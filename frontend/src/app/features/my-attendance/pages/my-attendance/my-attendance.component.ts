import {
  ChangeDetectionStrategy,
  Component,
  OnInit,
  inject,
  signal,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import { ButtonComponent } from '../../../../shared/ui/button/button.component';
import { MonthlyAttendanceViewComponent } from '../../../../shared/ui/monthly-attendance-view/monthly-attendance-view.component';
import { NotificationService } from '../../../../core/services/notification.service';
import {
  MonthlyOptionApi,
  AttendanceHolidayApi,
  MyAttendanceDayApi,
  MyAttendanceEmployeeInfo,
  MyAttendanceService,
} from '../../data-access/my-attendance.service';

@Component({
  selector: 'app-my-attendance',
  standalone: true,
  imports: [CommonModule, IconComponent, ButtonComponent, MonthlyAttendanceViewComponent],
  templateUrl: './my-attendance.component.html',
  styleUrl: './my-attendance.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class MyAttendanceComponent implements OnInit {
  readonly attendanceService = inject(MyAttendanceService);
  private readonly notification = inject(NotificationService);

  private readonly now = new Date();
  readonly selectedMonth = signal(this.toYearMonth(this.now));
  readonly availableMonths = signal<MonthlyOptionApi[]>([]);

  readonly isLoading = signal(false);
  readonly loadError = signal('');
  readonly hasEmployeeProfile = signal(true);
  readonly employeeProfile = signal<MyAttendanceEmployeeInfo | null>(null);
  readonly monthDaysMap = signal<Record<string, MyAttendanceDayApi>>({});
  readonly weeklyOffDays = signal<Array<'MONDAY'|'TUESDAY'|'WEDNESDAY'|'THURSDAY'|'FRIDAY'|'SATURDAY'|'SUNDAY'>>(['SUNDAY']);
  readonly holidays = signal<AttendanceHolidayApi[]>([]);

  // Request Correction Modal state
  readonly showCorrectionModal = signal(false);
  readonly correctDate = signal(this.toIsoDate(this.now));
  readonly startTime = signal('09:30');
  readonly endTime = signal('18:30');
  readonly reason = signal('');
  readonly reasonError = signal('');

  ngOnInit(): void {
    this.loadMonth();
    this.attendanceService.loadMyCorrectionRequests().subscribe();
  }

  loadMonth(): void {
    const month = this.selectedMonth();
    this.isLoading.set(true);
    this.loadError.set('');
    this.attendanceService.loadMonth(month).subscribe({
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
        this.loadError.set(err.message || 'Could not load your attendance.');
        this.isLoading.set(false);
      },
    });
  }

  setMonth(monthVal: string): void {
    if (!monthVal || monthVal === this.selectedMonth()) return;
    this.selectedMonth.set(monthVal);
    this.loadMonth();
  }

  openCorrectionModal(
    prefillDate?: string,
    prefillIn24?: string,
    prefillOut24?: string
  ): void {
    this.correctDate.set(prefillDate || this.toIsoDate(this.now));
    this.startTime.set(prefillIn24 || '09:30');
    this.endTime.set(prefillOut24 || '18:30');
    this.reason.set('');
    this.reasonError.set('');
    this.showCorrectionModal.set(true);
  }

  closeCorrectionModal(): void {
    this.showCorrectionModal.set(false);
    this.reasonError.set('');
  }

  submitCorrection(): void {
    if (!this.correctDate() || !this.startTime() || !this.endTime()) {
      this.notification.show('Please fill in date, start time, and end time.', 'error');
      return;
    }

    if (this.endTime() <= this.startTime()) {
      this.notification.show('End time must be after start time.', 'error');
      return;
    }

    if (!this.reason().trim()) {
      this.reasonError.set('Please explain why attendance correction is needed.');
      this.notification.show('Reason is required to submit a correction request.', 'error');
      return;
    }

    this.attendanceService
      .submitCorrectionRequest({
        correctDate: this.correctDate(),
        startTime: this.startTime(),
        endTime: this.endTime(),
        reason: this.reason(),
      })
      .subscribe({
        next: (res) => {
          this.closeCorrectionModal();
          const approver = res.data?.approver || 'Project Manager';
          this.notification.show(
            `Correction request submitted to ${approver}.`,
            'success'
          );
        },
        error: (err) => {
          this.notification.show(
            err.message || 'Could not submit correction request.',
            'error'
          );
        },
      });
  }

  private toYearMonth(d: Date): string {
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
  }

  private toIsoDate(d: Date): string {
    return `${this.toYearMonth(d)}-${String(d.getDate()).padStart(2, '0')}`;
  }
}
