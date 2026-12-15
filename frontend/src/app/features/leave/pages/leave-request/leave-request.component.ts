import {
  ChangeDetectionStrategy,
  Component,
  HostListener,
  computed,
  inject,
  signal,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import { ButtonComponent } from '../../../../shared/ui/button/button.component';
import { DataTableComponent } from '../../../../shared/ui/data-table';
import { NotificationService } from '../../../../core/services/notification.service';
import { AuthService } from '../../../../core/services/auth.service';
import { LeaveApplicationRecord, LeaveService } from '../../data-access/leave.service';

export interface LeaveSummaryCard {
  key: string;
  count: string;
  meta: string;
  label: string;
  icon: string;
  iconColor: string;
  iconBg: string;
}

export interface UpcomingHolidayItem {
  id: string;
  month: string;
  day: string;
  title: string;
  subtitle: string;
  badge: string;
  theme: 'amber' | 'green' | 'blue';
}

export interface LeavePolicyRuleItem {
  id: string;
  title: string;
  description: string;
  icon: string;
  iconColor: string;
}

@Component({
  selector: 'app-leave-request',
  standalone: true,
  imports: [
    CommonModule,
    IconComponent,
    ButtonComponent,
    DataTableComponent,
  ],
  templateUrl: './leave-request.component.html',
  styleUrl: './leave-request.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LeaveRequestComponent {
  readonly leaveService = inject(LeaveService);
  private readonly notification = inject(NotificationService);
  readonly auth = inject(AuthService);
  constructor() { this.leaveService.loadMine(1, 25); }

  readonly summaryCardConfig = [
    {key:'casual', icon:'umbrella', iconColor:'#3B82F6', iconBg:'#EFF6FF'},
    {key:'privilege', icon:'calendar-check', iconColor:'#7C3AED', iconBg:'#F3E8FF'},
    {key:'approved', icon:'check-circle', iconColor:'#16A34A', iconBg:'#ECFDF5'},
    {key:'available', icon:'calendar-clock', iconColor:'#0D9488', iconBg:'#ECFEFF'},
  ];
  readonly summaryCards = computed(() => {
    const balances = this.leaveService.balances();
    const requests = this.leaveApplications();
    const cl = balances.find(x => x.leave_type === 'CL');
    const pl = balances.find(x => x.leave_type === 'PL');
    const approved = requests.filter(x => x.status === 'Approved').length;
    // The employee summary exposes CL and PL individually. Do not include
    // other configured/legacy balance rows that have no card in this view.
    const available = (cl?.available ?? 0) + (pl?.available ?? 0);
    return [
      {...this.summaryCardConfig[0], count: String(cl?.available ?? 0), meta: `${cl?.consumed ?? 0} consumed`, label: 'Casual Leave (CL)'},
      {...this.summaryCardConfig[1], count: String(pl?.available ?? 0), meta: `${pl?.consumed ?? 0} consumed`, label: 'Privilege Leave (PL)'},
      {...this.summaryCardConfig[2], count: String(approved), meta: 'Approved requests', label: 'Approved Leaves'},
      {...this.summaryCardConfig[3], count: String(available), meta: 'Available balance', label: 'Available Leaves'},
    ];
  });

  /* readonly upcomingHolidays: UpcomingHolidayItem[] = [
    {
      id: 'hol-1',
      month: 'NOV',
      day: '12',
      title: 'Diwali / Deepavali',
      subtitle: 'National Festival Holiday • Thursday',
      badge: 'Mandatory',
      theme: 'amber',
    },
    {
      id: 'hol-2',
      month: 'DEC',
      day: '25',
      title: 'Christmas Day',
      subtitle: 'Public Holiday • Friday',
      badge: 'Long W/E',
      theme: 'green',
    },
    {
      id: 'hol-3',
      month: 'JAN',
      day: '01',
      title: "New Year's Day 2027",
      subtitle: 'Company Declared Off • Friday',
      badge: 'Holiday',
      theme: 'blue',
    },
  ]; */

  // Dummy Leave Policy Rules
  readonly leavePolicyRules: LeavePolicyRuleItem[] = [];
  /* readonly leavePolicyRules: LeavePolicyRuleItem[] = [
    {
      id: 'rule-1',
      title: 'Notice Period:',
      description:
        'Apply > 3 days in advance for PL; casual leave requires at least 24h prior notification.',
      icon: 'bell',
      iconColor: '#2563EB',
    },
    {
      id: 'rule-2',
      title: 'Medical Proof:',
      description:
        'Doctor certificate mandatory for sick leave extending beyond 2 consecutive working days.',
      icon: 'file-text',
      iconColor: '#D97706',
    },
    {
      id: 'rule-3',
      title: 'Carry-Over Limit:',
      description:
        'Maximum 8 days of unused PL can roll over to FY 2027. Remaining balance is encashed.',
      icon: 'refresh-cw',
      iconColor: '#059669',
    },
  ]; */

  // Shared Leave Applications & History
  readonly leaveApplications = this.leaveService.leaveApplications;

  // Table Filter & Pagination state
  readonly filterOptions = ['All', 'Pending Approval', 'Approved', 'Rejected'] as const;
  readonly selectedStatusFilter = signal<string>('All');
  readonly showFilterMenu = signal(false);
  readonly currentPage = signal(1);
  readonly pageSize = signal(25);

  readonly filteredRequests = computed(() => {
    const filter = this.selectedStatusFilter();
    const list = this.leaveApplications();
    if (filter === 'All') return list;
    const statusByFilter: Record<string, LeaveApplicationRecord['status']> = {
      'Pending Approval': 'Pending Approval',
      Approved: 'Approved',
      Rejected: 'Rejected',
    };
    const expectedStatus = statusByFilter[filter];
    return list.filter((item) => item.status === expectedStatus);
  });

  readonly paginatedRequests = computed(() => {
    const start = (this.currentPage() - 1) * this.pageSize();
    return this.filteredRequests().slice(start, start + this.pageSize());
  });

  // View Details Modal state
  readonly selectedRequest = signal<LeaveApplicationRecord | null>(null);

  @HostListener('document:click')
  onDocumentClick(): void {
    if (this.showFilterMenu()) {
      this.showFilterMenu.set(false);
    }
  }

  toggleFilterMenu(event: Event): void {
    event.stopPropagation();
    this.showFilterMenu.update((open) => !open);
  }

  onPageSizeChange(size: number): void { this.pageSize.set(size); this.currentPage.set(1); this.leaveService.loadMine(1, size); }
  onPageChange(page: number): void { this.currentPage.set(page); this.leaveService.loadMine(page, this.pageSize()); }

  applyStatusFilter(status: string): void {
    this.selectedStatusFilter.set(status);
    this.currentPage.set(1);
    this.showFilterMenu.set(false);
  }

  cancelRequest(item: LeaveApplicationRecord): void {
    if (item.status !== 'Pending Approval') return;
    if (!window.confirm('Cancel this pending leave request?')) return;
    this.leaveService.cancel(item.id, ok => this.notification.show(ok ? 'Leave cancellation recorded.' : 'Unable to cancel leave request.', ok ? 'success' : 'error'));
  }

  viewRequest(item: LeaveApplicationRecord): void {
    this.selectedRequest.set(item);
  }

  closeViewModal(): void {
    this.selectedRequest.set(null);
  }

  downloadPdf(section: string): void {
    if (section !== 'Upcoming Holidays') {
      this.notification.show(`${section} PDF download is not available yet.`, 'info');
      return;
    }

    const holidays = this.leaveService.holidays()
      .map((holiday) => ({
        name: holiday.name || 'Public holiday',
        start: new Date(`${holiday.date}T00:00:00`),
        end: new Date(`${holiday.end_date || holiday.date}T00:00:00`),
      }))
      .filter((holiday) => !Number.isNaN(holiday.start.getTime()) && !Number.isNaN(holiday.end.getTime()))
      .sort((a, b) => a.start.getTime() - b.start.getTime());

    if (!holidays.length) {
      this.notification.show('No holidays are configured for the current leave policy.', 'info');
      return;
    }

    const escapeHtml = (value: string) => value.replace(/[&<>"']/g, (char) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[char]!);
    const dateLabel = (date: Date) => date.toLocaleDateString('en-IN', {
      day: '2-digit', month: 'short', year: 'numeric',
    });
    const rows = holidays.map((holiday, index) => {
      const range = holiday.start.toDateString() === holiday.end.toDateString()
        ? dateLabel(holiday.start)
        : `${dateLabel(holiday.start)} – ${dateLabel(holiday.end)}`;
      const dayCount = Math.max(1, Math.round((holiday.end.getTime() - holiday.start.getTime()) / 86400000) + 1);
      return `<tr><td class="number">${String(index + 1).padStart(2, '0')}</td><td class="holiday-name">${escapeHtml(holiday.name)}</td><td>${range}</td><td class="days">${dayCount} ${dayCount === 1 ? 'day' : 'days'}</td></tr>`;
    }).join('');
    const yearLabel = holidays.map((holiday) => holiday.start.getFullYear()).filter((year, index, all) => all.indexOf(year) === index).join(' / ');
    const logoUrl = new URL('assets/images/EvolvusLogo.png', document.baseURI).href;
    const printWindow = window.open('', '_blank', 'width=900,height=700');
    if (!printWindow) {
      this.notification.show('Allow pop-ups to download the holiday calendar PDF.', 'error');
      return;
    }
    printWindow.document.write(`<!doctype html><html><head><meta charset="utf-8"><title>Holiday Calendar ${escapeHtml(yearLabel)}</title><style>
      @page{size:A4;margin:16mm}*{box-sizing:border-box}html,body{margin:0;padding:0;font-family:Arial,Helvetica,sans-serif;color:#1f2937;background:#fff;-webkit-print-color-adjust:exact;print-color-adjust:exact}
      .document{width:100%;max-width:100%;padding:8px 0}.header{display:flex;align-items:center;justify-content:space-between;gap:28px;padding:12px 0 22px;border-bottom:3px solid #1769aa}.brand{display:block;width:190px;height:auto;max-height:68px;object-fit:contain;object-position:left center}.heading{text-align:right}.eyebrow{font-size:9px;letter-spacing:1.5px;text-transform:uppercase;color:#64748b;font-weight:700}
      h1{margin:7px 0 5px;font-size:26px;line-height:1.2;color:#153b5b}.subtitle{font-size:11px;color:#64748b}.meta{display:flex;justify-content:space-between;align-items:center;margin:22px 0 13px;padding:12px 15px;background:#f1f7fc;border:1px solid #dceaf5;border-radius:6px;color:#43566a;font-size:11px}.meta strong{color:#153b5b}
      table{width:100%;border-collapse:collapse;font-size:12px}thead{background:#e8f1f8;color:#244b6b;text-transform:uppercase;font-size:9px;letter-spacing:.7px}th,td{text-align:left;padding:14px 15px;border-bottom:1px solid #dce5ed}th{font-weight:700}tbody tr:nth-child(even){background:#f8fafc}.number{color:#718096;width:52px}.holiday-name{font-weight:700;color:#1e3a50}.days{white-space:nowrap;color:#43566a}
      .footer{margin-top:28px;padding-top:13px;border-top:1px solid #dce5ed;color:#718096;font-size:9px;line-height:1.5}.print{margin-top:18px;padding:10px 18px;background:#1769aa;color:#fff;border:0;border-radius:5px;font-size:12px;font-weight:700;cursor:pointer}@media print{.print{display:none}.meta,thead{print-color-adjust:exact;-webkit-print-color-adjust:exact}}
    </style></head><body><main class="document"><header class="header"><img class="brand" src="${logoUrl}" alt="Evolvus 360"><div class="heading"><div class="eyebrow">Leave &amp; holiday calendar</div><h1>Holiday Calendar</h1><div class="subtitle">${escapeHtml(yearLabel)} · Company holidays and scheduled closures</div></div></header><div class="meta"><span><strong>${holidays.length}</strong> ${holidays.length === 1 ? 'holiday' : 'holidays'} in this calendar</span><span>Prepared ${escapeHtml(new Date().toLocaleDateString('en-IN', { day: '2-digit', month: 'long', year: 'numeric' }))}</span></div><table><thead><tr><th>#</th><th>Holiday</th><th>Date</th><th>Duration</th></tr></thead><tbody>${rows}</tbody></table><div class="footer">Holiday dates are based on the active leave policy. Please refer to company announcements for any updates.</div><button class="print" onclick="window.print()">Save as PDF</button></main><script>const logo=document.querySelector('.brand');const startPrint=()=>setTimeout(()=>window.print(),700);if(logo.complete&&logo.naturalWidth>0)startPrint();else{logo.onload=startPrint;logo.onerror=startPrint}</script></body></html>`);
    printWindow.document.close();
  }
}
