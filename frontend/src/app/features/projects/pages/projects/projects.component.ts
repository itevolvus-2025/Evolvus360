import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  OnInit,
  signal,
  WritableSignal,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import { DropdownComponent } from '../../../../shared/ui/dropdown';
import { forkJoin } from 'rxjs';
import { NotificationService } from '../../../../core/services/notification.service';
import {
  ProjectDto,
  ProjectManagementService,
  ProjectTeamAssignment,
} from '../../data-access/project-management.service';

export interface ProjectItem {
  id: string;
  name: string;
  code: string;
  client: string;
  lead: string;
  teamSize: number;
  progress: number;
  status: 'In Progress' | 'Completed' | 'Planning' | 'On Hold';
  dueDate: string;
  budget: string;
  managers: ProjectTeamAssignment[];
  members: ProjectTeamAssignment[];
}

@Component({
  selector: 'app-projects',
  standalone: true,
  imports: [CommonModule, FormsModule, IconComponent, DropdownComponent],
  templateUrl: './projects.component.html',
  styleUrl: './projects.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ProjectsComponent implements OnInit {
  private readonly projectApi = inject(ProjectManagementService);
  private readonly notification = inject(NotificationService);
  readonly searchQuery = signal('');
  readonly statusFilter = signal('All');
  readonly isLoading = signal(true);
  readonly deletingProjectIds = signal<Set<string>>(new Set());
  readonly detachingIds = signal<Set<string>>(new Set());

  readonly statusOptions = [
    { label: 'All Statuses', value: 'All' },
    { label: 'In Progress', value: 'In Progress' },
    { label: 'Planning', value: 'Planning' },
    { label: 'Completed', value: 'Completed' },
    { label: 'On Hold', value: 'On Hold' },
  ];

  readonly projects = signal<ProjectItem[]>([]);

  ngOnInit(): void {
    this.loadProjects();
  }

  loadProjects(): void {
    this.isLoading.set(true);
    this.projectApi.listProjects().subscribe({
      next: (response) => {
        const projects = response.data.map((project) => this.toProjectItem(project));
        if (!projects.length) {
          this.projects.set([]);
          this.isLoading.set(false);
          return;
        }
        forkJoin(
          projects.map((project) =>
            forkJoin({
              managers: this.projectApi.listManagers(project.id),
              members: this.projectApi.listMembers(project.id),
            }),
          ),
        ).subscribe({
          next: (teams) => {
            this.projects.set(
              projects.map((project, index) => ({
                ...project,
                managers: teams[index].managers.data,
                members: teams[index].members.data,
                lead: teams[index].managers.data.map((item) => item.name).join(', ') || '—',
                teamSize: teams[index].members.data.length,
              })),
            );
            this.isLoading.set(false);
          },
          error: (error: Error) => {
            this.isLoading.set(false);
            this.notification.error(error.message || 'Unable to load project teams.');
          },
        });
      },
      error: (error: Error) => {
        this.isLoading.set(false);
        this.notification.error(error.message || 'Unable to load projects.');
      },
    });
  }

  private toProjectItem(project: ProjectDto): ProjectItem {
    const statusMap: Record<string, ProjectItem['status']> = {
      ACTIVE: 'In Progress',
      COMPLETED: 'Completed',
      ON_HOLD: 'On Hold',
      INACTIVE: 'Planning',
    };
    return {
      id: project.id,
      name: project.project_name,
      code: `PRJ-${project.id.slice(0, 8).toUpperCase()}`,
      client: project.description || 'Project',
      lead: '—',
      teamSize: 0,
      progress: project.status === 'COMPLETED' ? 100 : 0,
      status: statusMap[project.status] || 'Planning',
      dueDate: project.end_date || '—',
      budget: '—',
      managers: [],
      members: [],
    };
  }

  deleteProject(project: ProjectItem): void {
    const confirmed = window.confirm(
      `Delete "${project.name}"? All assigned members will be released and all managers will be detached from this project.`,
    );
    if (!confirmed) return;
    this.setPending(this.deletingProjectIds, project.id, true);
    this.projectApi.deleteProject(project.id).subscribe({
      next: (response) => {
        this.setPending(this.deletingProjectIds, project.id, false);
        this.notification.show(response.message || 'Project deleted successfully.', 'success');
        this.loadProjects();
      },
      error: (error: Error) => {
        this.setPending(this.deletingProjectIds, project.id, false);
        this.notification.error(error.message || 'Unable to delete project.');
      },
    });
  }

  detachMember(project: ProjectItem, member: ProjectTeamAssignment): void {
    if (!window.confirm(`Release ${member.name} from "${project.name}"?`)) return;
    const key = `${project.id}:${member.employee_id}`;
    this.setPending(this.detachingIds, key, true);
    this.projectApi.detachMember(project.id, member.employee_id).subscribe({
      next: (response) => {
        this.setPending(this.detachingIds, key, false);
        this.notification.show(response.message || `${member.name} was released.`, 'success');
        this.refreshProjectTeams(project.id);
      },
      error: (error: Error) => {
        this.setPending(this.detachingIds, key, false);
        this.notification.error(error.message || `Unable to release ${member.name}.`);
      },
    });
  }

  detachManager(project: ProjectItem, manager: ProjectTeamAssignment): void {
    if (!window.confirm(`Detach ${manager.name} from managing "${project.name}"?`)) return;
    const key = `${project.id}:${manager.employee_id}`;
    this.setPending(this.detachingIds, key, true);
    this.projectApi.detachManager(project.id, manager.employee_id).subscribe({
      next: (response) => {
        this.setPending(this.detachingIds, key, false);
        this.notification.show(response.message || `${manager.name} was detached.`, 'success');
        this.refreshProjectTeams(project.id);
      },
      error: (error: Error) => {
        this.setPending(this.detachingIds, key, false);
        this.notification.error(error.message || `Unable to detach ${manager.name}.`);
      },
    });
  }

  isDetaching(projectId: string, employeeId: string): boolean {
    return this.detachingIds().has(`${projectId}:${employeeId}`);
  }

  private refreshProjectTeams(projectId: string): void {
    forkJoin({
      managers: this.projectApi.listManagers(projectId),
      members: this.projectApi.listMembers(projectId),
    }).subscribe({
      next: ({ managers, members }) => {
        this.projects.update((items) =>
          items.map((project) =>
            project.id === projectId
              ? {
                  ...project,
                  managers: managers.data,
                  members: members.data,
                  lead: managers.data.map((item) => item.name).join(', ') || '—',
                  teamSize: members.data.length,
                }
              : project,
          ),
        );
      },
      error: (error: Error) => this.notification.error(error.message || 'Unable to refresh the project team.'),
    });
  }

  private setPending(target: WritableSignal<Set<string>>, id: string, pending: boolean): void {
    target.update((current) => {
      const next = new Set(current);
      if (pending) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  readonly activeProjectsCount = computed(
    () => this.projects().filter((p) => p.status === 'In Progress').length
  );
  readonly completedProjectsCount = computed(
    () => this.projects().filter((p) => p.status === 'Completed').length
  );
  readonly planningProjectsCount = computed(
    () => this.projects().filter((p) => p.status === 'Planning').length
  );

  readonly filteredProjects = computed(() => {
    let list = this.projects();
    const filter = this.statusFilter();
    const query = this.searchQuery().trim().toLowerCase();

    if (filter !== 'All') {
      list = list.filter((p) => p.status === filter);
    }

    if (query) {
      list = list.filter(
        (p) =>
          p.name.toLowerCase().includes(query) ||
          p.code.toLowerCase().includes(query) ||
          p.lead.toLowerCase().includes(query) ||
          p.client.toLowerCase().includes(query)
      );
    }

    return list;
  });
}
