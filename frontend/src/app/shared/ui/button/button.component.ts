import { ChangeDetectionStrategy, Component, input } from '@angular/core';

@Component({
  selector: 'app-button',
  standalone: true,
  host: {
    '[class.is-disabled]': 'disabled()',
  },
  template: `
    <button
      [type]="type()"
      class="common-btn"
      [class.btn-variant-primary]="variant() === 'primary'"
      [class.btn-variant-secondary]="variant() === 'secondary'"
      [class.btn-variant-outline]="variant() === 'outline'"
      [class.btn-variant-danger]="variant() === 'danger'"
      [class.btn-variant-danger-outline]="variant() === 'danger-outline'"
      [class.btn-size-sm]="size() === 'sm'"
      [class.btn-size-lg]="size() === 'lg'"
      [disabled]="disabled()"
    >
      <ng-content />
    </button>
  `,
  styles: [`
    :host {
      display: inline-flex;
      align-items: center;

      &.is-disabled {
        pointer-events: none;
      }
    }

    .common-btn {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 8px;
      height: 38px;
      padding: 0 18px;
      border-radius: 9px;
      font-family: 'Poppins', sans-serif;
      font-size: 13.5px;
      font-weight: 600;
      line-height: 1;
      cursor: pointer;
      white-space: nowrap;
      border: 1.5px solid transparent;
      transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease,
        box-shadow 0.15s ease, transform 0.15s ease;

      &:disabled {
        opacity: 0.55;
        cursor: not-allowed;
        transform: none;
        box-shadow: none;
      }
    }

    .btn-size-sm {
      height: 34px;
      padding: 0 14px;
      font-size: 12.5px;
      border-radius: 8px;
    }

    .btn-size-lg {
      height: 44px;
      padding: 0 22px;
      font-size: 14px;
    }

    .btn-variant-primary {
      background-color: #2563eb;
      border-color: #2563eb;
      color: #ffffff;
      box-shadow: 0 2px 6px rgba(37, 99, 235, 0.25);

      &:hover:not(:disabled) {
        background-color: #1d4ed8;
        border-color: #1d4ed8;
        transform: translateY(-1px);
      }
    }

    .btn-variant-secondary {
      background-color: #ffffff;
      border-color: #e2e8f0;
      color: #334155;

      &:hover:not(:disabled) {
        background-color: #f8fafc;
        border-color: #cbd5e1;
      }
    }

    .btn-variant-outline {
      background-color: #ffffff;
      border-color: #2563eb;
      color: #2563eb;

      &:hover:not(:disabled) {
        background-color: #eff6ff;
      }
    }

    .btn-variant-danger {
      background-color: #dc2626;
      border-color: #dc2626;
      color: #ffffff;

      &:hover:not(:disabled) {
        background-color: #b91c1c;
        border-color: #b91c1c;
      }
    }

    .btn-variant-danger-outline {
      background-color: #ffffff;
      border-color: #fecaca;
      color: #dc2626;

      &:hover:not(:disabled) {
        background-color: #fef2f2;
        border-color: #fca5a5;
      }
    }
  `],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ButtonComponent {
  readonly variant = input<'primary' | 'secondary' | 'outline' | 'danger' | 'danger-outline'>('primary');
  readonly size = input<'sm' | 'md' | 'lg'>('md');
  readonly type = input<'button' | 'submit' | 'reset'>('button');
  readonly disabled = input(false);
}
