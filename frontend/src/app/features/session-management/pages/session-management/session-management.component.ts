import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  OnDestroy,
  OnInit,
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
export class SessionManagementComponent implements OnInit, OnDestroy {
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
  readonly otpCountdown = signal<number>(45);
  readonly otpError = signal<string>('');
  readonly otpBusy = signal<boolean>(false);

  readonly historySearch = signal('');
  readonly historyPage = signal(1);
  readonly historyPageSize = 10;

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

  ngOnInit(): void {
    this.sessionService.loadState();
    this.loadSessionHistory();
  }

  loadSessionHistory(): void {
    this.sessionService.loadHistory({
      search: this.historySearch(),
      page: this.historyPage(),
      pageSize: this.historyPageSize,
    });
  }

  onHistorySearchChange(val: string): void {
    this.historySearch.set(val);
    this.historyPage.set(1);
    this.loadSessionHistory();
  }

  onHistoryPageChange(page: number): void {
    this.historyPage.set(page);
    this.loadSessionHistory();
  }

  ngOnDestroy(): void {
    this.clearOtpTimer();
  }

  openOtpModal(mode: 'start' | 'stop'): void {
    if (this.otpBusy()) return;
    if (mode === 'start' && !this.showStartConfirmation()) {
      this.showStartConfirmation.set(true);
      return;
    }
    this.showStartConfirmation.set(false);
    this.otpMode.set(mode);
    this.otpDigits.set(['', '', '', '', '', '']);
    this.otpError.set('');
    this.requestServerOtp(mode, true);
  }

  closeOtpModal(): void {
    if (this.otpBusy()) return;
    this.showOtpModal.set(false);
    this.clearOtpTimer();
    this.otpError.set('');
  }

  resendOtp(): void {
    if (this.otpBusy()) return;
    this.otpDigits.set(['', '', '', '', '', '']);
    this.otpError.set('');
    this.requestServerOtp(this.otpMode(), false);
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
    if (this.otpBusy()) return;
    if (!this.isOtpComplete()) {
      this.otpError.set('Please enter all 6 digits of the verification OTP.');
      return;
    }

    if (this.otpCountdown() <= 0) {
      this.otpError.set('OTP expired. Please click Resend OTP to generate a new code.');
      return;
    }

    const entered = this.otpDigits().join('');
    const mode = this.otpMode();
    const location = this.selectedLocation();
    this.otpBusy.set(true);
    this.otpError.set('');

    this.sessionService.verifyOtp(mode, entered, location).subscribe({
      next: (res) => {
        this.otpBusy.set(false);
        this.showOtpModal.set(false);
        this.clearOtpTimer();
        const completed = res.data.session;
        if (mode === 'stop') {
          this.historyPage.set(1);
          this.loadSessionHistory();
          this.notification.show(
            `Work session stopped (${completed.duration}) and added to history.`,
            'info'
          );
        } else {
          this.selectedLocation.set(completed.location);
          this.notification.show(
            `${completed.location} work session started.`,
            'success'
          );
        }
      },
      error: (err) => {
        this.otpBusy.set(false);
        this.otpError.set(
          err.message || 'Invalid verification code. Please check the OTP sent to your email.'
        );
      },
    });
  }

  private requestServerOtp(mode: 'start' | 'stop', openModal: boolean): void {
    this.otpBusy.set(true);
    this.sessionService.sendOtp(mode, this.selectedLocation()).subscribe({
      next: (res) => {
        this.otpBusy.set(false);
        this.otpCountdown.set(res.data.expires_in_seconds || 45);
        this.startOtpCountdown();
        if (openModal) {
          this.showOtpModal.set(true);
        }
        this.notification.show(
          `Verification OTP sent to ${res.data.sent_to}.`,
          'info'
        );
        setTimeout(() => this.focusOtpBox(0), 60);
      },
      error: (err) => {
        this.otpBusy.set(false);
        const msg = err.message || 'Could not send verification OTP to your email.';
        this.otpError.set(msg);
        this.notification.show(msg, 'error');
      },
    });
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
