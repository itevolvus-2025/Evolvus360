import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterLink } from '@angular/router';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import { ButtonComponent } from '../../../../shared/ui/button/button.component';
import { DropdownComponent, DropdownOption } from '../../../../shared/ui/dropdown';
import { NotificationService } from '../../../../core/services/notification.service';
import {
  AttendanceDayCategory,
  CalendarAttendanceDay,
  MyAttendanceService,
} from '../../data-access/my-attendance.service';

export type CalendarFilterType = 'All' | AttendanceDayCategory;

@Component({
  selector: 'app-my-attendance',
  standalone: true,
  imports: [CommonModule, RouterLink, IconComponent, ButtonComponent, DropdownComponent],
  templateUrl: './my-attendance.component.html',
  styleUrl: './my-attendance.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class MyAttendanceComponent {
  readonly attendanceService = inject(MyAttendanceService);
  private readonly notification = inject(NotificationService);

  readonly selectedMonth = signal('2026-11');
  readonly selectedJumpDate = signal('2026-11-01');
  readonly activeFilter = signal<CalendarFilterType>('All');

  readonly monthOptions: DropdownOption[] = [
    { label: 'Nov 2026', value: '2026-11' },
    { label: 'Oct 2026', value: '2026-10' },
    { label: 'Dec 2026', value: '2026-12' },
  ];

  readonly weekdayHeaders = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

  readonly calendarDays = computed<CalendarAttendanceDay[]>(() => {
    const month = this.selectedMonth();
    if (month === '2026-11') {
      return this.attendanceService.novemberDays;
    }
    return this.buildGeneratedMonthGrid(month);
  });

  readonly monthHeading = computed(() => {
    const [year, mon] = this.selectedMonth().split('-').map(Number);
    const d = new Date(year, mon - 1, 1);
    return d.toLocaleDateString('en-US', { month: 'long', year: 'numeric' });
  });

  // Counts for KPI Cards & Filter Chips
  readonly currentMonthDays = computed(() =>
    this.calendarDays().filter((d) => d.isCurrentMonth)
  );

  readonly presentCount = computed(
    () => this.currentMonthDays().filter((d) => d.category === 'Present').length
  );
  readonly halfDayCount = computed(
    () => this.currentMonthDays().filter((d) => d.category === 'Half Day').length
  );
  readonly absentCount = computed(
    () => this.currentMonthDays().filter((d) => d.category === 'Absent').length
  );
  readonly leaveCount = computed(
    () => this.currentMonthDays().filter((d) => d.category === 'Leave').length
  );
  readonly holidayOffCount = computed(
    () => this.currentMonthDays().filter((d) => d.category === 'Holiday & Offs').length
  );
  readonly totalMonthCount = computed(() => this.currentMonthDays().length);

  // Day Detail Modal state (when clicking a date tile in the calendar)
  readonly selectedDayDetail = signal<CalendarAttendanceDay | null>(null);

  // Request Correction Modal state
  readonly showCorrectionModal = signal(false);
  readonly correctDate = signal('2026-11-21');
  readonly startTime = signal('09:30');
  readonly endTime = signal('18:30');
  readonly reason = signal('');
  readonly reasonError = signal('');

  setMonth(monthVal: string): void {
    this.selectedMonth.set(monthVal);
    this.selectedJumpDate.set(`${monthVal}-01`);
    this.activeFilter.set('All');
  }

  onJumpDateChange(isoDate: string): void {
    this.selectedJumpDate.set(isoDate);
    if (isoDate && isoDate.length >= 7) {
      const ym = isoDate.slice(0, 7);
      if (this.monthOptions.some((o) => o.value === ym)) {
        this.selectedMonth.set(ym);
      }
    }
  }

  setFilter(filter: CalendarFilterType): void {
    this.activeFilter.set(filter);
  }

  isDayDimmed(day: CalendarAttendanceDay): boolean {
    if (!day.isCurrentMonth) return false;
    const filter = this.activeFilter();
    if (filter === 'All') return false;
    return day.category !== filter;
  }

  openDayDetailModal(day: CalendarAttendanceDay): void {
    this.selectedDayDetail.set(day);
  }

  closeDayDetailModal(): void {
    this.selectedDayDetail.set(null);
  }

  openCorrectionFromDayDetail(day: CalendarAttendanceDay): void {
    this.closeDayDetailModal();
    this.openCorrectionModal(day.isoDate);
  }

  formatDetailDate(isoDate: string): string {
    if (!isoDate) return '';
    const parts = isoDate.split('-').map(Number);
    if (parts.length !== 3 || parts.some(Number.isNaN)) return isoDate;
    const d = new Date(parts[0], parts[1] - 1, parts[2]);
    return d.toLocaleDateString('en-GB', {
      weekday: 'long',
      day: '2-digit',
      month: 'short',
      year: 'numeric',
    });
  }

  openCorrectionModal(prefillDate?: string): void {
    this.correctDate.set(prefillDate || '2026-11-21');
    this.startTime.set('09:30');
    this.endTime.set('18:30');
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

    this.attendanceService.submitCorrectionRequest({
      correctDate: this.correctDate(),
      startTime: this.startTime(),
      endTime: this.endTime(),
      reason: this.reason(),
    });

    this.closeCorrectionModal();
    this.notification.show('Correction request submitted to approver.', 'success');
  }

  private buildGeneratedMonthGrid(ym: string): CalendarAttendanceDay[] {
    const [year, mon] = ym.split('-').map(Number);
    const daysInMonth = new Date(year, mon, 0).getDate();
    const list: CalendarAttendanceDay[] = [];

    for (let day = 1; day <= daysInMonth; day++) {
      const iso = `${ym}-${String(day).padStart(2, '0')}`;
      const isWeekend = day % 7 === 0;
      list.push({
        day,
        isoDate: iso,
        label: isWeekend ? 'Week off' : 'Present',
        category: isWeekend ? 'Holiday & Offs' : 'Present',
        variant: isWeekend ? 'weekoff' : 'present',
        isCurrentMonth: true,
        inTime: isWeekend ? '—' : '09:28 AM',
        outTime: isWeekend ? '—' : '06:34 PM',
        idleTime: isWeekend ? '00h 00m' : '00h 40m',
        workedTime: isWeekend ? '00h 00m' : '08h 26m',
        sourceNote: isWeekend ? 'Scheduled Weekend Off' : 'Biometric + Work Session',
      });
    }

    const nextMonName = mon === 12 ? 'Jan' : mon === 10 ? 'Nov' : 'Dec';
    let trailing = 1;
    while (list.length < 35) {
      list.push({
        day: trailing,
        isoDate: '',
        label: nextMonName,
        category: 'Holiday & Offs',
        variant: 'muted',
        isCurrentMonth: false,
        mutedMonthLabel: nextMonName,
      });
      trailing++;
    }
    return list;
  }
}
