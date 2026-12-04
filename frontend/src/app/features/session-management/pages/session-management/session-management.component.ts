import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  OnDestroy,
  QueryList,
  ViewChildren,
  computed,
  inject,
  signal,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { IconComponent } from '../../../../shared/ui/icon/icon.component';
import { ButtonComponent } from '../../../../shared/ui/button/button.component';
import { DataTableComponent } from '../../../../shared/ui/data-table';
import { DropdownComponent, DropdownOption } from '../../../../shared/ui/dropdown';
import { NotificationService } from '../../../../core/services/notification.service';
import {
  SessionManagementService,
  WorkLocationOption,
} from '../../data-access/session-management.service';

@Component({
  selector: 'app-session-management',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    IconComponent,
    ButtonComponent,
    DataTableComponent,
    DropdownComponent,
  ],
  templateUrl: './session-management.component.html',
  styleUrl: './session-management.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class SessionManagementComponent implements OnDestroy {
  readonly sessionService = inject(SessionManagementService);
  private readonly notification = inject(NotificationService);

  @ViewChildren('otpInput') otpInputs?: QueryList<ElementRef<HTMLInputElement>>;

  readonly selectedLocation = signal<WorkLocationOption>(
    this.sessionService.activeLocation()
  );

  readonly locationOptions: DropdownOption[] = [
    { label: 'Office', value: 'Office' },
    { label: 'Work from Home', value: 'Work from Home' },
    { label: 'Client Site', value: 'Client Site' },
  ];

  // OTP Modal state
  readonly showStartConfirmation = signal(false);
  readonly showOtpModal = signal(false);
  readonly otpMode = signal<'start' | 'stop'>('start');
  readonly otpDigits = signal<string[]>(['', '', '', '', '', '']);
  readonly generatedOtp = signal<string>('');
  readonly otpCountdown = signal<number>(45);
  readonly otpError = signal<string>('');

  private otpTimer: ReturnType<typeof setInterval> | null = null;

  readonly isOtpComplete = computed(() =>
    this.otpDigits().every((digit) => /^\d$/.test(digit))
  );

  readonly formattedOtpCountdown = computed(() => {
    const secs = Math.max(0, this.otpCountdown());
    const mins = Math.floor(secs / 60);
    const rem = secs % 60;
    return `${String(mins).padStart(2, '0')}:${String(rem).padStart(2, '0')}`;
  });

  ngOnDestroy(): void {
    this.clearOtpTimer();
  }

  openOtpModal(mode: 'start' | 'stop'): void {
    if (mode === 'start' && !this.showStartConfirmation()) {
      this.showStartConfirmation.set(true);
      return;
    }
    this.showStartConfirmation.set(false);
    this.otpMode.set(mode);
    this.otpDigits.set(['', '', '', '', '', '']);
    this.otpError.set('');
    this.issueNewOtp();
    this.showOtpModal.set(true);
    setTimeout(() => this.focusOtpBox(0), 60);
  }

  closeOtpModal(): void {
    this.showOtpModal.set(false);
    this.clearOtpTimer();
    this.otpError.set('');
  }

  resendOtp(): void {
    this.otpDigits.set(['', '', '', '', '', '']);
    this.otpError.set('');
    this.issueNewOtp();
    setTimeout(() => this.focusOtpBox(0), 40);
  }

  onOtpInput(index: number, event: Event): void {
    const input = event.target as HTMLInputElement;
    const raw = (input.value || '').replace(/\D/g, '');
    const digit = raw ? raw[raw.length - 1] : '';
    input.value = digit;

    this.otpDigits.update((arr) => {
      const next = [...arr];
      next[index] = digit;
      return next;
    });
    this.otpError.set('');

    if (digit && index < 5) {
      this.focusOtpBox(index + 1);
    }
  }

  onOtpKeydown(index: number, event: KeyboardEvent): void {
    if (event.key === 'Backspace') {
      const current = this.otpDigits()[index];
      if (!current && index > 0) {
        event.preventDefault();
        this.otpDigits.update((arr) => {
          const next = [...arr];
          next[index - 1] = '';
          return next;
        });
        this.focusOtpBox(index - 1);
      }
      return;
    }

    if (event.key === 'ArrowLeft' && index > 0) {
      event.preventDefault();
      this.focusOtpBox(index - 1);
      return;
    }

    if (event.key === 'ArrowRight' && index < 5) {
      event.preventDefault();
      this.focusOtpBox(index + 1);
    }
  }

  onOtpPaste(event: ClipboardEvent): void {
    const pasted = (event.clipboardData?.getData('text') || '')
      .replace(/\D/g, '')
      .slice(0, 6);
    if (!pasted) return;
    event.preventDefault();

    const filled = ['', '', '', '', '', ''];
    for (let i = 0; i < pasted.length; i++) {
      filled[i] = pasted[i];
    }
    this.otpDigits.set(filled);
    this.otpError.set('');
    this.focusOtpBox(Math.min(pasted.length, 5));
  }

  verifyAndConfirmOtp(): void {
    if (!this.isOtpComplete()) {
      this.otpError.set('Please enter all 6 digits of the verification OTP.');
      return;
    }

    if (this.otpCountdown() <= 0) {
      this.otpError.set('OTP expired. Please click Resend OTP to generate a new code.');
      return;
    }

    const entered = this.otpDigits().join('');
    if (entered !== this.generatedOtp()) {
      this.otpError.set(
        `Invalid verification code. Please enter ${this.generatedOtp()} (demo code).`
      );
      return;
    }

    const mode = this.otpMode();
    this.closeOtpModal();

    if (mode === 'stop') {
      const completed = this.sessionService.stopSession();
      if (completed) {
        this.notification.show(
          `Work session stopped (${completed.duration}) and added to history.`,
          'info'
        );
      }
      return;
    }

    this.sessionService.startSession(this.selectedLocation());
    this.notification.show(
      `${this.selectedLocation()} work session started.`,
      'success'
    );
  }

  private issueNewOtp(): void {
    const code = String(Math.floor(100000 + Math.random() * 900000));
    this.generatedOtp.set(code);
    this.otpCountdown.set(45);
    this.startOtpCountdown();
    this.notification.show(
      `Verification OTP sent to your email (Demo code: ${code})`,
      'info'
    );
  }

  private startOtpCountdown(): void {
    this.clearOtpTimer();
    this.otpTimer = setInterval(() => {
      this.otpCountdown.update((secs) => {
        if (secs <= 1) {
          this.clearOtpTimer();
          return 0;
        }
        return secs - 1;
      });
    }, 1000);
  }

  private clearOtpTimer(): void {
    if (this.otpTimer) {
      clearInterval(this.otpTimer);
      this.otpTimer = null;
    }
  }

  private focusOtpBox(index: number): void {
    const target = this.otpInputs?.get(index)?.nativeElement;
    if (target) {
      target.focus();
      target.select();
    }
  }
}
