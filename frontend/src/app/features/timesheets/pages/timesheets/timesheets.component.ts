import {
  ChangeDetectionStrategy,
  Component,
  OnInit,
  computed,
  inject,
  signal,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import { DataTableComponent } from '../../../../shared/ui/data-table';
import { NotificationService } from '../../../../core/services/notification.service';
import {
  ManagerCorrectionRequestItem,
  TimesheetService,
  WeeklyTimesheetEntry,
  WeeklyTimesheetSummary,
} from '../../data-access/timesheet.service';

@Component({
  selector: 'app-timesheets',
  standalone: true,
  imports: [CommonModule, IconComponent, DataTableComponent],
  templateUrl: './timesheets.component.html',
  styleUrl: './timesheets.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class TimesheetsComponent implements OnInit {
  private readonly service = inject(TimesheetService);
  private readonly notification = inject(NotificationService);

  readonly activeTab = signal<'weekly' | 'corrections'>('weekly');
  readonly searchQuery = signal('');
  readonly weekStart = signal<Date>(this.currentMonday());
  readonly currentPage = signal(1);
  readonly pageSize = signal(25);

  readonly isLoading = signal(false);
  readonly loadError = signal('');
  readonly entries = signal<WeeklyTimesheetEntry[]>([]);
  readonly weeklyTotalItems = signal(0);
  readonly summary = signal<WeeklyTimesheetSummary>({
    total_employees: 0,
    present_today: 0,
    on_leave_or_absent: 0,
    auto_approved_count: 0,
    shortfall_count: 0,
    pending_corrections_count: 0,
  });

  readonly correctionRequests = signal<ManagerCorrectionRequestItem[]>([]);
  readonly correctionsTotalItems = signal(0);
  readonly correctionsPendingTotal = signal(0);
  readonly correctionsLoading = signal(false);
  readonly selectedRequestIds = signal<string[]>([]);
  readonly reviewBusy = signal(false);

  ngOnInit(): void {
    this.loadWeekly();
    this.loadCorrections();
  }

  private currentMonday(): Date {
    const d = new Date();
    const monday = new Date(d.getFullYear(), d.getMonth(), d.getDate());
    monday.setDate(monday.getDate() - ((monday.getDay() + 6) % 7));
    return monday;
  }

  loadWeekly(): void {
    const start = this.weekStart();
    const iso = `${start.getFullYear()}-${String(start.getMonth() + 1).padStart(2, '0')}-${String(start.getDate()).padStart(2, '0')}`;
    this.isLoading.set(true);
    this.loadError.set('');
    this.service
      .loadWeekly(iso, {
        notifyShortfalls: true,
        search: this.searchQuery(),
        page: this.activeTab() === 'weekly' ? this.currentPage() : 1,
        pageSize: this.pageSize(),
      })
      .subscribe({
        next: (res) => {
          const rows = res.data?.entries ?? [];
          this.entries.set(rows);
          this.weeklyTotalItems.set(res.data?.total ?? rows.length);
          if (res.data?.summary) {
            this.summary.set(res.data.summary);
          }
          if ((res.data?.newly_notified_shortfalls ?? 0) > 0) {
            this.notification.show(
              `Sent 9-hour shortfall notification to ${res.data.newly_notified_shortfalls} employee(s).`,
              'info'
            );
          }
          this.isLoading.set(false);
        },
        error: (err) => {
          this.entries.set([]);
          this.weeklyTotalItems.set(0);
          this.loadError.set(err.message || 'Could not load project team timesheets.');
          this.isLoading.set(false);
        },
      });
  }

  loadCorrections(): void {
    this.correctionsLoading.set(true);
    this.service
      .loadCorrectionRequests({
        search: this.searchQuery(),
        page: this.activeTab() === 'corrections' ? this.currentPage() : 1,
        pageSize: this.pageSize(),
      })
      .subscribe({
        next: (res) => {
          const list = res.data?.items ?? [];
          this.correctionRequests.set(list);
          this.correctionsTotalItems.set(res.data?.total ?? list.length);
          this.correctionsPendingTotal.set(
            res.data?.summary?.pending ??
              list.filter((r) => r.rawStatus === 'PENDING').length
          );
          this.selectedRequestIds.update((ids) =>
            ids.filter((id) => list.some((r) => r.id === id && r.rawStatus === 'PENDING'))
          );
          this.correctionsLoading.set(false);
        },
        error: () => {
          this.correctionsLoading.set(false);
        },
      });
  }

  readonly weekRangeLabel = computed(() => {
    const start = this.weekStart();
    const end = new Date(start);
    end.setDate(start.getDate() + 6);
    const fmt = (d: Date) =>
      d.toLocaleDateString('en-US', { month: 'short', day: '2-digit', year: 'numeric' });
    return `${fmt(start)} - ${fmt(end)}`;
  });

  readonly paginatedEntries = computed(() => this.entries());

  readonly paginatedCorrections = computed(() => this.correctionRequests());

  readonly pendingCorrectionsCount = computed(() => this.correctionsPendingTotal());

  readonly totalActiveTableItems = computed(() =>
    this.activeTab() === 'weekly'
      ? this.weeklyTotalItems()
      : this.correctionsTotalItems()
  );

  setTab(tab: 'weekly' | 'corrections'): void {
    if (this.activeTab() === tab) return;
    this.activeTab.set(tab);
    this.currentPage.set(1);
    if (tab === 'weekly') {
      this.loadWeekly();
    } else {
      this.loadCorrections();
    }
  }

  shiftWeek(deltaWeeks: number): void {
    this.weekStart.update((curr) => {
      const next = new Date(curr);
      next.setDate(curr.getDate() + deltaWeeks * 7);
      return next;
    });
    this.currentPage.set(1);
    this.loadWeekly();
  }

  onSearchChange(val: string): void {
    this.searchQuery.set(val);
    this.currentPage.set(1);
    if (this.activeTab() === 'weekly') {
      this.loadWeekly();
    } else {
      this.loadCorrections();
    }
  }

  onPageChange(page: number): void {
    this.currentPage.set(page);
    if (this.activeTab() === 'weekly') {
      this.loadWeekly();
    } else {
      this.loadCorrections();
    }
  }
  onPageSizeChange(size: number): void { this.pageSize.set(size); this.currentPage.set(1); if (this.activeTab() === 'weekly') this.loadWeekly(); else this.loadCorrections(); }

  isSelected(id: string): boolean {
    return this.selectedRequestIds().includes(id);
  }

  toggleSelect(id: string): void {
    this.selectedRequestIds.update((ids) =>
      ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]
    );
  }

  approveSingle(item: ManagerCorrectionRequestItem): void {
    if (this.reviewBusy()) return;
    this.reviewBusy.set(true);
    this.service.approveCorrectionRequest(item.id).subscribe({
      next: () => {
        this.reviewBusy.set(false);
        this.notification.show(
          `Approved correction for ${item.employeeName} (${item.displayDate}). Attendance updated.`,
          'success'
        );
        this.loadCorrections();
        this.loadWeekly();
      },
      error: (err) => {
        this.reviewBusy.set(false);
        this.notification.show(err.message || 'Approval failed.', 'error');
      },
    });
  }

  rejectSingle(item: ManagerCorrectionRequestItem): void {
    if (this.reviewBusy()) return;
    this.reviewBusy.set(true);
    this.service.rejectCorrectionRequest(item.id).subscribe({
      next: () => {
        this.reviewBusy.set(false);
        this.notification.show(
          `Rejected correction request from ${item.employeeName} (${item.displayDate}).`,
          'info'
        );
        this.loadCorrections();
      },
      error: (err) => {
        this.reviewBusy.set(false);
        this.notification.show(err.message || 'Rejection failed.', 'error');
      },
    });
  }

  approveSelected(): void {
    this.handleTopbarDecision('APPROVED');
  }

  rejectSelected(): void {
    this.handleTopbarDecision('REJECTED');
  }

  private handleTopbarDecision(decision: 'APPROVED' | 'REJECTED'): void {
    if (this.reviewBusy()) return;
    const pending = this.correctionRequests().filter((r) => r.rawStatus === 'PENDING');
    if (pending.length === 0) {
      this.notification.show('No pending attendance correction requests to review.', 'info');
      return;
    }

    if (this.activeTab() !== 'corrections') {
      this.activeTab.set('corrections');
      this.currentPage.set(1);
    }

    const selected = this.selectedRequestIds();
    const targets = selected.length > 0 ? selected : [pending[0].id];

    this.reviewBusy.set(true);
    this.service.bulkReviewCorrectionRequests(targets, decision).subscribe({
      next: (res) => {
        this.reviewBusy.set(false);
        const count = res.data?.length ?? targets.length;
        this.selectedRequestIds.set([]);
        this.notification.show(
          decision === 'APPROVED'
            ? `Approved ${count} correction request(s) and updated attendance.`
            : `Rejected ${count} correction request(s).`,
          decision === 'APPROVED' ? 'success' : 'info'
        );
        this.loadCorrections();
        this.loadWeekly();
      },
      error: (err) => {
        this.reviewBusy.set(false);
        this.notification.show(err.message || 'Could not process correction review.', 'error');
      },
    });
  }
}
