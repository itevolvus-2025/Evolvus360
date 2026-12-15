import {
  ChangeDetectionStrategy,
  Component,
  computed,
  input,
  linkedSignal,
  output,
  signal,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterLink } from '@angular/router';
import { IconComponent } from '../icon/icon.component';
import { ButtonComponent } from '../button/button.component';
import { DropdownComponent, DropdownOption } from '../dropdown';
import {
  AttendanceDayCategory,
  CalendarAttendanceDay,
  MonthlyOptionApi,
  MyAttendanceDayApi,
  MyAttendanceEmployeeInfo,
  AttendanceHolidayApi,
} from '../../../features/my-attendance/data-access/my-attendance.service';

export type CalendarFilterType = 'All' | AttendanceDayCategory;

@Component({
  selector: 'app-monthly-attendance-view',
  standalone: true,
  imports: [CommonModule, RouterLink, IconComponent, ButtonComponent, DropdownComponent],
  templateUrl: './monthly-attendance-view.component.html',
  styleUrl: './monthly-attendance-view.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class MonthlyAttendanceViewComponent {
  readonly selectedMonth = input.required<string>();
  readonly availableMonths = input<MonthlyOptionApi[]>([]);
  readonly isLoading = input(false);
  readonly loadError = input('');
  readonly hasEmployeeProfile = input(true);
  readonly emptyProfileMessage = input(
    'No employee profile is linked to this account yet, so personal attendance records are unavailable.'
  );
  readonly employeeProfile = input<MyAttendanceEmployeeInfo | null>(null);
  readonly monthDaysMap = input<Record<string, MyAttendanceDayApi>>({});
  readonly weeklyOffDays = input<Array<'MONDAY'|'TUESDAY'|'WEDNESDAY'|'THURSDAY'|'FRIDAY'|'SATURDAY'|'SUNDAY'>>(['SUNDAY']);
  readonly holidays = input<AttendanceHolidayApi[]>([]);
  readonly showCorrectionActions = input(false);
  readonly correctionRequestsCount = input(0);

  readonly monthChange = output<string>();
  readonly retry = output<void>();
  readonly requestCorrectionForDay = output<{
    isoDate: string;
    inTime24?: string;
    outTime24?: string;
  }>();

  private readonly now = new Date();
  readonly activeFilter = signal<CalendarFilterType>('All');
  readonly selectedDayDetail = signal<CalendarAttendanceDay | null>(null);

  readonly selectedJumpDate = linkedSignal<string, string>({
    source: () => this.selectedMonth(),
    computation: (monthVal, prev) => {
      const prevVal = prev?.value;
      if (prevVal && prevVal.startsWith(`${monthVal}-`)) {
        return prevVal;
      }
      const todayMonth = `${this.now.getFullYear()}-${String(this.now.getMonth() + 1).padStart(2, '0')}`;
      if (monthVal === todayMonth) {
        return `${todayMonth}-${String(this.now.getDate()).padStart(2, '0')}`;
      }
      return `${monthVal}-01`;
    },
  });

  readonly monthOptions = computed<DropdownOption[]>(() => {
    const fromApi = this.availableMonths();
    const active = this.selectedMonth();
    const byValue = new Map<string, DropdownOption>();

    if (fromApi.length > 0) {
      for (const item of fromApi) {
        byValue.set(item.value, { label: item.label, value: item.value });
      }
    } else {
      const base = new Date(this.now.getFullYear(), this.now.getMonth(), 1);
      for (let offset = -10; offset <= 1; offset++) {
        const d = new Date(base.getFullYear(), base.getMonth() + offset, 1);
        const val = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
        byValue.set(val, {
          label: d.toLocaleDateString('en-US', { month: 'short', year: 'numeric' }),
          value: val,
        });
      }
    }

    if (active && !byValue.has(active)) {
      const [y, m] = active.split('-').map(Number);
      if (y && m) {
        const d = new Date(y, m - 1, 1);
        byValue.set(active, {
          label: d.toLocaleDateString('en-US', { month: 'short', year: 'numeric' }),
          value: active,
        });
      }
    }

    return Array.from(byValue.entries())
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([, option]) => option);
  });

  readonly weekdayHeaders = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

  readonly calendarDays = computed<CalendarAttendanceDay[]>(() =>
    this.buildMonthGrid(this.selectedMonth(), this.monthDaysMap(), this.weeklyOffDays(), this.holidays())
  );

  readonly monthHeading = computed(() => {
    const [year, mon] = this.selectedMonth().split('-').map(Number);
    const d = new Date(year, mon - 1, 1);
    return d.toLocaleDateString('en-US', { month: 'long', year: 'numeric' });
  });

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

  setMonth(monthVal: string): void {
    if (!monthVal || monthVal === this.selectedMonth()) return;
    this.activeFilter.set('All');
    this.selectedDayDetail.set(null);
    this.monthChange.emit(monthVal);
  }

  onJumpDateChange(isoDate: string): void {
    this.selectedJumpDate.set(isoDate);
    if (isoDate && isoDate.length >= 7) {
      const ym = isoDate.slice(0, 7);
      if (ym !== this.selectedMonth()) {
        this.activeFilter.set('All');
        this.selectedDayDetail.set(null);
        this.monthChange.emit(ym);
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

  onRequestCorrection(day: CalendarAttendanceDay): void {
    this.closeDayDetailModal();
    this.requestCorrectionForDay.emit({
      isoDate: day.isoDate,
      inTime24: this.toTime24(day.inTime),
      outTime24: this.toTime24(day.outTime),
    });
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

  private buildMonthGrid(
    ym: string,
    daysMap: Record<string, MyAttendanceDayApi>,
    weeklyOffDays: string[],
    holidays: AttendanceHolidayApi[],
  ): CalendarAttendanceDay[] {
    const [year, mon] = ym.split('-').map(Number);
    const firstOfMonth = new Date(year, mon - 1, 1);
    const leadingCount = (firstOfMonth.getDay() + 6) % 7;
    const daysInMonth = new Date(year, mon, 0).getDate();
    const prevMonthLastDate = new Date(year, mon - 1, 0);
    const prevMonthShort = prevMonthLastDate.toLocaleDateString('en-US', { month: 'short' });
    const nextMonthShort = new Date(year, mon, 1).toLocaleDateString('en-US', { month: 'short' });

    const list: CalendarAttendanceDay[] = [];
    const holidayByDate = new Map<string, string>();
    for (const holiday of holidays) {
      const start = new Date(`${holiday.date}T00:00:00`);
      const end = new Date(`${holiday.end_date || holiday.date}T00:00:00`);
      if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) continue;
      for (const cursor = new Date(start); cursor <= end; cursor.setDate(cursor.getDate() + 1)) {
        const iso = `${cursor.getFullYear()}-${String(cursor.getMonth() + 1).padStart(2, '0')}-${String(cursor.getDate()).padStart(2, '0')}`;
        holidayByDate.set(iso, holiday.name || 'Public holiday');
      }
    }

    for (let i = leadingCount - 1; i >= 0; i--) {
      const prevDay = prevMonthLastDate.getDate() - i;
      list.push({
        day: prevDay,
        isoDate: '',
        label: prevMonthShort,
        category: 'Unrecorded',
        variant: 'muted',
        isCurrentMonth: false,
        mutedMonthLabel: prevMonthShort,
      });
    }

    for (let day = 1; day <= daysInMonth; day++) {
      const cellDate = new Date(year, mon - 1, day);
      const iso = `${ym}-${String(day).padStart(2, '0')}`;
      const record = daysMap[iso];
      const isWeeklyOff = weeklyOffDays.includes(this.weekdayName(cellDate.getDay()));

      if (record && !(isWeeklyOff && record.status === 'absent' && record.worked_minutes === 0)) {
        const mapped = this.mapStatus(record.status);
        list.push({
          day,
          isoDate: iso,
          label: mapped.label,
          category: mapped.category,
          variant: mapped.variant,
          isCurrentMonth: true,
          inTime: record.in_time || '—',
          outTime: record.out_time || '—',
          idleTime: record.idle_time || '00h 00m 00s',
          workedTime: record.worked_time || '00h 00m 00s',
          sourceNote: record.source_note || 'Daily Attendance Record',
        });
      } else if (holidayByDate.has(iso)) {
        const holidayName = holidayByDate.get(iso)!;
        list.push({
          day,
          isoDate: iso,
          label: holidayName,
          category: 'Holiday & Offs',
          variant: 'holiday',
          isCurrentMonth: true,
          inTime: '—',
          outTime: '—',
          idleTime: '00h 00m 00s',
          workedTime: '00h 00m 00s',
          sourceNote: holidayName,
        });
      } else if (isWeeklyOff) {
        list.push({
          day,
          isoDate: iso,
          label: 'Week off',
          category: 'Holiday & Offs',
          variant: 'weekoff',
          isCurrentMonth: true,
          inTime: '—',
          outTime: '—',
          idleTime: '00h 00m 00s',
          workedTime: '00h 00m 00s',
          sourceNote: 'Scheduled Weekend Off',
        });
      } else {
        list.push({
          day,
          isoDate: iso,
          label: '—',
          category: 'Unrecorded',
          variant: 'unrecorded',
          isCurrentMonth: true,
          inTime: '—',
          outTime: '—',
          idleTime: '00h 00m 00s',
          workedTime: '00h 00m 00s',
          sourceNote: 'No attendance record found for this date',
        });
      }
    }

    let trailing = 1;
    while (list.length % 7 !== 0) {
      list.push({
        day: trailing,
        isoDate: '',
        label: nextMonthShort,
        category: 'Unrecorded',
        variant: 'muted',
        isCurrentMonth: false,
        mutedMonthLabel: nextMonthShort,
      });
      trailing++;
    }

    return list;
  }

  private weekdayName(jsDay: number): string {
    return (['SUNDAY','MONDAY','TUESDAY','WEDNESDAY','THURSDAY','FRIDAY','SATURDAY'] as const)[jsDay];
  }

  private mapStatus(status: MyAttendanceDayApi['status']): {
    label: string;
    category: AttendanceDayCategory;
    variant: CalendarAttendanceDay['variant'];
  } {
    switch (status) {
      case 'present':
        return { label: 'Present', category: 'Present', variant: 'present' };
      case 'late':
        return { label: 'Late', category: 'Present', variant: 'present' };
      case 'half_day':
        return { label: 'Half Day', category: 'Half Day', variant: 'incomplete' };
      case 'incomplete':
        return { label: 'Incomplete', category: 'Half Day', variant: 'incomplete' };
      case 'absent':
        return { label: 'Absent', category: 'Absent', variant: 'absent' };
      case 'on_leave':
        return { label: 'Leave', category: 'Leave', variant: 'leave' };
      case 'holiday':
        return { label: 'Holiday', category: 'Holiday & Offs', variant: 'holiday' };
      case 'week_off':
        return { label: 'Week off', category: 'Holiday & Offs', variant: 'weekoff' };
    }
  }

  private toTime24(time12?: string | null): string | undefined {
    if (!time12 || time12 === '—') return undefined;
    const match = /^\s*(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(AM|PM)\s*$/i.exec(time12);
    if (!match) return undefined;
    let hour = Number(match[1]);
    const minute = match[2];
    const period = match[4].toUpperCase();
    if (period === 'PM' && hour < 12) hour += 12;
    if (period === 'AM' && hour === 12) hour = 0;
    return `${String(hour).padStart(2, '0')}:${minute}`;
  }
}
