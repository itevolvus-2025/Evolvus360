import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  ViewChild,
  inject,
  signal,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterLink } from '@angular/router';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import { ButtonComponent } from '../../../../shared/ui/button/button.component';
import { NotificationService } from '../../../../core/services/notification.service';
import {
  AttendanceImportResult,
  EmployeeAttendanceService,
} from '../../data-access/employee-attendance.service';

@Component({
  selector: 'app-public-upload-attendance',
  standalone: true,
  imports: [CommonModule, RouterLink, IconComponent, ButtonComponent],
  templateUrl: './public-upload-attendance.component.html',
  styleUrl: './public-upload-attendance.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class PublicUploadAttendanceComponent {
  private readonly attendanceService = inject(EmployeeAttendanceService);
  private readonly notification = inject(NotificationService);

  @ViewChild('excelInput') excelInput?: ElementRef<HTMLInputElement>;

  readonly selectedFile = signal<File | null>(null);
  readonly isDragging = signal(false);
  readonly isUploading = signal(false);
  readonly uploadError = signal('');
  readonly importResult = signal<AttendanceImportResult | null>(null);

  triggerFileBrowse(): void {
    this.excelInput?.nativeElement?.click();
  }

  onFileSelected(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    if (file) {
      this.pickFile(file);
    }
    input.value = '';
  }

  onDragOver(event: DragEvent): void {
    event.preventDefault();
    this.isDragging.set(true);
  }

  onDragLeave(event: DragEvent): void {
    event.preventDefault();
    this.isDragging.set(false);
  }

  onDrop(event: DragEvent): void {
    event.preventDefault();
    this.isDragging.set(false);
    const file = event.dataTransfer?.files?.[0];
    if (file) {
      this.pickFile(file);
    }
  }

  clearFile(): void {
    this.selectedFile.set(null);
    this.uploadError.set('');
    this.importResult.set(null);
  }

  private pickFile(file: File): void {
    const ext = file.name.split('.').pop()?.toLowerCase() || '';
    if (ext !== 'xlsx') {
      const msg = 'Please select a valid .xlsx Excel workbook.';
      this.uploadError.set(msg);
      this.selectedFile.set(null);
      this.notification.show(msg, 'error');
      return;
    }
    this.selectedFile.set(file);
    this.uploadError.set('');
    this.importResult.set(null);
  }

  submitUpload(): void {
    const file = this.selectedFile();
    if (!file || this.isUploading()) return;

    this.isUploading.set(true);
    this.uploadError.set('');
    this.importResult.set(null);

    this.attendanceService.importPublicExcel(file).subscribe({
      next: (res) => {
        const data = res.data;
        this.isUploading.set(false);
        this.importResult.set(data);

        if (data.imported_count > 0) {
          this.notification.show(
            `${data.imported_count} attendance record(s) saved successfully.`,
            'success'
          );
        }

        if (data.unmatched_names && data.unmatched_names.length > 0) {
          const msg = `Employee name(s) not matched: ${data.unmatched_names.join(', ')}`;
          this.uploadError.set(msg);
          this.notification.show(msg, 'error');
        } else if (data.imported_count === 0) {
          const msg =
            'No matching active employee attendance records were found in the Excel sheet.';
          this.uploadError.set(msg);
          this.notification.show(msg, 'error');
        }
      },
      error: (err) => {
        this.isUploading.set(false);
        const msg = err.message || 'Excel attendance import failed.';
        this.uploadError.set(msg);
        this.notification.show(msg, 'error');
      },
    });
  }

  formatFileSize(bytes: number): string {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }
}
