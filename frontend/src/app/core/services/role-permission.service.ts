import { Injectable, inject } from '@angular/core';
import { AuthService } from './auth.service';

@Injectable({ providedIn: 'root' })
export class RolePermissionService {
  private readonly auth = inject(AuthService);

  can(_legacyRole: string, permissionCode: string): boolean {
    return this.auth.hasPermission(permissionCode);
  }
}
