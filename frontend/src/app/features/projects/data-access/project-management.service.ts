import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { ApiResponse } from '../../../core/models/api.models';
import { ApiService } from '../../../core/services/api.service';
import { API_ENDPOINTS } from '../../../core/constants/api-endpoints';

export interface ProjectDto {
  id: string;
  project_name: string;
  description: string | null;
  start_date: string | null;
  end_date: string | null;
  status: string;
}

export interface ProjectTeamAssignment {
  employee_id: string;
  name: string;
  assigned_at: string;
}

@Injectable({ providedIn: 'root' })
export class ProjectManagementService {
  private readonly api = inject(ApiService);

  listProjects(): Observable<ApiResponse<ProjectDto[]>> {
    return this.api.get<ProjectDto[]>(API_ENDPOINTS.projects.list, {
      page: 1,
      page_size: 100,
    });
  }

  listManagers(projectId: string): Observable<ApiResponse<ProjectTeamAssignment[]>> {
    return this.api.get<ProjectTeamAssignment[]>(API_ENDPOINTS.projects.managers(projectId), {
      page: 1,
      page_size: 100,
    });
  }

  listMembers(projectId: string): Observable<ApiResponse<ProjectTeamAssignment[]>> {
    return this.api.get<ProjectTeamAssignment[]>(API_ENDPOINTS.projects.members(projectId), {
      page: 1,
      page_size: 100,
    });
  }

  deleteProject(projectId: string): Observable<ApiResponse<null>> {
    return this.api.delete<null>(API_ENDPOINTS.projects.delete(projectId));
  }

  detachManager(projectId: string, employeeId: string): Observable<ApiResponse<null>> {
    return this.api.delete<null>(API_ENDPOINTS.projects.manager(projectId, employeeId));
  }

  detachMember(projectId: string, employeeId: string): Observable<ApiResponse<null>> {
    return this.api.delete<null>(API_ENDPOINTS.projects.member(projectId, employeeId));
  }
}
