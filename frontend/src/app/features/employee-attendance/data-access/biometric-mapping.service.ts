import { Injectable, inject } from '@angular/core';
import { ApiService } from '../../../core/services/api.service';
import { environment } from '../../../../environments/environment';

export interface MappingEmployee {
  id: string;
  name: string;
  first_name?: string;
  last_name?: string;
  employee_code: string;
  department: string;
  designation: string;
  employment_status?: string;
  is_active?: boolean;
  biometric_employee_code: string | null;
}

export interface MappingRow {
  biometric_employee_code: string;
  biometric_employee_name: string;
  status: 'MAPPED' | 'SUGGESTED_MATCH' | 'MULTIPLE_MATCHES' | 'UNMAPPED' | 'CONFLICT' | 'INACTIVE';
  mapped_employee: MappingEmployee | null;
  suggestions: MappingEmployee[];
  selectedId?: string;
  reviewed?: boolean;
}

export interface MappingPreview {
  row_count: number;
  auto_mapped_count: number;
  imported_attendance_count: number;
  punches_created: number;
  skipped_unmapped: number;
  skipped_inactive: number;
  imported_dates: string[];
  employees: MappingRow[];
  counts: Record<string, number>;
}

export interface AttendanceImportSummary {
  row_count: number;
  auto_mapped_count: number;
  imported_count: number;
  punches_created: number;
  skipped_unmapped: number;
  skipped_inactive: number;
  dates: string[];
}

@Injectable({ providedIn: 'root' })
export class BiometricMappingService {
  private readonly api = inject(ApiService);
  private readonly baseUrl = environment.apiUrl.replace(/\/$/, '');
  private readonly root = `${this.baseUrl}/biometric-mapping`;
  private readonly attendanceRoot = `${this.baseUrl}/attendance`;

  preview(file: File) {
    const body = new FormData();
    body.append('file', file);
    return this.api.postForm<MappingPreview>(`${this.root}/preview`, body);
  }

  importAttendance(file: File) {
    const body = new FormData();
    body.append('file', file);
    return this.api.postForm<AttendanceImportSummary>(`${this.attendanceRoot}/import`, body);
  }

  employees(query: string) {
    return this.api.get<MappingEmployee[]>(`${this.root}/employees`, { q: query });
  }

  confirm(mappings: { biometric_employee_code: string; employee_id: string }[], reason: string) {
    return this.api.post<{ confirmed: number }>(`${this.root}/confirm`, { mappings, reason });
  }
}
