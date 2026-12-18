import {
  ChangeDetectionStrategy,
  Component,
  OnInit,
  computed,
  effect,
  inject,
  input,
  output,
  signal,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { forkJoin } from 'rxjs';
import { AuthService } from '../../../../core/services/auth.service';
import {
  RecipientGroupOption,
  RecipientSelection,
  RecipientUserOption,
} from '../../data-access/notice-board.models';
import { NoticeBoardService } from '../../data-access/notice-board.service';

type SelectionTab = 'projects' | 'users' | 'departments' | 'userTypes' | 'roles';
type SelectedUserTag = 'employee' | 'consultant';

@Component({
  selector: 'app-recipient-selector',
  standalone: true,
  imports: [FormsModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: [
    `
      :host {
        display: block;
        font-family: var(--font-family-sans);
      }

      :host button,
      :host input {
        font-family: inherit;
      }

      .recipient-box {
        border: 1px solid var(--border);
        border-radius: 12px;
        background: var(--surface);
        padding: 16px;
        display: grid;
        gap: 14px;
      }

      .recipient-header {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        justify-content: space-between;
        gap: 12px;
      }

      .all-users-toggle {
        display: inline-flex;
        align-items: center;
        gap: 10px;
        padding: 10px 14px;
        border-radius: 10px;
        border: 1px solid var(--border);
        background: var(--surface-2);
        cursor: pointer;
        font-weight: 500;
        color: var(--text);
        user-select: none;
      }

      .all-users-toggle.active {
        border-color: var(--primary);
        background: var(--primary-soft);
        color: var(--primary);
      }

      .count-pill {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        padding: 6px 12px;
        border-radius: 999px;
        background: var(--primary-soft);
        color: var(--primary);
        font-size: 0.8125rem;
        font-weight: 600;
      }

      .tab-strip {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
      }

      .tab-pill {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        padding: 7px 12px;
        border-radius: 8px;
        border: 1px solid var(--border);
        background: var(--surface-2);
        color: var(--text);
        font-size: 0.8125rem;
        font-weight: 500;
        cursor: pointer;
      }

      .tab-pill.active {
        background: var(--primary);
        border-color: var(--primary);
        color: #ffffff;
      }

      .tab-count {
        padding: 1px 6px;
        border-radius: 999px;
        background: rgba(15, 23, 42, 0.08);
        font-size: 0.72rem;
        font-weight: 600;
      }

      .tab-pill.active .tab-count {
        background: rgba(255, 255, 255, 0.24);
      }

      .picker-panel {
        border: 1px solid var(--border);
        border-radius: 10px;
        overflow: hidden;
      }

      .user-tag-bar {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 8px;
        padding: 10px 12px;
        background: var(--surface);
        border-bottom: 1px solid var(--border);
      }

      .user-tag-btn {
        display: inline-flex;
        align-items: center;
        gap: 7px;
        padding: 6px 12px;
        border-radius: 999px;
        border: 1px solid var(--border);
        background: var(--surface-2);
        color: var(--text);
        font-size: 0.8rem;
        font-weight: 500;
        cursor: pointer;
        transition: background 0.15s ease, border-color 0.15s ease, color 0.15s ease;
      }

      .user-tag-btn:hover {
        border-color: rgba(37, 99, 235, 0.35);
        background: var(--primary-soft);
      }

      .user-tag-btn.active {
        background: var(--primary-soft);
        border-color: var(--primary);
        color: var(--primary);
        font-weight: 600;
      }

      .user-tag-badge {
        padding: 1px 7px;
        border-radius: 999px;
        background: rgba(15, 23, 42, 0.08);
        font-size: 0.72rem;
        font-weight: 600;
      }

      .user-tag-btn.active .user-tag-badge {
        background: var(--primary);
        color: #ffffff;
      }

      .picker-toolbar {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
        padding: 10px 12px;
        background: var(--surface-2);
        border-bottom: 1px solid var(--border);
      }

      .picker-search {
        flex: 1;
        min-width: 220px;
        height: 34px;
        padding: 0 10px;
        border: 1px solid var(--border);
        border-radius: 8px;
        background: var(--surface);
        color: var(--text);
        font-size: 0.85rem;
      }

      .picker-list {
        max-height: 240px;
        overflow-y: auto;
        display: grid;
      }

      .picker-row {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
        padding: 9px 12px;
        border-bottom: 1px solid var(--border);
        cursor: pointer;
        transition: background 0.12s ease;
      }

      .picker-row:last-child {
        border-bottom: none;
      }

      .picker-row:hover {
        background: var(--surface-2);
      }

      .picker-row-left {
        display: flex;
        align-items: center;
        gap: 10px;
        min-width: 0;
      }

      .picker-title {
        font-size: 0.875rem;
        font-weight: 500;
        color: var(--text);
      }

      .picker-meta {
        font-size: 0.75rem;
        color: var(--muted);
      }

      .picker-empty {
        padding: 20px;
        text-align: center;
        color: var(--muted);
        font-size: 0.85rem;
      }

      .summary-banner {
        padding: 12px 14px;
        border-radius: 10px;
        background: var(--primary-soft);
        color: var(--text);
        font-size: 0.85rem;
      }
    `,
  ],
  template: `
    <div class="recipient-box">
      <div class="recipient-header">
        @if (isGlobalManager()) {
          <label class="all-users-toggle" [class.active]="selection().all_active_users">
            <input
              type="checkbox"
              [checked]="selection().all_active_users"
              [disabled]="disabled()"
              (change)="toggleAllActiveUsers($any($event.target).checked)"
            />
            <span>All Active Users</span>
          </label>
        } @else {
          <div class="all-users-toggle active" style="cursor: default;">
            <i class="fa-solid fa-diagram-project"></i>
            <span>Assigned Project Members Only</span>
          </div>
        }

        <div class="count-pill">
          <i class="fa-solid fa-users"></i>
          @if (previewLoading()) {
            <span>Calculating unique recipients...</span>
          } @else {
            <span>{{ resolvedTotalCount() }} unique recipient(s)</span>
          }
        </div>
      </div>

      @if (!isGlobalManager() && !loadingOptions() && projects().length === 0) {
        <div class="summary-banner">
          You are not currently assigned as an active manager on any active project. Assign yourself as a Project Manager to notify project members.
        </div>
      } @else if (isGlobalManager() && selection().all_active_users) {
        <div class="summary-banner">
          This notice will be delivered to all active, non-deleted users in the organization at the time of publishing ({{ resolvedTotalCount() }} current active users).
        </div>
      } @else {
        <div class="tab-strip">
          @if (!isGlobalManager()) {
            <button
              type="button"
              class="tab-pill"
              [class.active]="activeTab() === 'projects'"
              (click)="setActiveTab('projects')"
            >
              <span>My Projects</span>
              <span class="tab-count">{{ selection().project_ids.length }}</span>
            </button>
          }
          <button
            type="button"
            class="tab-pill"
            [class.active]="activeTab() === 'users'"
            (click)="setActiveTab('users')"
          >
            <span>{{ isGlobalManager() ? 'Selected Users' : 'Project Members' }}</span>
            <span class="tab-count">{{ selection().user_ids.length }}</span>
          </button>
          @if (isGlobalManager()) {
            <button
              type="button"
              class="tab-pill"
              [class.active]="activeTab() === 'projects'"
              (click)="setActiveTab('projects')"
            >
              <span>Projects</span>
              <span class="tab-count">{{ selection().project_ids.length }}</span>
            </button>
            <button
              type="button"
              class="tab-pill"
              [class.active]="activeTab() === 'departments'"
              (click)="setActiveTab('departments')"
            >
              <span>Departments</span>
              <span class="tab-count">{{ selection().department_ids.length }}</span>
            </button>
            <button
              type="button"
              class="tab-pill"
              [class.active]="activeTab() === 'userTypes'"
              (click)="setActiveTab('userTypes')"
            >
              <span>User Types</span>
              <span class="tab-count">{{ selection().user_type_ids.length }}</span>
            </button>
            <button
              type="button"
              class="tab-pill"
              [class.active]="activeTab() === 'roles'"
              (click)="setActiveTab('roles')"
            >
              <span>Application Roles</span>
              <span class="tab-count">{{ selection().role_ids.length }}</span>
            </button>
          }
        </div>

        <div class="picker-panel">
          @if (activeTab() === 'users') {
            <div class="user-tag-bar" role="tablist" aria-label="User type filter">
              <button
                type="button"
                class="user-tag-btn"
                [class.active]="selectedUserTag() === 'employee'"
                (click)="setSelectedUserTag('employee')"
              >
                <span>Employee</span>
                <span class="user-tag-badge">
                  @if (selectedEmployeeCount() > 0) {
                    {{ selectedEmployeeCount() }} / {{ employeeUsersCount() }}
                  } @else {
                    {{ employeeUsersCount() }}
                  }
                </span>
              </button>
              <button
                type="button"
                class="user-tag-btn"
                [class.active]="selectedUserTag() === 'consultant'"
                (click)="setSelectedUserTag('consultant')"
              >
                <span>Consultants</span>
                <span class="user-tag-badge">
                  @if (selectedConsultantCount() > 0) {
                    {{ selectedConsultantCount() }} / {{ consultantUsersCount() }}
                  } @else {
                    {{ consultantUsersCount() }}
                  }
                </span>
              </button>
            </div>
          }

          <div class="picker-toolbar">
            <input
              type="text"
              class="picker-search"
              [placeholder]="searchPlaceholder()"
              [ngModel]="searchTerm()"
              (ngModelChange)="searchTerm.set($event)"
            />

            <label class="d-inline-flex align-items-center gap-2 small fw-medium mb-0" style="cursor: pointer;">
              <input
                type="checkbox"
                [checked]="isAllFilteredSelected()"
                [disabled]="disabled() || filteredOptions().length === 0"
                (change)="toggleSelectAllFiltered($any($event.target).checked)"
              />
              <span>Select All ({{ filteredOptions().length }})</span>
            </label>
          </div>

          <div class="picker-list">
            @if (loadingOptions()) {
              <div class="picker-empty">Loading recipient directory...</div>
            } @else if (filteredOptions().length === 0) {
              <div class="picker-empty">No matching active entries found.</div>
            } @else {
              @for (item of filteredOptions(); track item.id) {
                <label class="picker-row">
                  <div class="picker-row-left">
                    <input
                      type="checkbox"
                      [checked]="isSelected(item.id)"
                      [disabled]="disabled()"
                      (change)="toggleItem(item.id, $any($event.target).checked)"
                    />
                    <div>
                      <div class="picker-title">{{ item.label }}</div>
                      @if (item.subtitle) {
                        <div class="picker-meta">{{ item.subtitle }}</div>
                      }
                    </div>
                  </div>
                </label>
              }
            }
          </div>
        </div>
      }
    </div>
  `,
})
export class RecipientSelectorComponent implements OnInit {
  private readonly auth = inject(AuthService);
  private readonly noticeService = inject(NoticeBoardService);

  readonly isGlobalManager = computed(() => this.auth.hasPermission('notices.manage'));

  readonly value = input<RecipientSelection>({
    all_active_users: true,
    user_ids: [],
    department_ids: [],
    user_type_ids: [],
    role_ids: [],
    project_ids: [],
  });
  readonly disabled = input<boolean>(false);

  readonly valueChange = output<RecipientSelection>();
  readonly resolvedCountChange = output<number>();

  readonly selection = signal<RecipientSelection>({
    all_active_users: true,
    user_ids: [],
    department_ids: [],
    user_type_ids: [],
    role_ids: [],
    project_ids: [],
  });
  readonly activeTab = signal<SelectionTab>(this.auth.hasPermission('notices.manage') ? 'users' : 'projects');
  readonly selectedUserTag = signal<SelectedUserTag>('employee');
  readonly searchTerm = signal<string>('');
  readonly loadingOptions = signal<boolean>(false);
  readonly previewLoading = signal<boolean>(false);
  readonly resolvedTotalCount = signal<number>(0);

  readonly projects = signal<RecipientGroupOption[]>([]);
  readonly users = signal<RecipientUserOption[]>([]);
  readonly departments = signal<RecipientGroupOption[]>([]);
  readonly userTypes = signal<RecipientGroupOption[]>([]);
  readonly roles = signal<RecipientGroupOption[]>([]);

  private previewTimer: ReturnType<typeof setTimeout> | null = null;

  readonly employeeUsersCount = computed(
    () => this.users().filter((u) => this.isEmployeeUser(u)).length
  );

  readonly consultantUsersCount = computed(
    () => this.users().filter((u) => this.isConsultantUser(u)).length
  );

  readonly selectedEmployeeCount = computed(() => {
    const selected = new Set(this.selection().user_ids);
    return this.users().filter((u) => this.isEmployeeUser(u) && selected.has(u.id)).length;
  });

  readonly selectedConsultantCount = computed(() => {
    const selected = new Set(this.selection().user_ids);
    return this.users().filter((u) => this.isConsultantUser(u) && selected.has(u.id)).length;
  });

  readonly searchPlaceholder = computed(() => {
    switch (this.activeTab()) {
      case 'projects':
        return 'Search projects...';
      case 'users':
        return this.selectedUserTag() === 'employee'
          ? 'Search active employees by name, email, or department...'
          : 'Search active consultants by name, email, or department...';
      case 'departments':
        return 'Search departments...';
      case 'userTypes':
        return 'Search user types...';
      case 'roles':
        return 'Search application roles...';
    }
  });

  readonly filteredOptions = computed(() => {
    const query = this.searchTerm().trim().toLowerCase();
    const tab = this.activeTab();

    if (tab === 'users') {
      const tag = this.selectedUserTag();
      return this.users()
        .filter((u) => (tag === 'employee' ? this.isEmployeeUser(u) : this.isConsultantUser(u)))
        .filter((u) => {
          if (!query) return true;
          return (
            u.name.toLowerCase().includes(query) ||
            u.email.toLowerCase().includes(query) ||
            u.department.toLowerCase().includes(query)
          );
        })
        .map((u) => ({
          id: u.id,
          label: u.name,
          subtitle: [u.email, u.department, u.user_type].filter(Boolean).join(' • '),
        }));
    }

    const source =
      tab === 'projects'
        ? this.projects()
        : tab === 'departments'
          ? this.departments()
          : tab === 'userTypes'
            ? this.userTypes()
            : this.roles();

    return source
      .filter((item) => {
        if (!query) return true;
        return (
          item.name.toLowerCase().includes(query) ||
          (item.code ?? '').toLowerCase().includes(query)
        );
      })
      .map((item) => ({
        id: item.id,
        label: item.name,
        subtitle:
          tab === 'projects'
            ? `${item.member_count ?? 0} active participant${item.member_count === 1 ? '' : 's'}`
            : item.code
              ? `Code: ${item.code}`
              : '',
      }));
  });

  readonly isAllFilteredSelected = computed(() => {
    const options = this.filteredOptions();
    if (options.length === 0) return false;
    const current = new Set(this.activeIdList());
    return options.every((opt) => current.has(opt.id));
  });

  constructor() {
    effect(() => {
      const incoming = this.value();
      this.selection.set({
        all_active_users: this.isGlobalManager() ? Boolean(incoming.all_active_users) : false,
        user_ids: [...(incoming.user_ids ?? [])],
        department_ids: [...(incoming.department_ids ?? [])],
        user_type_ids: [...(incoming.user_type_ids ?? [])],
        role_ids: [...(incoming.role_ids ?? [])],
        project_ids: [...(incoming.project_ids ?? [])],
      });
      this.schedulePreview();
    });
  }

  ngOnInit(): void {
    this.loadingOptions.set(true);
    if (!this.isGlobalManager()) {
      this.activeTab.set('projects');
      forkJoin({
        projects: this.noticeService.getRecipientProjectOptions(),
        users: this.noticeService.getRecipientUserOptions(),
      }).subscribe({
        next: (res) => {
          this.projects.set(res.projects);
          this.users.set(res.users);
          this.loadingOptions.set(false);
          this.schedulePreview();
        },
        error: () => {
          this.loadingOptions.set(false);
        },
      });
      return;
    }

    forkJoin({
      projects: this.noticeService.getRecipientProjectOptions(),
      users: this.noticeService.getRecipientUserOptions(),
      departments: this.noticeService.getDepartmentOptions(),
      userTypes: this.noticeService.getUserTypeOptions(),
      roles: this.noticeService.getRoleOptions(),
    }).subscribe({
      next: (res) => {
        this.projects.set(res.projects);
        this.users.set(res.users);
        this.departments.set(res.departments);
        this.userTypes.set(res.userTypes);
        this.roles.set(res.roles);
        this.loadingOptions.set(false);
        this.schedulePreview();
      },
      error: () => {
        this.loadingOptions.set(false);
      },
    });
  }

  setActiveTab(tab: SelectionTab): void {
    this.activeTab.set(tab);
    this.searchTerm.set('');
  }

  setSelectedUserTag(tag: SelectedUserTag): void {
    this.selectedUserTag.set(tag);
    this.searchTerm.set('');
  }

  private isEmployeeUser(user: RecipientUserOption): boolean {
    return (user.user_type || '').trim().toLowerCase() === 'employee';
  }

  private isConsultantUser(user: RecipientUserOption): boolean {
    return (user.user_type || '').trim().toLowerCase().startsWith('consultant');
  }

  toggleAllActiveUsers(checked: boolean): void {
    const next: RecipientSelection = {
      ...this.selection(),
      all_active_users: checked,
    };
    this.updateSelection(next);
  }

  isSelected(id: string): boolean {
    return this.activeIdList().includes(id);
  }

  toggleItem(id: string, checked: boolean): void {
    const current = new Set(this.activeIdList());
    if (checked) {
      current.add(id);
    } else {
      current.delete(id);
    }
    this.setActiveIdList(Array.from(current));
  }

  toggleSelectAllFiltered(checked: boolean): void {
    const filteredIds = this.filteredOptions().map((o) => o.id);
    const current = new Set(this.activeIdList());
    for (const id of filteredIds) {
      if (checked) {
        current.add(id);
      } else {
        current.delete(id);
      }
    }
    this.setActiveIdList(Array.from(current));
  }

  private activeIdList(): string[] {
    const sel = this.selection();
    switch (this.activeTab()) {
      case 'projects':
        return sel.project_ids;
      case 'users':
        return sel.user_ids;
      case 'departments':
        return sel.department_ids;
      case 'userTypes':
        return sel.user_type_ids;
      case 'roles':
        return sel.role_ids;
    }
  }

  private setActiveIdList(ids: string[]): void {
    const sel = this.selection();
    const next: RecipientSelection = { ...sel };
    switch (this.activeTab()) {
      case 'projects':
        next.project_ids = ids;
        break;
      case 'users':
        next.user_ids = ids;
        break;
      case 'departments':
        next.department_ids = ids;
        break;
      case 'userTypes':
        next.user_type_ids = ids;
        break;
      case 'roles':
        next.role_ids = ids;
        break;
    }
    this.updateSelection(next);
  }

  private updateSelection(next: RecipientSelection): void {
    this.selection.set(next);
    this.valueChange.emit(next);
    this.schedulePreview();
  }

  private schedulePreview(): void {
    if (this.previewTimer !== null) {
      clearTimeout(this.previewTimer);
    }
    const sel = this.selection();
    const hasCriteria =
      sel.all_active_users ||
      sel.project_ids.length > 0 ||
      sel.user_ids.length > 0 ||
      sel.department_ids.length > 0 ||
      sel.user_type_ids.length > 0 ||
      sel.role_ids.length > 0;

    if (!hasCriteria) {
      this.resolvedTotalCount.set(0);
      this.resolvedCountChange.emit(0);
      return;
    }

    this.previewLoading.set(true);
    this.previewTimer = setTimeout(() => {
      this.noticeService.previewRecipients(sel).subscribe({
        next: (res) => {
          this.previewLoading.set(false);
          const total = res?.total_recipients ?? 0;
          this.resolvedTotalCount.set(total);
          this.resolvedCountChange.emit(total);
        },
        error: () => {
          this.previewLoading.set(false);
        },
      });
    }, 200);
  }
}
