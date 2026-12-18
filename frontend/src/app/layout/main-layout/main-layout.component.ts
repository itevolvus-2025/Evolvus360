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
import {
  Router,
  RouterLink,
  RouterLinkActive,
  RouterOutlet,
  NavigationEnd,
} from '@angular/router';
import { filter } from 'rxjs/operators';
import { AuthService } from '../../core/services/auth.service';
import { ThemeService } from '../../core/services/theme.service';
import { NotificationDropdownComponent } from '../../shared/components/notification-dropdown/notification-dropdown.component';
import { LogoutModalComponent } from '../../shared/components/logout-modal/logout-modal.component';
import { IconComponent } from '../../shared/ui/icon/icon.component';
import { ButtonComponent } from '../../shared/ui/button/button.component';
import { SessionManagementService } from '../../features/session-management/data-access/session-management.service';
import { NoticeBoardService } from '../../features/notice-board/data-access/notice-board.service';

export type SubpageActionType =
  | 'none'
  | 'user-create'
  | 'role-create'
  | 'user-add'
  | 'user-edit'
  | 'role-add'
  | 'role-edit'
  | 'approval-review'
  | 'leave-apply'
  | 'leave-apply-form'
  | 'leave-policy'
  | 'employee-attendance-upload'
  | 'my-attendance-correction'
  | 'timesheet-approval'
  | 'project-create'
  | 'project-add'
  | 'project-edit'
  | 'notice-manage'
  | 'notice-manage-detail'
  | 'notice-employee';

interface WorkspaceNavItem {
  label: string;
  path: string;
  icon: string;
  permission: string[];
}

interface PageState {
  isSubpage: boolean;
  parentLabel?: string;
  parentPath?: string;
  currentLabel?: string;
  title?: string;
  subtitle: string;
  actionType: SubpageActionType;
  actionLabel?: string;
  actionRoute?: string;
}

@Component({
  selector: 'app-main-layout',
  standalone: true,
  imports: [
    RouterOutlet,
    RouterLink,
    RouterLinkActive,
    NotificationDropdownComponent,
    LogoutModalComponent,
    IconComponent,
    ButtonComponent,
  ],
  templateUrl: './main-layout.component.html',
  styleUrl: './main-layout.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class MainLayoutComponent implements OnInit, OnDestroy {
  readonly auth = inject(AuthService);
  readonly theme = inject(ThemeService);
  readonly sessionService = inject(SessionManagementService);
  readonly noticeBoardService = inject(NoticeBoardService);
  private readonly router = inject(Router);

  /** Whether the sidebar is collapsed */
  readonly collapsed = signal(false);

  /** Active child component mounted in <router-outlet> for action delegation */
  private readonly activeChildComponent = signal<any>(null);

  /** Dynamic user profile display based on authenticated user session */
  readonly userName = computed(() => {
    const u = this.auth.user();
    if (u?.name && u.name.trim().length > 0) return u.name;
    if (u?.email) {
      const prefix = u.email.split('@')[0];
      return prefix.charAt(0).toUpperCase() + prefix.slice(1);
    }
    return 'User';
  });
  readonly userRole = computed(() => this.auth.user()?.role || '');
  readonly userInitials = computed(() => {
    const name = this.userName().trim();
    if (!name || name === 'User') return 'U';
    const parts = name.split(/\s+/);
    if (parts.length >= 2 && parts[0] && parts[1]) {
      return (parts[0][0] + parts[1][0]).toUpperCase();
    }
    return name.substring(0, Math.min(2, name.length)).toUpperCase();
  });

  /** Maps assigned backend menus to frontend routes; menu visibility is independent of permissions. */
  readonly allNavItems: WorkspaceNavItem[] = [
    { label: 'Dashboard', path: '/dashboard', icon: 'grid-dashboard', permission: ['reports.view'] },
    {
      label: 'Role Management',
      path: '/administration',
      icon: 'role-management',
      permission: ['roles.manage'],
    },
    { label: 'Users Management', path: '/users', icon: 'users', permission: ['employees.view'] },
    { label: 'Approval Hub', path: '/approval-hub', icon: 'approval-hub', permission: ['employees.approvals.view', 'leave.approvals.decide'] },
    { label: 'Project Management', path: '/projects', icon: 'folder', permission: ['projects.view'] },
    { label: 'Leave Request', path: '/leave/request', icon: 'calendar-plus', permission: ['leave.self.view'] },
    { label: 'Leave Management', path: '/leave', icon: 'calendar', permission: ['leave.admin.view'] },
    { label: 'My Attendance', path: '/my-attendance', icon: 'my-attendance', permission: ['employees.self.view', 'attendance.self.view'] },
    { label: 'Employee Attendance', path: '/employee-attendance', icon: 'employee-attendance', permission: ['employees.view', 'attendance.team.view'] },
    { label: 'Employee Timesheet', path: '/timesheets', icon: 'clock', permission: ['employees.view', 'projects.view', 'timesheets.view'] },
    { label: 'Session Management', path: '/session-management', icon: 'session', permission: ['employees.self.view', 'sessions.self.view', 'employees.view'] },
    { label: 'Reports', path: '/reports', icon: 'chart-bars', permission: ['reports.view'] },
    { label: 'Notice Board', path: '/notice-board', icon: 'notice-board', permission: ['notices.manage', 'notices.project.manage', 'notices.view'] },
  ];

  /** Sidebar entries are taken from role-assigned menus; permissions gate routes and API operations. */
  readonly workspaceNav = computed(() => {
    const menus = this.auth.user()?.menus ?? [];
    const normalize = (value: string) => value.toLowerCase().replace(/\bmanagement\b/g, '').replace(/[^a-z0-9]/g, '').replace(/s$/, '');
    const assignedItems = [...menus].sort((a, b) => a.seq_no - b.seq_no).flatMap((menu) => {
      const route = this.allNavItems.find((item) => normalize(item.label) === normalize(menu.menu_name));
      return route && this.auth.hasAnyPermission(route.permission) ? [{ ...route, label: menu.menu_name }] : [];
    });
    // Super Admin receives the leave admin permission; keep its manager menu
    // available even if a legacy RoleMenu assignment was lost before migration.
    const hasLeaveManagement = assignedItems.some((item) => item.path === '/leave');
    if (!hasLeaveManagement && this.auth.hasPermission('leave.admin.view')) {
      const leaveRoute = this.allNavItems.find((item) => item.path === '/leave');
      if (leaveRoute) assignedItems.push(leaveRoute);
    }
    const hasNoticeBoard = assignedItems.some((item) => item.path === '/notice-board');
    if (!hasNoticeBoard && this.auth.hasAnyPermission(['notices.manage', 'notices.project.manage', 'notices.view'])) {
      const noticeRoute = this.allNavItems.find((item) => item.path === '/notice-board');
      if (noticeRoute) assignedItems.push(noticeRoute);
    }
    return assignedItems;
  });

  readonly currentUrl = signal(this.router.url);

  constructor() {
    this.router.events
      .pipe(filter((event) => event instanceof NavigationEnd))
      .subscribe((event) => {
        this.currentUrl.set((event as NavigationEnd).urlAfterRedirects);
        this.redirectIfNoAccess();
      });

    effect(() => {
      if (this.auth.user()) {
        this.noticeBoardService.startNotificationPolling(45000);
      } else {
        this.noticeBoardService.resetNotifications();
      }
    });
  }

  ngOnInit(): void {
    this.redirectIfNoAccess();
    if (this.auth.isAuthenticated()) {
      this.sessionService.loadState();
    }
  }

  ngOnDestroy(): void {
    this.noticeBoardService.stopNotificationPolling();
  }

  private redirectIfNoAccess(): void {
    const current = (this.router.url || '').split('?')[0].split('#')[0];
    if (current === '/dashboard' || current === '' || current === '/') {
      const allowed = this.workspaceNav();
      const hasDashboard = allowed.some((item) => item.path === '/dashboard');
      if (!hasDashboard && allowed.length > 0) {
        void this.router.navigateByUrl(allowed[0].path);
      }
    }
  }

  readonly pageState = computed<PageState>(() => {
    const url = this.currentUrl().split('?')[0].split('#')[0];

    // 1. Subpage: Add User
    if (url === '/users/new' || url === '/employees/new') {
      return {
        isSubpage: true,
        parentLabel: 'User Management',
        parentPath: '/users',
        currentLabel: 'Create User',
        subtitle: 'Manage enterprise access privileges and identity profiles.',
        actionType: 'user-add',
      };
    }

    // 2. Subpage: Edit User
    if (
      url.startsWith('/users/edit/') ||
      url.match(/^\/users\/\d+\/edit$/) ||
      url.startsWith('/employees/edit/') ||
      url.match(/^\/employees\/\d+\/edit$/)
    ) {
      return {
        isSubpage: true,
        parentLabel: 'User Management',
        parentPath: '/users',
        currentLabel: 'Edit user',
        subtitle: 'Manage enterprise access privileges and identity profiles.',
        actionType: 'user-edit',
      };
    }

    // 3. Subpage: Add Role
    if (url === '/administration/roles/new') {
      return {
        isSubpage: true,
        parentLabel: 'Role Management',
        parentPath: '/administration',
        currentLabel: 'Add role',
        subtitle: 'Create and maintain roles',
        actionType: 'role-add',
      };
    }

    // 4. Subpage: Edit Role
    if (
      url.startsWith('/administration/roles/edit/') ||
      url.match(/^\/administration\/roles\/\d+\/edit$/)
    ) {
      return {
        isSubpage: true,
        parentLabel: 'Role Management',
        parentPath: '/administration',
        currentLabel: 'Edit role',
        subtitle: 'Create and maintain roles',
        actionType: 'role-edit',
      };
    }

    // 5. Main Page: User Management
    if (url === '/users' || url === '/employees') {
      return {
        isSubpage: false,
        title: 'Users Management',
        subtitle: 'Manage enterprise access privileges and identity profiles.',
        actionType: 'user-create',
        actionLabel: 'Create User',
        actionRoute: '/users/new',
      };
    }

    // 6. Main Page: Role Management
    if (url === '/administration' || url === '/administration/roles') {
      return {
        isSubpage: false,
        title: 'Role Management',
        subtitle: 'Create and maintain roles',
        actionType: 'role-create',
        actionLabel: 'Add Role',
        actionRoute: '/administration/roles/new',
      };
    }

    // Dashboard
    if (url === '/dashboard') {
      return {
        isSubpage: false,
        title: 'Workforce Dashboard',
        subtitle: 'Manage enterprise access privileges and identity profiles',
        actionType: 'none',
      };
    }

    // Approval Hub Review Subpage
    if (url.startsWith('/approval-hub/') && url !== '/approval-hub') {
      return {
        isSubpage: true,
        parentLabel: 'Approval Hub',
        parentPath: '/approval-hub',
        currentLabel: 'Approve /Reject Request',
        title: 'Approve /Reject Request',
        subtitle: '',
        actionType: 'approval-review',
      };
    }

    // Approval Hub Main Dashboard
    if (url === '/approval-hub') {
      return {
        isSubpage: false,
        title: 'Approval Hub',
        subtitle:
          'Review and authorize company-wide requests, employee onboarding credentials, leaves and role escalations.',
        actionType: 'none',
      };
    }

    // Projects: Add New Project
    if (url === '/projects/new') {
      return {
        isSubpage: true,
        parentLabel: 'Project Management',
        parentPath: '/projects',
        currentLabel: 'Add New Project',
        subtitle: 'Discover, create, and manage projects with ease, from initiation to completion.',
        actionType: 'project-add',
      };
    }

    // Projects: Edit Project
    if (url.startsWith('/projects/edit/')) {
      return {
        isSubpage: true,
        parentLabel: 'Project Management',
        parentPath: '/projects',
        currentLabel: 'Edit Project',
        subtitle: 'Update project details and manage project information.',
        actionType: 'project-edit',
      };
    }

    // Projects Main List
    if (url === '/projects') {
      return {
        isSubpage: false,
        title: 'Project Management',
        subtitle: 'Create a Project, manage project details, and track progress with ease.',
        actionType: 'project-create',
        actionLabel: 'Add New Project',
        actionRoute: '/projects/new',
      };
    }

    // Leave Request: Apply Subpage
    if (url === '/leave/request/apply' || url === '/leave/request/new') {
      return {
        isSubpage: true,
        parentLabel: 'Leave Request',
        parentPath: '/leave/request',
        currentLabel: 'Apply for leave',
        subtitle: 'Submit a leave application and track its approval status.',
        actionType: 'leave-apply-form',
      };
    }

    // Leave Request
    if (url === '/leave/request') {
      return {
        isSubpage: false,
        title: 'Leave Request',
        subtitle: 'Submit a leave application and track its approval status.',
        actionType: 'leave-apply',
        actionLabel: 'Apply Leave',
      };
    }

    // Leave Management
    if (url === '/leave') {
      return {
        isSubpage: false,
        title: 'Leave Management',
        subtitle: 'View, track, and manage employee leave requests in one place.',
        actionType: 'leave-policy',
        actionLabel: 'Manage Leave Policy',
      };
    }

    // My Attendance: Correction Requests Subpage
    if (url === '/my-attendance/corrections') {
      return {
        isSubpage: true,
        parentLabel: 'My Attendance',
        parentPath: '/my-attendance',
        currentLabel: 'Correction Requests',
        subtitle: 'Submit and track attendance time correction applications.',
        actionType: 'my-attendance-correction',
        actionLabel: 'Request Correction',
      };
    }

    // My Attendance
    if (url === '/my-attendance') {
      return {
        isSubpage: false,
        title: 'My Attendance',
        subtitle: 'Punching machine and work sessions merged into one record per day.',
        actionType: 'my-attendance-correction',
        actionLabel: 'Request Correction',
      };
    }

    // Employee Attendance: Upload Subpage
    if (url === '/employee-attendance/upload') {
      return {
        isSubpage: true,
        parentLabel: 'Employee Attendance',
        parentPath: '/employee-attendance',
        currentLabel: 'Upload Attendance',
        subtitle: 'Upload biometric or daily Excel attendance sheets and manage 10:00 AM HR reminders.',
        actionType: 'none',
      };
    }

    // Employee Attendance: Individual Employee Monthly View
    if (/^\/employee-attendance\/[^/?]+/.test(url)) {
      return {
        isSubpage: true,
        parentLabel: 'Employee Attendance',
        parentPath: '/employee-attendance',
        currentLabel: 'Monthly Attendance',
        subtitle: 'Monthly calendar, punch timings, and work session breakdown.',
        actionType: 'none',
      };
    }

    // Employee Attendance
    if (url === '/employee-attendance' || url.startsWith('/employee-attendance/')) {
      return {
        isSubpage: false,
        title: 'Employee Attendance',
        subtitle: 'Track and manage weekly team attendance & leave status',
        actionType: 'employee-attendance-upload',
        actionLabel: 'Upload Excel',
      };
    }

    // Employee Timesheet (Project Manager)
    if (url === '/timesheets' || url.startsWith('/timesheets/')) {
      return {
        isSubpage: false,
        title: 'Employee Timesheet',
        subtitle: 'Track and manage weekly team attendance status',
        actionType: 'timesheet-approval',
      };
    }

    // Session Management
    if (url === '/session-management' || url.startsWith('/session-management/')) {
      return {
        isSubpage: false,
        title: 'Session Management',
        subtitle: 'Track your work sessions, manage breaks, and monitor productivity.',
        actionType: 'none',
      };
    }

    // Fallback for administration child paths
    if (url.startsWith('/administration/')) {
      if (url.includes('new') || url.includes('add')) {
        return {
          isSubpage: true,
          parentLabel: 'Role Management',
          parentPath: '/administration',
          currentLabel: 'Add role',
          subtitle: 'Create and maintain roles',
          actionType: 'role-add',
        };
      }
      if (url.includes('edit')) {
        return {
          isSubpage: true,
          parentLabel: 'Role Management',
          parentPath: '/administration',
          currentLabel: 'Edit role',
          subtitle: 'Create and maintain roles',
          actionType: 'role-edit',
        };
      }
      return {
        isSubpage: false,
        title: 'Role Management',
        subtitle: 'Create and maintain roles',
        actionType: 'role-create',
        actionLabel: 'Add Role',
        actionRoute: '/administration/roles/new',
      };
    }

    // Notice Board
    if (url.startsWith('/notice-board')) {
      if (url === '/notice-board/create') {
        return {
          isSubpage: true,
          parentLabel: 'Notice Board Management',
          parentPath: '/notice-board',
          currentLabel: 'Create Notice',
          subtitle: 'Compose and publish organizational announcements.',
          actionType: 'none',
        };
      }
      if (url.startsWith('/notice-board/edit/')) {
        return {
          isSubpage: true,
          parentLabel: 'Notice Board Management',
          parentPath: '/notice-board',
          currentLabel: 'Edit Draft Notice',
          subtitle: 'Update draft details and attachments prior to publishing.',
          actionType: 'none',
        };
      }
      if (url.startsWith('/notice-board/manage/')) {
        return {
          isSubpage: true,
          parentLabel: 'Notice Board Management',
          parentPath: '/notice-board',
          currentLabel: 'Notice Delivery Report',
          subtitle: 'Review notice details, read receipts, and email delivery status.',
          actionType: 'notice-manage-detail',
        };
      }
      if (url.startsWith('/notice-board/view/')) {
        return {
          isSubpage: true,
          parentLabel: 'Notice Board',
          parentPath: '/notice-board/my',
          currentLabel: 'View Notice',
          subtitle: 'Read full notice content and download attachments.',
          actionType: 'none',
        };
      }
      if (url === '/notice-board/my') {
        return {
          isSubpage: false,
          title: 'Notice Board',
          subtitle: 'Official company notices and announcements.',
          actionType: 'notice-employee',
        };
      }
      const canManageNotices = this.noticeBoardService.canManageNotices();
      const canManageGlobal = this.noticeBoardService.isGlobalNoticeManager();
      return {
        isSubpage: false,
        title: canManageNotices ? 'Notice Board Management' : 'Notice Board',
        subtitle: canManageNotices
          ? canManageGlobal
            ? 'Create, publish, monitor email deliveries, and deactivate organizational notices.'
            : 'Create, publish, monitor email deliveries, and deactivate notices for your managed project members.'
          : 'Official company notices and announcements.',
        actionType: canManageNotices ? 'notice-manage' : 'notice-employee',
      };
    }

    // Default Fallback
    return {
      isSubpage: false,
      title: 'Users Management',
      subtitle: 'Manage enterprise access privileges and identity profiles.',
      actionType: 'none',
    };
  });

  readonly isSubpage = computed(() => this.pageState().isSubpage);
  readonly breadcrumbParentLabel = computed(() => this.pageState().parentLabel ?? '');
  readonly breadcrumbParentPath = computed(() => this.pageState().parentPath ?? '');
  readonly breadcrumbCurrentLabel = computed(() => this.pageState().currentLabel ?? '');
  readonly activePageTitle = computed(() => this.pageState().title ?? '');
  readonly activePageBadge = computed(() => {
    const url = this.currentUrl().split('?')[0].split('#')[0];
    const component = this.activeChildComponent();

    if (url === '/users' || url === '/employees') {
      const count = component?.totalUserCount?.();
      return count == null ? '' : `${count} Total`;
    }
    if (url === '/administration' || url === '/administration/roles') {
      const count = component?.totalRoleCount?.();
      return count == null ? '' : `${count} Total`;
    }

    // Projects and Approval Hub do not show badge next to page title (matching mockup)
    return '';
  });
  readonly activePageSubtitle = computed(() => this.pageState().subtitle ?? '');
  readonly actionType = computed(() => this.pageState().actionType);
  readonly isApprovedApprovalReview = computed(() => {
    const component = this.activeChildComponent();
    return typeof component?.isApprovedRequest === 'function' && component.isApprovedRequest();
  });
  readonly approvalCredentialAction = computed(() => {
    const component = this.activeChildComponent();
    return typeof component?.currentCredentialAction === 'function'
      ? component.currentCredentialAction()
      : null;
  });
  readonly actionLabel = computed(() => this.pageState().actionLabel ?? '');
  readonly actionRoute = computed(() => this.pageState().actionRoute ?? '');

  readonly canDeactivateUserInChild = computed(() => {
    const comp = this.activeChildComponent();
    if (!comp) return false;
    if (typeof comp.isDeactivateDisabled === 'function') {
      return !comp.isDeactivateDisabled();
    }
    const status = typeof comp.status === 'function' ? comp.status() : comp.status;
    const profile = typeof comp.profile === 'function' ? comp.profile() : comp.profile;
    if (status === 'Inactive' || status === 'Deactive' || status === 'Pending') {
      return false;
    }
    if (profile === 'Submitted' || profile === 'Pending') {
      return false;
    }
    return status === 'Active';
  });

  readonly isChildReadOnly = computed(() => {
    const comp = this.activeChildComponent();
    if (!comp) return false;
    if (typeof comp.isReadOnly === 'function') {
      return comp.isReadOnly();
    }
    const status = typeof comp.status === 'function' ? comp.status() : comp.status;
    return status === 'Inactive' || status === 'Deactive';
  });

  readonly canManageLeavePolicy = computed(() => {
    const comp = this.activeChildComponent();
    return (
      this.auth.hasPermission('leave.admin.view') &&
      !(typeof comp?.isProjectManager === 'function' && comp.isProjectManager())
    );
  });

  readonly noticeDetailStatus = computed<string | null>(() => {
    const comp = this.activeChildComponent();
    return typeof comp?.notice === 'function' ? comp.notice()?.status ?? null : null;
  });

  readonly noticeDetailFailedEmailCount = computed<number>(() => {
    const comp = this.activeChildComponent();
    return typeof comp?.notice === 'function'
      ? comp.notice()?.metrics?.email_failed_count ?? 0
      : 0;
  });

  readonly noticeDetailRetryingAll = computed<boolean>(() => {
    const comp = this.activeChildComponent();
    return typeof comp?.retryingAll === 'function' ? Boolean(comp.retryingAll()) : false;
  });

  toggleSidebar(): void {
    this.collapsed.update((value) => !value);
  }

  onComponentActivate(component: any): void {
    this.activeChildComponent.set(component);
  }

  onComponentDeactivate(): void {
    this.activeChildComponent.set(null);
  }

  triggerSave(): void {
    const comp = this.activeChildComponent();
    if (!comp) return;
    if (typeof comp.saveUser === 'function') {
      comp.saveUser();
    } else if (typeof comp.saveRole === 'function') {
      comp.saveRole();
    }
  }

  triggerDelete(): void {
    const comp = this.activeChildComponent();
    if (!comp) return;
    if (typeof comp.openDeactivateConfirm === 'function') {
      comp.openDeactivateConfirm();
    } else if (typeof comp.openDeleteConfirm === 'function') {
      comp.openDeleteConfirm();
    }
  }

  triggerApprovalApprove(): void {
    const comp = this.activeChildComponent();
    if (comp && typeof comp.approveReviewed === 'function') {
      comp.approveReviewed();
    }
  }

  triggerApprovalReject(): void {
    const comp = this.activeChildComponent();
    if (comp && typeof comp.rejectReviewed === 'function') {
      comp.rejectReviewed();
    }
  }

  triggerApprovalCredentialAction(): void {
    const component = this.activeChildComponent();
    if (typeof component?.resendOrRetryCurrentCredentials === 'function') {
      component.resendOrRetryCurrentCredentials();
    }
  }

  triggerTimesheetApprove(): void {
    const comp = this.activeChildComponent();
    if (comp && typeof comp.approveSelected === 'function') {
      comp.approveSelected();
    }
  }

  triggerTimesheetReject(): void {
    const comp = this.activeChildComponent();
    if (comp && typeof comp.rejectSelected === 'function') {
      comp.rejectSelected();
    }
  }

  navigateTo(path: string): void {
    void this.router.navigateByUrl(path);
  }

  triggerLeaveApply(): void {
    void this.router.navigateByUrl('/leave/request/apply');
  }

  triggerLeaveSubmit(): void {
    const comp = this.activeChildComponent();
    if (comp && typeof comp.submitRequest === 'function') {
      comp.submitRequest();
    }
  }

  triggerLeavePolicy(): void {
    const comp = this.activeChildComponent();
    if (comp && typeof comp.openPolicyForm === 'function') {
      comp.openPolicyForm();
    }
  }

  triggerNoticeDeactivate(): void {
    const comp = this.activeChildComponent();
    if (comp && typeof comp.openDeactivate === 'function') {
      comp.openDeactivate();
    }
  }

  triggerNoticeEditDraft(): void {
    const comp = this.activeChildComponent();
    if (comp && typeof comp.editDraft === 'function') {
      comp.editDraft();
    }
  }

  triggerNoticePublish(): void {
    const comp = this.activeChildComponent();
    if (comp && typeof comp.openPublishModal === 'function') {
      comp.openPublishModal();
    }
  }

  triggerNoticeRetryFailed(): void {
    const comp = this.activeChildComponent();
    if (comp && typeof comp.retryAllFailed === 'function') {
      comp.retryAllFailed();
    }
  }

  triggerUploadExcel(): void {
    void this.router.navigateByUrl('/employee-attendance/upload');
  }

  triggerRequestCorrection(): void {
    const comp = this.activeChildComponent();
    if (comp && typeof comp.openCorrectionModal === 'function') {
      comp.openCorrectionModal();
    }
  }

  triggerProjectSubmit(): void {
    const comp = this.activeChildComponent();
    if (comp && typeof comp.submitProject === 'function') {
      comp.submitProject();
    }
  }

  readonly isProjectAllocationTab = computed(() => {
    const comp = this.activeChildComponent();
    if (comp && typeof comp.activeTab === 'function') {
      return comp.activeTab() === 'allocation';
    }
    return false;
  });

  triggerProjectEditPrimaryAction(): void {
    const comp = this.activeChildComponent();
    if (!comp) return;
    if (typeof comp.activeTab === 'function' && comp.activeTab() === 'allocation') {
      if (typeof comp.openAddAllocationModal === 'function') {
        comp.openAddAllocationModal();
      }
      return;
    }
    if (typeof comp.updateProject === 'function') {
      comp.updateProject();
    }
  }
}
