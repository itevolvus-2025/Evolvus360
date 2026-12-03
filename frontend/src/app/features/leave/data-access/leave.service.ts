import { Injectable, inject, signal } from '@angular/core';

import { LeaveRequest, WorkflowStatus } from '../../../core/models/hrms.models';
import { MockDatabaseService } from '../../../core/services/mock-database.service';

export interface LeaveApplicationRecord {
  id: string;
  leaveType: 'Casual' | 'Sick' | 'Privilege' | 'Work From Home';
  dateRange: string;
  durationMeta: string;
  reason: string;
  status: 'Pending Approval' | 'Approved' | 'Rejected';
  approver: string;
  appliedOn: string;
  remarks?: string;
}

@Injectable({ providedIn: 'root' })
export class LeaveService {
  private readonly db = inject(MockDatabaseService);
  readonly requests = this.db.leaveRequests.asReadonly();

  readonly leaveApplications = signal<LeaveApplicationRecord[]>([
    {
      id: 'LR-1001',
      leaveType: 'Casual',
      dateRange: 'Nov 24 – Nov 26, 2026',
      durationMeta: '3 Days • Full Day',
      reason: 'Attending family function and...',
      status: 'Pending Approval',
      approver: 'HR Manager',
      appliedOn: 'Nov 20, 2026',
    },
    {
      id: 'LR-1002',
      leaveType: 'Sick',
      dateRange: 'Nov 24 – Nov 26, 2026',
      durationMeta: '3 Days • Full Day',
      reason: 'Viral flu recuperation with presc...',
      status: 'Approved',
      approver: 'Reporting Manager',
      appliedOn: 'Nov 21, 2026',
      remarks: 'Approved. Wishing you a speedy recovery.',
    },
    {
      id: 'LR-1003',
      leaveType: 'Sick',
      dateRange: 'Nov 24 – Nov 26, 2026',
      durationMeta: '3 Days • Full Day',
      reason: 'Viral flu recuperation with presc...',
      status: 'Rejected',
      approver: 'HR Manager',
      appliedOn: 'Nov 19, 2026',
      remarks: 'Please attach medical certificate for 3 consecutive sick days.',
    },
  ]);

  create(request: Omit<LeaveRequest, 'id' | 'status'>): void {
    this.db.leaveRequests.update((items) => [
      { ...request, id: Date.now(), status: 'Pending' },
      ...items,
    ]);
  }

  updateStatus(id: number, status: WorkflowStatus, managerComment = ''): void {
    this.db.leaveRequests.update((items) =>
      items.map((item) => (item.id === id ? { ...item, status, managerComment } : item))
    );
  }

  addLeaveApplication(item: Omit<LeaveApplicationRecord, 'id' | 'status' | 'appliedOn'>): void {
    const newRecord: LeaveApplicationRecord = {
      ...item,
      id: `LR-${Math.floor(1000 + Math.random() * 9000)}`,
      status: 'Pending Approval',
      appliedOn: 'Today',
    };
    this.leaveApplications.update((list) => [newRecord, ...list]);
  }

  cancelLeaveApplication(id: string): void {
    this.leaveApplications.update((list) => list.filter((item) => item.id !== id));
  }
}
