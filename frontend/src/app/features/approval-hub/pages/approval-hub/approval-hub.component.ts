import {
  ChangeDetectionStrategy,
  Component,
  OnDestroy,
  OnInit,
  computed,
  effect,
  inject,
  signal,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router } from '@angular/router';
import { NotificationService } from '../../../../core/services/notification.service';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import { DropdownComponent } from '../../../../shared/ui/dropdown';
import {
  ApprovalHubService,
  ApprovalItem,
  ApprovalDetails,
  ReviewDocument,
} from '../../data-access/approval-hub.service';

export type FilterOption =
  | 'Pending Only'
  | 'All Requests'
  | 'Employee Onboarding'
  | 'Leaves & Time-off'
  | 'Attendance Corrections'
  | 'Authorized'
  | 'Rejected';

@Component({
  selector: 'app-approval-hub',
  standalone: true,
  imports: [CommonModule, FormsModule, IconComponent, DropdownComponent],
  templateUrl: './approval-hub.component.html',
  styleUrl: './approval-hub.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ApprovalHubComponent implements OnInit, OnDestroy {
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly notification = inject(NotificationService);
  readonly approvalService = inject(ApprovalHubService);

  constructor() {
    effect(() => {
      const details = this.approvalService.reviewDetails();
      this.companyEmailInput.set(details?.employment?.company_email || '');
      this.companyEmailError.set('');
    });
  }

  formatPersonName(value: string | undefined): string {
    return (value || '').trim().toLocaleLowerCase()
      .replace(/\b([\p{L}])/gu, (letter) => letter.toLocaleUpperCase());
  }

  readonly filterOptions: FilterOption[] = [
    'Pending Only',
    'Employee Onboarding',
    'Leaves & Time-off',
    'Attendance Corrections',
    'Authorized',
    'Rejected',
    'All Requests',
  ];

  // KPI Metrics signals
  readonly totalPending = this.approvalService.totalPending;
  readonly onboardingCount = this.approvalService.employeeOnboardingCount;
  readonly leavesCount = this.approvalService.leavesCount;
  readonly authorizedCount = this.approvalService.authorizedCount;
  readonly totalCount = this.approvalService.totalCount;

  // Search & Filter State
  readonly searchQuery = signal('');
  readonly selectedFilter = signal<FilterOption>('Pending Only');
  readonly isFilterOpen = signal(false);
  private searchDebounceTimer: any = null;
  private approvalRefreshTimer: ReturnType<typeof setInterval> | null = null;

  // Rejection Reason Modal
  readonly isRejectModalOpen = signal(false);
  readonly rejectTargetId = signal<string | number | null>(null);
  readonly rejectReason = signal('Please review and correct the submitted onboarding details.');

  // Editable Company Email on Review Page
  readonly companyEmailInput = signal('');
  readonly companyEmailError = signal('');
  readonly savedCompanyEmail = computed(() =>
    (this.approvalService.reviewDetails()?.employment?.company_email || '').trim().toLowerCase(),
  );
  readonly canEditCompanyEmail = computed(() => {
    const details = this.approvalService.reviewDetails();
    return (
      !!details &&
      details.onboarding_status !== 'APPROVED' &&
      details.profile_status !== 'APPROVED'
    );
  });
  readonly hasUnsavedCompanyEmail = computed(
    () => this.companyEmailInput().trim().toLowerCase() !== this.savedCompanyEmail(),
  );
  readonly canSaveCompanyEmail = computed(() => {
    const email = this.companyEmailInput().trim();
    return (
      this.canEditCompanyEmail() &&
      this.isValidEmail(email) &&
      this.hasUnsavedCompanyEmail()
    );
  });

  private isValidEmail(value: string): boolean {
    return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value);
  }

  onCompanyEmailChange(value: string): void {
    this.companyEmailInput.set(value);
    this.companyEmailError.set('');
  }

  saveCompanyEmail(): void {
    const details = this.approvalService.reviewDetails();
    if (!details || !this.canEditCompanyEmail()) return;
    const trimmed = this.companyEmailInput().trim().toLowerCase();
    if (!trimmed) {
      this.companyEmailError.set('Company email is required.');
      return;
    }
    if (!this.isValidEmail(trimmed)) {
      this.companyEmailError.set('Enter a valid company email address.');
      return;
    }
    this.approvalService.updateCompanyEmail(
      details.employee_id || details.id,
      trimmed,
      (saved) => {
        this.companyEmailInput.set(saved);
        this.companyEmailError.set('');
      },
      (message) => {
        this.companyEmailError.set(message);
      },
    );
  }

  ngOnInit(): void {
    this.approvalService.loadApprovals(this.selectedFilter(), this.searchQuery());
    this.approvalRefreshTimer = setInterval(() => this.approvalService.refreshApprovals(), 15000);
    this.route.paramMap.subscribe((params) => {
      const idParam = params.get('id');
      if (idParam) {
        this.approvalService.review(idParam);
      } else {
        this.approvalService.closeReview();
      }
    });
  }

  ngOnDestroy(): void {
    if (this.searchDebounceTimer) {
      clearTimeout(this.searchDebounceTimer);
    }
    if (this.approvalRefreshTimer) clearInterval(this.approvalRefreshTimer);
  }

  onRequestsScroll(event: Event): void {
    if (!this.approvalService.hasMoreApprovals() || this.approvalService.isLoadingMore()) return;
    const scroller = event.currentTarget as HTMLElement;
    if (scroller.scrollTop + scroller.clientHeight >= scroller.scrollHeight - 240) {
      this.approvalService.loadMoreApprovals();
    }
  }

  onSearchInput(value: string): void {
    this.searchQuery.set(value);
    if (this.searchDebounceTimer) {
      clearTimeout(this.searchDebounceTimer);
    }
    this.searchDebounceTimer = setTimeout(() => {
      this.approvalService.loadApprovals(this.selectedFilter(), this.searchQuery());
    }, 300);
  }

  clearSearch(): void {
    this.searchQuery.set('');
    if (this.searchDebounceTimer) {
      clearTimeout(this.searchDebounceTimer);
    }
    this.approvalService.loadApprovals(this.selectedFilter(), '');
  }

  /** Filtered list based on status filter and search query */
  readonly filteredItems = computed<ApprovalItem[]>(() => {
    let list = this.approvalService.items();
    const filter = this.selectedFilter();
    const query = this.searchQuery().trim().toLowerCase();

    // 1. Status Filter
    if (filter === 'Pending Only') {
      list = list.filter((item) => item.status === 'Pending');
    } else if (filter === 'Authorized') {
      list = list.filter((item) => item.status === 'Authorized');
    } else if (filter === 'Rejected') {
      list = list.filter((item) => item.status === 'Rejected');
    } else if (filter === 'Employee Onboarding') {
      list = list.filter((item) => item.type === 'EMPLOYEE ONBOARDING');
    } else if (filter === 'Leaves & Time-off') {
      list = list.filter((item) => item.type === 'LEAVES & TIME-OFF');
    } else if (filter === 'Attendance Corrections') {
      list = list.filter((item) => item.type === 'ATTENDANCE CORRECTION');
    }

    // 2. Search Query (instant client-side filtering)
    if (query) {
      list = list.filter(
        (item) =>
          item.title.toLowerCase().includes(query) ||
          item.description.toLowerCase().includes(query) ||
          (item.employeeName && item.employeeName.toLowerCase().includes(query)) ||
          item.department.toLowerCase().includes(query) ||
          item.assignedRole.toLowerCase().includes(query)
      );
    }

    return list;
  });

  toggleFilterDropdown(): void {
    this.isFilterOpen.update((open) => !open);
  }

  setFilter(option: FilterOption): void {
    this.selectedFilter.set(option);
    this.isFilterOpen.set(false);
    this.approvalService.loadApprovals(option, this.searchQuery());
  }

  authorize(id: string | number): void {
    this.approvalService.authorize(id);
  }

  openRejectDialog(id: string | number): void {
    this.rejectTargetId.set(id);
    this.rejectReason.set('Please review and re-upload the banking and identification documents.');
    this.isRejectModalOpen.set(true);
  }

  closeRejectDialog(): void {
    this.isRejectModalOpen.set(false);
    this.rejectTargetId.set(null);
  }

  confirmReject(): void {
    const id = this.rejectTargetId();
    const reason = this.rejectReason().trim() || 'Please correct the submitted profile details.';
    if (id) {
      this.approvalService.reject(id, reason);
      void this.router.navigate(['/approval-hub']);
    }
    this.closeRejectDialog();
  }

  review(id: string | number): void {
    this.approvalService.review(id);
    void this.router.navigate(['/approval-hub', id]);
  }

  closeReview(): void {
    this.approvalService.closeReview();
    void this.router.navigate(['/approval-hub']);
  }

  approveReviewed(): void {
    const details = this.approvalService.reviewDetails();
    if (!details || this.approvalService.approving()) return;
    if (this.canEditCompanyEmail()) {
      const trimmed = this.companyEmailInput().trim().toLowerCase();
      if (!trimmed) {
        const message = 'Company email is required before approval.';
        this.companyEmailError.set(message);
        this.notification.show(
          'Company email is required before approving and sending credentials.',
          'error',
        );
        return;
      }
      if (!this.isValidEmail(trimmed)) {
        const message = 'Enter a valid company email address.';
        this.companyEmailError.set(message);
        this.notification.show(
          'Enter a valid company email address before approving.',
          'error',
        );
        return;
      }
      this.approvalService.authorize(
        details.employee_id || details.id,
        trimmed,
        () => {
          void this.router.navigate(['/approval-hub']);
        },
        (message) => {
          this.companyEmailError.set(message);
        },
      );
      return;
    }
    this.approvalService.authorize(details.employee_id || details.id, undefined, () => {
      void this.router.navigate(['/approval-hub']);
    });
  }

  rejectReviewed(): void {
    const details = this.approvalService.reviewDetails();
    if (details) {
      this.openRejectDialog(details.employee_id || details.id);
    }
  }

  isApprovedRequest(): boolean {
    const review = this.approvalService.reviewDetails();
    return review?.onboarding_status?.toUpperCase() === 'APPROVED'
      || review?.profile_status?.toUpperCase() === 'APPROVED';
  }

  currentCredentialAction(): 'retry' | 'resend' | null {
    const review = this.approvalService.reviewDetails();
    if (!review || !this.isApprovedRequest() || !this.approvalService.canManageCredentials()) return null;
    const item = this.approvalService.items().find(
      (candidate) => String(candidate.id) === String(review.employee_id || review.id),
    );
    if (!item?.temporaryPasswordUnused) return null;
    if (item.credentialEmailStatus === 'FAILED' && item.credentialEmailRecipientMatches) return 'retry';
    return item.canResendCredentials ? 'resend' : null;
  }

  resendOrRetryCurrentCredentials(): void {
    const review = this.approvalService.reviewDetails();
    if (!review) return;
    const id = review.employee_id || review.id;
    const action = this.currentCredentialAction();
    if (action === 'retry') {
      this.approvalService.retryEmail(id, 'approval');
    } else if (action === 'resend') {
      this.resendCredentials(id);
    }
  }

  downloadDocument(employeeId: string | number, documentId: string | number): void {
    this.approvalService.downloadDocument(employeeId, documentId);
  }

  downloadReviewDoc(employeeId: string | number, doc: ReviewDocument | null): void {
    if (doc) {
      this.approvalService.downloadDocument(employeeId, doc.id);
    }
  }

  retryEmail(id: string | number, event: 'approval' | 'rejection' | string): void {
    this.approvalService.retryEmail(id, event);
  }

  resendCredentials(id: string | number): void {
    const confirmed = window.confirm(
      'Send a new temporary password to the employee personal email? The company email remains the login ID. This replaces the previous temporary password and can only be done once.'
    );
    if (confirmed) this.approvalService.resendCredentials(id);
  }

  retryInvitation(id: string | number): void {
    this.approvalService.retryInvitation(id);
  }

  sendInvitation(item: ApprovalItem): void {
    const id = item.userId || item.id;
    this.approvalService.sendInvitation(id);
  }

  getInitials(name?: string): string {
    if (!name?.trim()) return '';
    const parts = name.trim().split(/\s+/).filter(Boolean);
    if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
    return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
  }

  formatFileSize(bytes?: number): string {
    if (!bytes || bytes <= 0) return '';
    if (bytes < 1024 * 1024) {
      return (bytes / 1024).toFixed(1) + ' KB';
    }
    return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
  }

  formatMobileNumber(value?: string): string {
    if (!value) return '—';
    return value.trim().replace(/^\+\s*91[\s()-]*/, '').replace(/\D/g, '') || '—';
  }

  getReviewDoc(docs?: ReviewDocument[], type?: string): ReviewDocument | null {
    if (!docs || !Array.isArray(docs) || !type) return null;
    return docs.find((d) => d.document_type === type) || null;
  }

  formatDisplayDate(val?: string): string {
    if (!val) return '—';
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(val);
    if (match) return `${match[3]}-${match[2]}-${match[1]}`;
    return val;
  }

  calculateCompletion(review: ApprovalDetails): { percent: number; remaining: number } {
    const prof = review.profile;
    if (!prof) return { percent: 0, remaining: 11 };
    const mandatoryFields = [
      prof.date_of_birth,
      prof.gender,
      prof.mobile_number,
      prof.aadhaar_number,
      prof.pan_number,
      prof.emergency_contact_name,
      prof.emergency_contact_phone,
      prof.emergency_contact_relation,
      prof.bank_name,
      prof.account_number,
      prof.ifsc_code,
    ];
    const filledCount = mandatoryFields.filter(Boolean).length;
    const totalMandatory = mandatoryFields.length;
    const remaining = Math.max(0, totalMandatory - filledCount);
    const percent = Math.min(100, Math.round((filledCount / totalMandatory) * 100));
    return { percent, remaining };
  }
}
