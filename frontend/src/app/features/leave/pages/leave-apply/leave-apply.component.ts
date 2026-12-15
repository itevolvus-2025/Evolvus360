import {
  ChangeDetectionStrategy,
  Component,
  OnInit,
  computed,
  effect,
  inject,
  signal,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router } from '@angular/router';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import { DropdownComponent, DropdownOption } from '../../../../shared/ui/dropdown';
import { NotificationService } from '../../../../core/services/notification.service';
import { LeaveService } from '../../data-access/leave.service';

export type SessionTabType = 'full-day' | 'half-day' | 'wfh';
export type HalfDayShiftType = 'morning' | 'evening';
type LeaveTypeCode = 'CL' | 'PL' | 'SL';

@Component({
  selector: 'app-leave-apply',
  standalone: true,
  imports: [CommonModule, FormsModule, IconComponent, DropdownComponent],
  templateUrl: './leave-apply.component.html',
  styleUrl: './leave-apply.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LeaveApplyComponent implements OnInit {
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);
  readonly leaveService = inject(LeaveService);
  private readonly notification = inject(NotificationService);

  readonly activeTab = signal<SessionTabType>('full-day');
  readonly validationError = signal('');
  readonly submitting = signal(false);
  readonly minimumLeaveDate = (() => {
    const now = new Date();
    const local = new Date(now.getTime() - now.getTimezoneOffset() * 60_000);
    return local.toISOString().slice(0, 10);
  })();

  constructor() {
    this.leaveService.loadMine();
    effect(() => {
      if (this.leaveService.loading()) return;
      const options = this.leaveTypeOptions();
      if (!options.length) return;
      const allowed = options.map((option) => option.value as LeaveTypeCode);
      if (!allowed.includes(this.fullDayLeaveType())) this.fullDayLeaveType.set(allowed[0]);
      if (!allowed.includes(this.halfDayLeaveType())) this.halfDayLeaveType.set(allowed[0]);
    });
  }

  readonly fullDaySelectedBalance = computed(() =>
    this.leaveService.balances().find((balance) => balance.leave_type === this.fullDayLeaveType())?.available ?? 0
  );
  readonly halfDaySelectedBalance = computed(() =>
    this.leaveService.balances().find((balance) => balance.leave_type === this.halfDayLeaveType())?.available ?? 0
  );
  // Tab 1: Full Day
  readonly fullDayLeaveType = signal<LeaveTypeCode>('CL');
  readonly leaveTypeOptions = computed<DropdownOption[]>(() => this.leaveService.balances()
    .filter((balance) => ['CL', 'PL'].includes(balance.leave_type))
    .map((balance) => ({
      label: ({ CL: 'Casual Leave (CL)', PL: 'Privilege Leave (PL)', SL: 'Sick Leave (SL)' } as Record<string, string>)[balance.leave_type],
      value: balance.leave_type,
    }))
    .concat([{ label: 'Sick Leave (SL) · Unpaid', value: 'SL' }]));
  readonly fullDayFromDate = signal('');
  readonly fullDayToDate = signal('');
  readonly fullDayReason = signal('');


  // Tab 2: Half Day
  readonly halfDayLeaveType = signal<LeaveTypeCode>('CL');
  readonly halfDayDate = signal('');
  readonly selectedShift = signal<HalfDayShiftType>('morning');
  readonly halfDayReason = signal('');


  // Tab 3: Work From Home
  readonly wfhRequestType = signal('full-day-wfh');
  readonly wfhFromDate = signal('');
  readonly wfhToDate = signal('');
  readonly wfhLocation = signal('Primary Residence (Registered Home Address)');
  readonly wfhReason = signal('');
  readonly wfhAttachment = signal<File | null>(null);
  readonly isDraggingOver = signal(false);

  readonly wfhTypeOptions: DropdownOption[] = [
    { label: 'Work From Home (Full Day)', value: 'full-day-wfh' },
    { label: 'Work From Home (First Half)', value: 'first-half-wfh' },
    { label: 'Work From Home (Second Half)', value: 'second-half-wfh' },
  ];

  // Live computed summaries
  readonly holidayDateSet = computed(() => {
    const dates = new Set<string>();
    for (const holiday of this.leaveService.holidays()) {
      const [startYear, startMonth, startDay] = holiday.date.split('-').map(Number);
      const [endYear, endMonth, endDay] = (holiday.end_date || holiday.date).split('-').map(Number);
      const cursor = new Date(startYear, startMonth - 1, startDay);
      const end = new Date(endYear, endMonth - 1, endDay);
      while (cursor <= end) {
        dates.add(`${cursor.getFullYear()}-${String(cursor.getMonth() + 1).padStart(2, '0')}-${String(cursor.getDate()).padStart(2, '0')}`);
        cursor.setDate(cursor.getDate() + 1);
      }
    }
    return dates;
  });
  readonly fullDayWorkingDays = computed(() =>
    this.countWorkingDays(this.fullDayFromDate(), this.fullDayToDate(), this.leaveService.weeklyOffDays(), this.holidayDateSet())
  );
  readonly fullDayDateError = computed(() => this.leaveDateError(
    this.fullDayFromDate(), this.fullDayToDate(), this.fullDayWorkingDays(), this.fullDayLeaveType(),
  ));
  readonly halfDayDateError = computed(() => this.leaveDateError(
    this.halfDayDate(), this.halfDayDate(), 0.5, this.halfDayLeaveType(),
  ));

  readonly halfDayWeekdayText = computed(() => {
    const raw = this.halfDayDate();
    const parsed = this.parseIsoDate(raw);
    if (!parsed) return 'Upcoming Working Day';
    const dayName = parsed.toLocaleDateString('en-US', { weekday: 'long' });
    const dayOfWeek = parsed.getDay();
    if (this.leaveService.weeklyOffDays().includes(this.weekdayName(dayOfWeek))) {
      return `Weekly off (${dayName})`;
    }
    if (this.holidayDateSet().has(raw)) return `Public holiday (${dayName})`;
    return `Upcoming Working Day (${dayName})`;
  });

  readonly isHalfDayWeekend = computed(() => {
    const parsed = this.parseIsoDate(this.halfDayDate());
    if (!parsed) return false;
    const d = parsed.getDay();
    return this.leaveService.weeklyOffDays().includes(this.weekdayName(d)) || this.holidayDateSet().has(this.halfDayDate());
  });

  readonly wfhWorkingDays = computed(() =>
    this.countWorkingDays(this.wfhFromDate(), this.wfhToDate(), this.leaveService.weeklyOffDays(), this.holidayDateSet())
  );

  readonly wfhShiftInfoText = computed(() => {
    const parsed = this.parseIsoDate(this.wfhFromDate());
    const dateLabel = parsed
      ? parsed.toLocaleDateString('en-GB', {
          weekday: 'long',
          day: '2-digit',
          month: 'short',
          year: 'numeric',
        })
      : 'Selected Date';
    return `${dateLabel} (Standard shift: 09:00 AM – 06:00 PM IST)`;
  });

  ngOnInit(): void {
    const prefillType = this.route.snapshot.queryParamMap.get('type');
    if (prefillType === 'Casual' || prefillType === 'CL') {
      this.fullDayLeaveType.set('CL');
      this.halfDayLeaveType.set('CL');
    } else if (prefillType === 'Privilege' || prefillType === 'PL') {
      this.fullDayLeaveType.set('PL');
      this.halfDayLeaveType.set('PL');
    } else if (prefillType === 'Sick' || prefillType === 'Sick Leave' || prefillType === 'SL') {
      this.fullDayLeaveType.set('SL');
      this.halfDayLeaveType.set('SL');
    } else if (prefillType === 'Work From Home') {
      this.activeTab.set('wfh');
    }
  }

  leaveTypeLabel(type: LeaveTypeCode): string {
    return ({ CL: 'Casual', PL: 'Privilege', SL: 'Sick' } as Record<LeaveTypeCode, string>)[type];
  }

  switchTab(tab: SessionTabType): void {
    this.activeTab.set(tab);
    this.validationError.set('');
  }

  onWfhFileSelected(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    if (file) {
      this.attachFile(file);
    }
    input.value = '';
  }

  onDragOver(event: DragEvent): void {
    event.preventDefault();
    this.isDraggingOver.set(true);
  }

  onDragLeave(event: DragEvent): void {
    event.preventDefault();
    this.isDraggingOver.set(false);
  }

  onFileDrop(event: DragEvent): void {
    event.preventDefault();
    this.isDraggingOver.set(false);
    const file = event.dataTransfer?.files?.[0];
    if (file) {
      this.attachFile(file);
    }
  }

  removeAttachment(): void {
    this.wfhAttachment.set(null);
  }

  private attachFile(file: File): void {
    const allowedTypes = ['application/pdf', 'image/png', 'image/jpeg'];
    if (!allowedTypes.includes(file.type)) {
      this.notification.show('Only PDF, PNG, or JPG files are supported.', 'error');
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      this.notification.show('Attachment size must not exceed 5MB.', 'error');
      return;
    }
    this.wfhAttachment.set(file);
  }

  submitRequest(): void {
    this.validationError.set('');
    const tab = this.activeTab();

    if (tab === 'full-day') {
      if (!this.fullDayFromDate() || !this.fullDayToDate()) {
        this.notification.show('Please select start and end dates.', 'error');
        return;
      }
      if (this.fullDayDateError()) {
        this.notification.show(this.fullDayDateError(), 'error');
        return;
      }
      const days = Math.max(1, this.fullDayWorkingDays());
      this.submitToApi(this.fullDayLeaveType(), this.fullDayFromDate(), this.fullDayToDate(), days, false, this.fullDayReason());
      return;
      /*
      this.leaveService.addLeaveApplication({
        leaveType: this.fullDayLeaveType(),
        dateRange: this.formatDateRange(this.fullDayFromDate(), this.fullDayToDate()),
        durationMeta: `${days} ${days > 1 ? 'Days' : 'Day'} • Full Day`,
        reason: this.fullDayReason().trim() || 'Full day leave application',
        approver: 'HR Manager',
      });
      this.notification.show('Full day leave request submitted.', 'success');
      void this.router.navigateByUrl('/leave/request');
      */
      return;
    }

    if (tab === 'half-day') {
      if (!this.halfDayDate()) {
        this.notification.show('Please select a date for your half-day leave.', 'error');
        return;
      }
      if (this.halfDayDateError()) {
        this.notification.show(this.halfDayDateError(), 'error');
        return;
      }
      this.submitToApi(this.halfDayLeaveType(), this.halfDayDate(), this.halfDayDate(), 0.5, true, this.halfDayReason(), this.selectedShift());
      return;
      /* const shiftLabel =
        this.selectedShift() === 'morning' ? 'Morning Shift (First Half)' : 'Evening Shift (Second Half)';
      this.leaveService.addLeaveApplication({
        leaveType: this.halfDayLeaveType(),
        dateRange: this.formatSingleDate(this.halfDayDate()),
        durationMeta: `0.5 Day • ${shiftLabel}`,
        reason: this.halfDayReason().trim() || 'Half day leave application',
        approver: 'HR Manager',
      });
      this.notification.show('Half day leave request submitted.', 'success');
      void this.router.navigateByUrl('/leave/request');
      */
      return;
    }

    // Work From Home validation & submission
    if (!this.wfhFromDate() || !this.wfhToDate()) {
      this.notification.show('Please select start and end dates for Work From Home.', 'error');
      return;
    }
    if (this.wfhToDate() < this.wfhFromDate()) {
      this.notification.show('End date cannot be earlier than start date.', 'error');
      return;
    }
    if (!this.wfhReason().trim()) {
      this.validationError.set('Please provide a reason for your Work From Home request.');
      this.notification.show('Reason is required for Work From Home requests.', 'error');
      return;
    }

    const days = Math.max(1, this.wfhWorkingDays());
    this.validationError.set('Work From Home uses the work arrangement request flow.');
    return;
    /*
    const typeLabel =
      this.wfhTypeOptions.find((o) => o.value === this.wfhRequestType())?.label ||
      'Work From Home (Full Day)';

    this.leaveService.addLeaveApplication({
      leaveType: 'Work From Home',
      dateRange: this.formatDateRange(this.wfhFromDate(), this.wfhToDate()),
      durationMeta: `${days} ${days > 1 ? 'Days' : 'Day'} • ${typeLabel}`,
      reason: this.wfhReason().trim(),
      approver: 'Reporting Manager',
    });
    this.notification.show('Work From Home request submitted.', 'success');
    void this.router.navigateByUrl('/leave/request');
    */
  }

  private submitToApi(type: string, from: string, to: string, days: number, halfDay: boolean, reason: string, shift?: HalfDayShiftType): void {
    const dateError = this.leaveDateError(from, to, days, type as LeaveTypeCode);
    if (dateError) { this.validationError.set(dateError); this.notification.show(dateError, 'error'); return; }
    if (!reason.trim()) { this.validationError.set('Please provide a reason for your leave.'); this.notification.show('Please provide a reason for your leave.', 'error'); return; }
    this.submitting.set(true);
    this.leaveService.submit({leave_type:type, from_date:from, to_date:to, days, half_day:halfDay, half_day_shift:halfDay && shift ? shift.toUpperCase() as 'MORNING' | 'EVENING' : undefined, reason:reason.trim()}, (ok, errorMessage) => {
      this.submitting.set(false);
      if (!ok) { this.validationError.set(errorMessage || 'Unable to submit leave request.'); this.notification.show(errorMessage || 'Unable to submit leave request.', 'error'); return; }
      this.notification.show('Leave request submitted for approval.', 'success');
      void this.router.navigateByUrl('/leave/request');
    });
  }

  private leaveDateError(from: string, to: string, days: number, type: LeaveTypeCode): string {
    if (!from || !to) return '';
    if (from < this.minimumLeaveDate || to < this.minimumLeaveDate || (from === this.minimumLeaveDate && type !== 'SL')) {
      return 'Leave dates must be after today. Select a future date.';
    }
    if (to < from) return 'End date cannot be earlier than start date.';
    if (days <= 0) return 'The selected dates contain no working days.';
    if (days === 0.5 && this.isWeeklyOff(from)) return 'Half-day leave cannot be requested on a weekly off or public holiday.';
    if (type === 'SL' || days === 0.5) return '';
    const notice = days >= 2 ? 6 : 3;
    const start = this.parseIsoDate(from);
    const today = this.parseIsoDate(this.minimumLeaveDate);
    if (start && today && Math.round((start.getTime() - today.getTime()) / 86_400_000) < notice) {
      return days >= 2
        ? 'Leave requests for 2 or more days need at least 6 days’ notice.'
        : 'One-day leave requests need at least 3 days’ notice.';
    }
    return '';
  }

  private parseIsoDate(iso: string): Date | null {
    if (!iso) return null;
    const parts = iso.split('-').map(Number);
    if (parts.length !== 3 || parts.some(Number.isNaN)) return null;
    return new Date(parts[0], parts[1] - 1, parts[2]);
  }

  private countWorkingDays(fromIso: string, toIso: string, weeklyOffDays: string[], holidays: Set<string>): number {
    const start = this.parseIsoDate(fromIso);
    const end = this.parseIsoDate(toIso);
    if (!start || !end || end < start) return 0;

    let count = 0;
    const cursor = new Date(start);
    let safety = 0;
    while (cursor <= end && safety < 366) {
      const day = this.weekdayName(cursor.getDay());
      const dateKey = `${cursor.getFullYear()}-${String(cursor.getMonth() + 1).padStart(2, '0')}-${String(cursor.getDate()).padStart(2, '0')}`;
      if (!weeklyOffDays.includes(day) && !holidays.has(dateKey)) {
        count++;
      }
      cursor.setDate(cursor.getDate() + 1);
      safety++;
    }
    return count;
  }

  private isWeeklyOff(iso: string): boolean {
    const date = this.parseIsoDate(iso);
    return !!date && (this.leaveService.weeklyOffDays().includes(this.weekdayName(date.getDay())) || this.holidayDateSet().has(iso));
  }

  private weekdayName(jsDay: number): 'MONDAY'|'TUESDAY'|'WEDNESDAY'|'THURSDAY'|'FRIDAY'|'SATURDAY'|'SUNDAY' {
    return (['SUNDAY','MONDAY','TUESDAY','WEDNESDAY','THURSDAY','FRIDAY','SATURDAY'] as const)[jsDay];
  }

  private formatSingleDate(iso: string): string {
    const date = this.parseIsoDate(iso);
    if (!date) return iso;
    return date.toLocaleDateString('en-US', {
      month: 'short',
      day: '2-digit',
      year: 'numeric',
    });
  }

  private formatDateRange(fromIso: string, toIso: string): string {
    if (fromIso === toIso) {
      return this.formatSingleDate(fromIso);
    }
    const start = this.parseIsoDate(fromIso);
    const end = this.parseIsoDate(toIso);
    if (!start || !end) return `${fromIso} – ${toIso}`;
    const startText = start.toLocaleDateString('en-US', { month: 'short', day: '2-digit' });
    const endText = end.toLocaleDateString('en-US', {
      month: 'short',
      day: '2-digit',
      year: 'numeric',
    });
    return `${startText} – ${endText}`;
  }
}
