import { Injectable, signal } from '@angular/core';

export type ProjectStatus = 'Active' | 'Completed';
export type AllocationStatus = 'Active' | 'Inactive';

export interface ProjectEmployeeDirectoryItem {
  id: string;
  name: string;
  employeeCode: string;
  initials: string;
  avatarBg: string;
  avatarColor: string;
  designation: string;
  department: string;
}

export interface ProjectAllocationItem {
  id: string;
  employeeId: string;
  employeeName: string;
  employeeCode: string;
  initials: string;
  avatarBg: string;
  avatarColor: string;
  workType: string;
  startDate: string;
  endDate: string;
  status: AllocationStatus;
}

export interface ProjectRecord {
  id: string;
  name: string;
  description: string;
  managers: string[];
  workTypes: string[];
  startDate: string;
  endDate: string;
  timelineDisplay: string;
  status: ProjectStatus;
  allocations: ProjectAllocationItem[];
}

@Injectable({ providedIn: 'root' })
export class ProjectManagementService {
  readonly managerDirectory: string[] = [
    'Jhon Doe',
    'Mike Nil',
    'Akash Rao',
    'Ananya Sharma',
    'Priya Nair',
  ];

  readonly defaultWorkTypes: string[] = [
    'Full-Stack Dev',
    'UI/UX Design',
    'Backend Lead',
    'QA Engineer',
    'DevOps & Cloud',
    'Bio',
    'Chemistry',
  ];

  readonly employeeDirectory: ProjectEmployeeDirectoryItem[] = [
    {
      id: 'emp-e614',
      name: 'Priya Nair',
      employeeCode: 'E614',
      initials: 'PN',
      avatarBg: '#DBEAFE',
      avatarColor: '#1D4ED8',
      designation: 'Senior Systems Engineer',
      department: 'IT',
    },
    {
      id: 'emp-e101',
      name: 'Aarav Mehta',
      employeeCode: 'E101',
      initials: 'AM',
      avatarBg: '#E0E7FF',
      avatarColor: '#4338CA',
      designation: 'UI Engineer',
      department: 'Design',
    },
    {
      id: 'emp-e102',
      name: 'Neha Kulkarni',
      employeeCode: 'E102',
      initials: 'NK',
      avatarBg: '#F3E8FF',
      avatarColor: '#7C3AED',
      designation: 'QA Lead',
      department: 'Quality Assurance',
    },
    {
      id: 'emp-e103',
      name: 'Rohan Iyer',
      employeeCode: 'E103',
      initials: 'RI',
      avatarBg: '#FEF3C7',
      avatarColor: '#D97706',
      designation: 'QA Engineer',
      department: 'Quality Assurance',
    },
    {
      id: 'emp-mv',
      name: 'Marcus Vance',
      employeeCode: 'EV-002140',
      initials: 'MV',
      avatarBg: '#DBEAFE',
      avatarColor: '#2563EB',
      designation: 'Full-Stack Dev',
      department: 'Engineering',
    },
    {
      id: 'emp-er',
      name: 'Elena Rostova',
      employeeCode: 'EV-002141',
      initials: 'ER',
      avatarBg: '#F3E8FF',
      avatarColor: '#7C3AED',
      designation: 'UI/UX Design',
      department: 'Design',
    },
    {
      id: 'emp-dp',
      name: 'Devansh Patel',
      employeeCode: 'EV-002142',
      initials: 'DP',
      avatarBg: '#DCFCE7',
      avatarColor: '#15803D',
      designation: 'Backend Lead',
      department: 'Engineering',
    },
    {
      id: 'emp-sc',
      name: 'Sophia Chen',
      employeeCode: 'EV-002143',
      initials: 'SC',
      avatarBg: '#FEF3C7',
      avatarColor: '#D97706',
      designation: 'QA Engineer',
      department: 'Quality Assurance',
    },
    {
      id: 'emp-lo',
      name: "Liam O'Connor",
      employeeCode: 'EV-002144',
      initials: 'LO',
      avatarBg: '#CFFAFE',
      avatarColor: '#0E7490',
      designation: 'DevOps & Cloud',
      department: 'Infrastructure',
    },
  ];

  readonly projects = signal<ProjectRecord[]>([
    {
      id: 'prj-1',
      name: 'FinTech Billing Gateway',
      description: 'Enterprise billing and payment reconciliation gateway.',
      managers: ['Jhon Doe', 'Mike Nil'],
      workTypes: ['Full-Stack Dev', 'Backend Lead', 'QA Engineer'],
      startDate: '2026-11-15',
      endDate: '2027-05-15',
      timelineDisplay: '15 Nov 2026 – 15 May 2027',
      status: 'Active',
      allocations: [
        this.makeAlloc('a1', 'Jhon Doe', 'EMP-100', 'JD', '#1D4ED8', '#FFFFFF', 'Backend Lead', '2026-11-15', '2027-05-15'),
        this.makeAlloc('a2', 'Rahul Mehta', 'EMP-101', 'RM', '#0F172A', '#FFFFFF', 'Full-Stack Dev', '2026-11-15', '2027-05-15'),
        this.makeAlloc('a3', 'Priya Nair', 'E614', 'PN', '#DBEAFE', '#1E3A8A', 'QA Engineer', '2026-11-15', '2027-05-15'),
        this.makeAlloc('a4', 'Vikram Singh', 'EMP-105', 'VS', '#475569', '#FFFFFF', 'DevOps & Cloud', '2026-11-15', '2027-05-15'),
        this.makeAlloc('a5', 'Aarav Mehta', 'E101', 'AM', '#E0E7FF', '#4338CA', 'UI/UX Design', '2026-11-15', '2027-05-15'),
        this.makeAlloc('a6', 'Neha Kulkarni', 'E102', 'NK', '#F3E8FF', '#7C3AED', 'QA Engineer', '2026-11-15', '2027-05-15'),
      ],
    },
    {
      id: 'prj-2',
      name: 'Bio-Sequencing Engine',
      description: 'Genomic sequencing analysis pipeline and data workbench.',
      managers: ['Jhon Doe'],
      workTypes: ['Bio', 'Chemistry', 'Backend Lead'],
      startDate: '2026-11-15',
      endDate: '2027-05-15',
      timelineDisplay: '15 Nov 2026 – 15 May 2027',
      status: 'Active',
      allocations: [
        this.makeAlloc('b1', 'Jhon Doe', 'EMP-100', 'JD', '#1D4ED8', '#FFFFFF', 'Bio', '2026-11-15', '2027-05-15'),
        this.makeAlloc('b2', 'Rahul Mehta', 'EMP-101', 'RM', '#0F172A', '#FFFFFF', 'Chemistry', '2026-11-15', '2027-05-15'),
        this.makeAlloc('b3', 'Priya Nair', 'E614', 'PN', '#DBEAFE', '#1E3A8A', 'Backend Lead', '2026-11-15', '2027-05-15'),
        this.makeAlloc('b4', 'Vikram Singh', 'EMP-105', 'VS', '#475569', '#FFFFFF', 'QA Engineer', '2026-11-15', '2027-05-15'),
        this.makeAlloc('b5', 'Rohan Iyer', 'E103', 'RI', '#FEF3C7', '#D97706', 'QA Engineer', '2026-11-15', '2027-05-15'),
        this.makeAlloc('b6', 'Aarav Mehta', 'E101', 'AM', '#E0E7FF', '#4338CA', 'UI/UX Design', '2026-11-15', '2027-05-15'),
      ],
    },
    {
      id: 'prj-3',
      name: 'Evolvus 360 Application',
      description: 'UI/UX design and development for Evolvus 360 platform.',
      managers: ['Akash Rao'],
      workTypes: ['Full-Stack Dev', 'UI/UX Design', 'Backend Lead', 'QA Engineer', 'DevOps & Cloud'],
      startDate: '2026-11-30',
      endDate: '2026-12-30',
      timelineDisplay: '30 Nov 2026 – 30 Dec 2026',
      status: 'Active',
      allocations: [
        this.makeAlloc('c1', 'Marcus Vance', 'EV-002140', 'MV', '#DBEAFE', '#2563EB', 'Full-Stack Dev', '2026-08-01', '2027-02-15'),
        this.makeAlloc('c2', 'Elena Rostova', 'EV-002141', 'ER', '#F3E8FF', '#7C3AED', 'UI/UX Design', '2026-08-01', ''),
        this.makeAlloc('c3', 'Devansh Patel', 'EV-002142', 'DP', '#DCFCE7', '#15803D', 'Backend Lead', '2026-08-05', '2027-03-30'),
        this.makeAlloc('c4', 'Sophia Chen', 'EV-002143', 'SC', '#FEF3C7', '#D97706', 'QA Engineer', '2026-08-05', '2027-03-30'),
        this.makeAlloc('c5', "Liam O'Connor", 'EV-002144', 'LO', '#CFFAFE', '#0E7490', 'DevOps & Cloud', '2026-08-05', '2027-03-30'),
      ],
    },
    {
      id: 'prj-4',
      name: 'Automated Payroll Engine',
      description: 'Automated payroll calculation and statutory tax compliance.',
      managers: ['Priya Nair'],
      workTypes: ['Backend Lead', 'QA Engineer'],
      startDate: '2026-07-01',
      endDate: '2026-11-10',
      timelineDisplay: '01 Jul 2026 – 10 Nov 2026',
      status: 'Completed',
      allocations: [
        this.makeAlloc('d1', 'Devansh Patel', 'EV-002142', 'DP', '#DCFCE7', '#15803D', 'Backend Lead', '2026-07-01', '2026-11-10'),
        this.makeAlloc('d2', 'Neha Kulkarni', 'E102', 'NK', '#F3E8FF', '#7C3AED', 'QA Engineer', '2026-07-01', '2026-11-10'),
      ],
    },
  ]);

  getProjectById(id: string): ProjectRecord | undefined {
    return this.projects().find((p) => p.id === id);
  }

  addProject(payload: {
    name: string;
    description: string;
    manager: string;
    workTypes: string[];
    startDate: string;
    endDate: string;
  }): ProjectRecord {
    const newProject: ProjectRecord = {
      id: `prj-${Date.now()}`,
      name: payload.name.trim(),
      description: payload.description.trim(),
      managers: payload.manager ? [payload.manager] : [],
      workTypes: [...payload.workTypes],
      startDate: payload.startDate,
      endDate: payload.endDate,
      timelineDisplay: this.formatTimeline(payload.startDate, payload.endDate),
      status: 'Active',
      allocations: [],
    };
    this.projects.update((list) => [newProject, ...list]);
    return newProject;
  }

  updateProjectDetails(
    id: string,
    payload: {
      name: string;
      description: string;
      manager: string;
      workTypes: string[];
      startDate: string;
      endDate: string;
    }
  ): void {
    this.projects.update((list) =>
      list.map((p) =>
        p.id === id
          ? {
              ...p,
              name: payload.name.trim(),
              description: payload.description.trim(),
              managers: payload.manager ? [payload.manager] : [],
              workTypes: [...payload.workTypes],
              startDate: payload.startDate,
              endDate: payload.endDate,
              timelineDisplay: this.formatTimeline(payload.startDate, payload.endDate),
            }
          : p
      )
    );
  }

  assignEmployeesToProject(
    projectId: string,
    selectedEmployees: ProjectEmployeeDirectoryItem[]
  ): void {
    this.projects.update((list) =>
      list.map((p) => {
        if (p.id !== projectId) return p;
        const existingCodes = new Set(p.allocations.map((a) => a.employeeCode));
        const added: ProjectAllocationItem[] = selectedEmployees
          .filter((emp) => !existingCodes.has(emp.employeeCode))
          .map((emp) => ({
            id: `alloc-${Date.now()}-${emp.employeeCode}`,
            employeeId: emp.id,
            employeeName: emp.name,
            employeeCode: emp.employeeCode,
            initials: emp.initials,
            avatarBg: emp.avatarBg,
            avatarColor: emp.avatarColor,
            workType: emp.designation,
            startDate: p.startDate || '2026-11-15',
            endDate: p.endDate || '',
            status: 'Active',
          }));
        return { ...p, allocations: [...p.allocations, ...added] };
      })
    );
  }

  saveAllocation(
    projectId: string,
    allocation: Omit<ProjectAllocationItem, 'id'> & { id?: string }
  ): void {
    this.projects.update((list) =>
      list.map((p) => {
        if (p.id !== projectId) return p;
        if (allocation.id) {
          return {
            ...p,
            allocations: p.allocations.map((a) =>
              a.id === allocation.id ? { ...a, ...allocation, id: a.id } : a
            ),
          };
        }
        const created: ProjectAllocationItem = {
          ...allocation,
          id: `alloc-${Date.now()}`,
        };
        return { ...p, allocations: [created, ...p.allocations] };
      })
    );
  }

  removeAllocation(projectId: string, allocationId: string): void {
    this.projects.update((list) =>
      list.map((p) =>
        p.id === projectId
          ? {
              ...p,
              allocations: p.allocations.filter((a) => a.id !== allocationId),
            }
          : p
      )
    );
  }

  private makeAlloc(
    id: string,
    name: string,
    code: string,
    initials: string,
    avatarBg: string,
    avatarColor: string,
    workType: string,
    startDate: string,
    endDate: string
  ): ProjectAllocationItem {
    return {
      id,
      employeeId: id,
      employeeName: name,
      employeeCode: code,
      initials,
      avatarBg,
      avatarColor,
      workType,
      startDate,
      endDate,
      status: 'Active',
    };
  }

  private formatTimeline(startIso: string, endIso: string): string {
    const startText = this.formatShortDate(startIso);
    if (!endIso) return `${startText} – Ongoing`;
    return `${startText} – ${this.formatShortDate(endIso)}`;
  }

  private formatShortDate(iso: string): string {
    if (!iso) return '—';
    const parts = iso.split('-').map(Number);
    if (parts.length !== 3 || parts.some(Number.isNaN)) return iso;
    const d = new Date(parts[0], parts[1] - 1, parts[2]);
    return d.toLocaleDateString('en-GB', {
      day: '2-digit',
      month: 'short',
      year: 'numeric',
    });
  }
}
