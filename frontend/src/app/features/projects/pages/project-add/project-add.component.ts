import { CommonModule } from '@angular/common';
import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';

import { DropdownComponent, DropdownOption } from '../../../../shared/ui/dropdown/dropdown.component';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import { ProjectManagementService } from '../../data-access/project-management.service';

@Component({
  selector: 'app-project-add',
  standalone: true,
  imports: [CommonModule, FormsModule, DropdownComponent, IconComponent],
  templateUrl: './project-add.component.html',
  styleUrl: './project-add.component.scss',
})
export class ProjectAddComponent {
  private readonly projectService = inject(ProjectManagementService);
  private readonly router = inject(Router);

  readonly projectName = signal('');
  readonly projectDescription = signal('');
  readonly projectManager = signal('');
  readonly selectedWorkTypes = signal<string[]>([]);
  readonly workTypeInput = signal('');
  readonly workTypeMenuOpen = signal(false);
  readonly startDate = signal('');
  readonly endDate = signal('');

  readonly submitted = signal(false);
  readonly errorMessage = signal('');

  readonly managerOptions: DropdownOption[] = this.projectService.managerDirectory.map(
    (name) => ({ label: name, value: name })
  );

  readonly filteredWorkTypeSuggestions = computed(() => {
    const query = this.workTypeInput().trim().toLowerCase();
    const chosen = new Set(this.selectedWorkTypes().map((w) => w.toLowerCase()));
    return this.projectService.defaultWorkTypes.filter(
      (item) =>
        !chosen.has(item.toLowerCase()) &&
        (!query || item.toLowerCase().includes(query))
    );
  });

  onManagerChange(val: string | number | null): void {
    this.projectManager.set(val ? String(val) : '');
  }

  toggleWorkTypeMenu(): void {
    this.workTypeMenuOpen.update((v) => !v);
  }

  openWorkTypeMenu(): void {
    this.workTypeMenuOpen.set(true);
  }

  closeWorkTypeMenuDelayed(): void {
    setTimeout(() => {
      this.workTypeMenuOpen.set(false);
    }, 150);
  }

  addWorkType(raw?: string): void {
    const value = (raw ?? this.workTypeInput()).trim();
    if (!value) return;
    const exists = this.selectedWorkTypes().some(
      (w) => w.toLowerCase() === value.toLowerCase()
    );
    if (!exists) {
      this.selectedWorkTypes.update((list) => [...list, value]);
    }
    this.workTypeInput.set('');
  }

  onWorkTypeKeydown(event: KeyboardEvent): void {
    if (event.key === 'Enter') {
      event.preventDefault();
      this.addWorkType();
    } else if (event.key === 'Escape') {
      this.workTypeMenuOpen.set(false);
    }
  }

  removeWorkType(item: string): void {
    this.selectedWorkTypes.update((list) => list.filter((w) => w !== item));
  }

  submitProject(): void {
    this.submitted.set(true);
    this.errorMessage.set('');

    const name = this.projectName().trim();
    const description = this.projectDescription().trim();
    const manager = this.projectManager().trim();
    const startDate = this.startDate().trim();
    const endDate = this.endDate().trim();

    if (!name || !description || !manager || !startDate) {
      this.errorMessage.set('Please fill all mandatory fields marked with *.');
      return;
    }

    if (endDate && endDate < startDate) {
      this.errorMessage.set('End date cannot be earlier than Start date.');
      return;
    }

    this.projectService.addProject({
      name,
      description,
      manager,
      workTypes: this.selectedWorkTypes(),
      startDate,
      endDate,
    });

    void this.router.navigateByUrl('/projects');
  }
}
