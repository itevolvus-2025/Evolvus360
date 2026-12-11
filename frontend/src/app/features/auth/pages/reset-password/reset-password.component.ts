import { Component, OnInit, inject, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { CommonModule } from '@angular/common';
import { AuthService } from '../../../../core/services/auth.service';
import { NotificationService } from '../../../../core/services/notification.service';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import { AlertComponent } from '../../../../shared/ui/alert/alert.component';

@Component({
  selector: 'app-reset-password',
  standalone: true,
  imports: [CommonModule, ReactiveFormsModule, RouterLink, IconComponent, AlertComponent],
  templateUrl: './reset-password.component.html',
  styleUrl: './reset-password.component.scss'
})
export class ResetPasswordComponent implements OnInit {
  private readonly fb = inject(FormBuilder);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly auth = inject(AuthService);
  private readonly notification = inject(NotificationService);

  readonly token = signal('');
  readonly email = signal('');
  readonly isTemporaryPasswordChange = signal(false);
  readonly passwordVisible = signal(false);
  readonly confirmPasswordVisible = signal(false);

  readonly isLoading = signal(false);
  readonly errorMessage = signal('');
  readonly successMessage = signal('');

  readonly form = this.fb.nonNullable.group({
    newPassword: ['', [Validators.required, Validators.minLength(8), Validators.maxLength(128)]],
    confirmPassword: ['', [Validators.required, Validators.minLength(8), Validators.maxLength(128)]],
  });

  ngOnInit(): void {
    this.isTemporaryPasswordChange.set(this.route.snapshot.data['temporaryPasswordChange'] === true);
    this.route.queryParams.subscribe((params) => {
      if (params['token']) {
        this.token.set(params['token']);
      }
      if (params['email']) {
        this.email.set(params['email']);
      }
    });
  }

  togglePasswordVisibility(): void {
    this.passwordVisible.update((v) => !v);
  }

  toggleConfirmPasswordVisibility(): void {
    this.confirmPasswordVisible.update((v) => !v);
  }

  // Password Strength Indicators
  hasMinLength(): boolean {
    return (this.form.controls.newPassword.value || '').length >= 8;
  }

  hasUppercase(): boolean {
    return /[A-Z]/.test(this.form.controls.newPassword.value || '');
  }

  hasLowercase(): boolean {
    return /[a-z]/.test(this.form.controls.newPassword.value || '');
  }

  hasNumber(): boolean {
    return /\d/.test(this.form.controls.newPassword.value || '');
  }

  hasSpecial(): boolean {
    return /[^A-Za-z0-9]/.test(this.form.controls.newPassword.value || '');
  }

  isPasswordStrong(): boolean {
    return (
      this.hasMinLength() &&
      this.hasUppercase() &&
      this.hasLowercase() &&
      this.hasNumber() &&
      this.hasSpecial()
    );
  }

  passwordsMatch(): boolean {
    const { newPassword, confirmPassword } = this.form.getRawValue();
    return newPassword.length > 0 && newPassword === confirmPassword;
  }

  isFormValid(): boolean {
    return (
      this.isPasswordStrong() &&
      this.passwordsMatch()
    );
  }

  submit(): void {
    if (!this.isTemporaryPasswordChange() && !this.token()) {
      this.errorMessage.set('Invalid or missing password reset token. Please request a new link.');
      return;
    }

    if (!this.isFormValid()) {
      this.form.markAllAsTouched();
      return;
    }

    this.isLoading.set(true);
    this.errorMessage.set('');
    this.successMessage.set('');

    const { newPassword, confirmPassword } = this.form.getRawValue();

    const request$ = this.isTemporaryPasswordChange()
      ? this.auth.changeTemporaryPassword({ new_password: newPassword, confirm_password: confirmPassword })
      : this.auth.resetPassword({
        token: this.token(),
        email: this.email() || undefined,
        new_password: newPassword,
        confirm_password: confirmPassword,
      });
    request$.subscribe({
        next: (result) => {
          this.isLoading.set(false);
          if (result.success) {
            const msg = result.message || 'Password updated successfully! Redirecting to login...';
            this.successMessage.set(msg);
            this.notification.show(msg, 'success');
            if (this.isTemporaryPasswordChange()) {
              this.auth.logout();
              return;
            }
            setTimeout(() => {
              void this.router.navigateByUrl('/auth/login');
            }, 2500);
          } else {
            const msg = result.message || 'Password reset failed. The link may have expired or is invalid.';
            this.errorMessage.set(msg);
            this.notification.show(msg, 'error');
          }
        },
        error: (err: Error) => {
          this.isLoading.set(false);
          const msg = err.message || 'An error occurred during password reset.';
          this.errorMessage.set(msg);
          this.notification.show(msg, 'error');
        },
      });
  }
}
