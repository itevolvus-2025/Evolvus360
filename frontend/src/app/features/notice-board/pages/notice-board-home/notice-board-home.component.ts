import { ChangeDetectionStrategy, Component, OnInit, computed, inject } from '@angular/core';
import { AuthService } from '../../../../core/services/auth.service';
import { NoticeBoardService } from '../../data-access/notice-board.service';
import { EmployeeNoticeBoardComponent } from '../employee-notice-board/employee-notice-board.component';
import { NoticeManagementComponent } from '../notice-management/notice-management.component';

@Component({
  selector: 'app-notice-board-home',
  standalone: true,
  imports: [NoticeManagementComponent, EmployeeNoticeBoardComponent],
  template: `
    @if (canManage()) {
      <app-notice-management />
    } @else {
      <app-employee-notice-board />
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class NoticeBoardHomeComponent implements OnInit {
  private readonly auth = inject(AuthService);
  private readonly noticeService = inject(NoticeBoardService);
  readonly canManage = computed(() => this.noticeService.canManageNotices());

  ngOnInit(): void {
    if (this.auth.hasPermission('notices.project.manage') && !this.noticeService.accessSummary()) {
      this.noticeService.refreshAccessSummary();
    }
  }
}
