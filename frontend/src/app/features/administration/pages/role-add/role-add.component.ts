import {
  ChangeDetectionStrategy,
  Component,
  inject,
  signal,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import { NotificationService } from '../../../../core/services/notification.service';
import { AuthMenuDto, PermissionDto } from '../../../../core/models/api.models';
import { forkJoin, switchMap } from 'rxjs';
import { RoleService, RoleStatus } from '../../data-access/role.service';

import { DropdownComponent, DropdownOption } from '../../../../shared/ui/dropdown';

@Component({
  selector: 'app-role-add',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink, IconComponent, DropdownComponent],
  templateUrl: './role-add.component.html',
  styleUrl: './role-add.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class RoleAddComponent {
  private readonly router = inject(Router);
  private readonly roleService = inject(RoleService);
  private readonly notification = inject(NotificationService);

  // Form Fields
  readonly roleName = signal('');
  readonly purpose = signal('');
  readonly status = signal<RoleStatus>('Active');
  readonly effectiveDate = signal('');

  readonly statusOptions: DropdownOption[] = [
    { label: 'Active', value: 'Active' },
    { label: 'Deactive', value: 'Deactive' },
    { label: 'Inactive', value: 'Inactive' },
  ];

  // Permissions array centralized and passed to/from API
  readonly availablePermissions = signal<PermissionDto[]>([]);
  readonly availableMenus = signal<AuthMenuDto[]>([]);
  readonly selectedMenus = signal<string[]>([]);

  readonly selectedPermissions = signal<string[]>([]);
  readonly allPermissionsSelected = () => this.availablePermissions().length > 0
    && this.availablePermissions().every((permission) => this.selectedPermissions().includes(permission.id));

  readonly isSaving = signal(false);

  constructor() {
    forkJoin({ permissions: this.roleService.listPermissions(), menus: this.roleService.listMenus() }).subscribe({
      next: ({ permissions, menus }) => { this.availablePermissions.set(permissions); this.availableMenus.set(menus); },
      error: (error: Error) => this.notification.show(error.message || 'Unable to load permissions and menus.', 'error'),
    });
  }

  isPermissionChecked(perm: string): boolean {
    return this.selectedPermissions().includes(perm);
  }

  togglePermission(perm: string): void {
    this.selectedPermissions.update((list) => {
      if (list.includes(perm)) {
        return list.filter((p) => p !== perm);
      }
      return [...list, perm];
    });
  }

  toggleAllPermissions(): void {
    this.selectedPermissions.set(this.allPermissionsSelected() ? [] : this.availablePermissions().map(({ id }) => id));
  }

  isMenuChecked(id: string): boolean { return this.selectedMenus().includes(id); }
  toggleMenu(id: string): void { this.selectedMenus.update((items) => items.includes(id) ? items.filter((item) => item !== id) : [...items, id]); }

  saveRole(): void {
    if (this.isSaving()) return;

    const name = this.roleName().trim();
    if (!name) {
      this.notification.show('Role name is mandatory', 'error');
      return;
    }

    if (!/^[\p{L}\s]+$/u.test(name)) {
      this.notification.show('Role name can contain letters and spaces only. Numbers and special characters are not allowed.', 'error');
      return;
    }

    if (!this.status()) {
      this.notification.show('Please select a status', 'error');
      return;
    }

    this.isSaving.set(true);

    this.roleService
      .addRole({
        role: name,
        purpose: this.purpose().trim() || 'Standard enterprise role',
        status: this.status(),
        scope: 'Department',
        effectiveDate: this.effectiveDate().trim() || new Date().toISOString().slice(0, 10),
      })
      .pipe(switchMap((created) => {
        if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(String(created.id))) {
          throw new Error('The role was not saved by the server, so its permissions and menus were not assigned.');
        }
        return forkJoin([
          this.roleService.replaceRolePermissions(created.id, this.selectedPermissions()),
          this.roleService.replaceRoleMenus(created.id, this.selectedMenus()),
        ]);
      }))
      .subscribe({
        next: () => {
          this.isSaving.set(false);
          this.notification.show(`Role "${name}" created successfully!`, 'success');
          void this.router.navigateByUrl('/administration');
        },
        error: (err: Error) => {
          this.isSaving.set(false);
          this.notification.show(err.message || 'Failed to create role', 'error');
        },
      });
  }
}
