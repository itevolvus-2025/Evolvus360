import {
  ChangeDetectionStrategy,
  Component,
  OnInit,
  computed,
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
  private readonly leaveService = inject(LeaveService);
  private readonly notification = inject(NotificationService);

  readonly activeTab = signal<SessionTabType>('full-day');
  readonly validationError = signal('');

  // Tab 1: Full Day
  readonly fullDayLeaveType = signal<'Casual' | 'Sick' | 'Privilege'>('Casual');
  readonly fullDayFromDate = signal('2025-11-24');
  readonly fullDayToDate = signal('2025-11-26');
  readonly fullDayReason = signal('Attending scheduled personal family function.');

  readonly fullDayLeaveTypeOptions: DropdownOption[] = [
    { label: 'Casual Leave (CL) — Available: 12 Days', value: 'Casual' },
    { label: 'Sick Leave (SL) — Available: 08 Days', value: 'Sick' },
    { label: 'Privilege Leave (PL) — Available: 14 Days', value: 'Privilege' },
  ];

  // Tab 2: Half Day
  readonly halfDayLeaveType = signal<'Casual' | 'Sick' | 'Privilege'>('Casual');
  readonly halfDayDate = signal('2026-11-26');
  readonly selectedShift = signal<HalfDayShiftType>('morning');
  readonly halfDayReason = signal('Attending scheduled personal family function.');

  readonly halfDayLeaveTypeOptions: DropdownOption[] = [
    { label: 'Casual Leave (CL) — Available: 12.0 Days', value: 'Casual' },
    { label: 'Sick Leave (SL) — Available: 08.0 Days', value: 'Sick' },
    { label: 'Privilege Leave (PL) — Available: 14.0 Days', value: 'Privilege' },
  ];

  // Tab 3: Work From Home
  readonly wfhRequestType = signal('full-day-wfh');
  readonly wfhFromDate = signal('2026-11-19');
  readonly wfhToDate = signal('2026-11-19');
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
  readonly fullDayWorkingDays = computed(() =>
    this.countWorkingDays(this.fullDayFromDate(), this.fullDayToDate())
  );

  readonly halfDayWeekdayText = computed(() => {
    const raw = this.halfDayDate();
    const parsed = this.parseIsoDate(raw);
    if (!parsed) return 'Upcoming Working Day';
    const dayName = parsed.toLocaleDateString('en-US', { weekday: 'long' });
    const dayOfWeek = parsed.getDay();
    if (dayOfWeek === 0 || dayOfWeek === 6) {
      return `Weekend (${dayName})`;
    }
    return `Upcoming Working Day (${dayName})`;
  });

  readonly isHalfDayWeekend = computed(() => {
    const parsed = this.parseIsoDate(this.halfDayDate());
    if (!parsed) return false;
    const d = parsed.getDay();
    return d === 0 || d === 6;
  });

  readonly wfhWorkingDays = computed(() =>
    this.countWorkingDays(this.wfhFromDate(), this.wfhToDate())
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
    return `${dateLabel} (Standard shift: 09:30 AM – 06:30 PM IST)`;
  });

  ngOnInit(): void {
    const prefillType = this.route.snapshot.queryParamMap.get('type');
    if (prefillType === 'Casual' || prefillType === 'Sick' || prefillType === 'Privilege') {
      this.fullDayLeaveType.set(prefillType);
      this.halfDayLeaveType.set(prefillType);
    } else if (prefillType === 'Work From Home') {
      this.activeTab.set('wfh');
    }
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
      if (this.fullDayToDate() < this.fullDayFromDate()) {
        this.notification.show('End date cannot be earlier than start date.', 'error');
        return;
      }
      const days = Math.max(1, this.fullDayWorkingDays());
      this.leaveService.addLeaveApplication({
        leaveType: this.fullDayLeaveType(),
        dateRange: this.formatDateRange(this.fullDayFromDate(), this.fullDayToDate()),
        durationMeta: `${days} ${days > 1 ? 'Days' : 'Day'} • Full Day`,
        reason: this.fullDayReason().trim() || 'Full day leave application',
        approver: 'HR Manager',
      });
      this.notification.show('Full day leave request submitted.', 'success');
      void this.router.navigateByUrl('/leave/request');
      return;
    }

    if (tab === 'half-day') {
      if (!this.halfDayDate()) {
        this.notification.show('Please select a date for your half-day leave.', 'error');
        return;
      }
      const shiftLabel =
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
  }

  private parseIsoDate(iso: string): Date | null {
    if (!iso) return null;
    const parts = iso.split('-').map(Number);
    if (parts.length !== 3 || parts.some(Number.isNaN)) return null;
    return new Date(parts[0], parts[1] - 1, parts[2]);
  }

  private countWorkingDays(fromIso: string, toIso: string): number {
    const start = this.parseIsoDate(fromIso);
    const end = this.parseIsoDate(toIso);
    if (!start || !end || end < start) return 0;

    let count = 0;
    const cursor = new Date(start);
    let safety = 0;
    while (cursor <= end && safety < 366) {
      const day = cursor.getDay();
      if (day !== 0 && day !== 6) {
        count++;
      }
      cursor.setDate(cursor.getDate() + 1);
      safety++;
    }
    return count || 1;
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
