import {
  AfterViewInit,
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  effect,
  input,
  output,
  signal,
  viewChild,
} from '@angular/core';
import { FormsModule } from '@angular/forms';

@Component({
  selector: 'app-rich-text-editor',
  standalone: true,
  imports: [FormsModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: [
    `
      :host {
        display: block;
        font-family: var(--font-family-sans);
      }

      :host button,
      :host input {
        font-family: inherit;
      }

      .rte-wrapper {
        border: 1px solid var(--border);
        border-radius: 10px;
        background: var(--surface);
        overflow: hidden;
        transition: border-color 0.15s ease, box-shadow 0.15s ease;
      }

      .rte-wrapper:focus-within {
        border-color: var(--primary);
        box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.12);
      }

      .rte-wrapper.is-invalid {
        border-color: var(--danger);
      }

      .rte-toolbar {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 4px;
        padding: 8px 10px;
        background: var(--surface-2);
        border-bottom: 1px solid var(--border);
      }

      .rte-btn {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        min-width: 30px;
        height: 30px;
        padding: 0 8px;
        border: 1px solid transparent;
        border-radius: 6px;
        background: transparent;
        color: var(--text);
        font-size: 0.8125rem;
        font-weight: 500;
        cursor: pointer;
        transition: background 0.15s ease, border-color 0.15s ease;
      }

      .rte-btn:hover:not(:disabled) {
        background: var(--primary-soft);
        color: var(--primary);
        border-color: rgba(37, 99, 235, 0.2);
      }

      .rte-btn:disabled {
        opacity: 0.45;
        cursor: not-allowed;
      }

      .rte-divider {
        width: 1px;
        height: 18px;
        background: var(--border);
        margin: 0 4px;
      }

      .rte-link-bar {
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 8px 12px;
        background: var(--primary-soft);
        border-bottom: 1px solid var(--border);
        flex-wrap: wrap;
      }

      .rte-link-input {
        flex: 1;
        min-width: 220px;
        height: 32px;
        padding: 0 10px;
        border: 1px solid var(--border);
        border-radius: 6px;
        background: var(--surface);
        color: var(--text);
        font-size: 0.8125rem;
      }

      .rte-surface {
        min-height: 210px;
        max-height: 420px;
        overflow-y: auto;
        padding: 14px 16px;
        outline: none;
        font-size: 0.925rem;
        line-height: 1.65;
        color: var(--text);
      }

      .rte-surface:empty::before {
        content: attr(data-placeholder);
        color: var(--muted);
        pointer-events: none;
      }

      .rte-surface :is(p, ul, ol) {
        margin: 0 0 10px;
      }

      .rte-surface :is(ul, ol) {
        padding-left: 22px;
      }

      .rte-surface a {
        color: var(--primary);
        text-decoration: underline;
      }
    `,
  ],
  template: `
    <div class="rte-wrapper" [class.is-invalid]="invalid()">
      <div class="rte-toolbar" role="toolbar" aria-label="Notice formatting controls">
        <button
          type="button"
          class="rte-btn"
          title="Bold"
          [disabled]="disabled()"
          (mousedown)="$event.preventDefault()"
          (click)="applyCommand('bold')"
        >
          <i class="fa-solid fa-bold"></i>
        </button>
        <button
          type="button"
          class="rte-btn"
          title="Italic"
          [disabled]="disabled()"
          (mousedown)="$event.preventDefault()"
          (click)="applyCommand('italic')"
        >
          <i class="fa-solid fa-italic"></i>
        </button>
        <button
          type="button"
          class="rte-btn"
          title="Underline"
          [disabled]="disabled()"
          (mousedown)="$event.preventDefault()"
          (click)="applyCommand('underline')"
        >
          <i class="fa-solid fa-underline"></i>
        </button>

        <span class="rte-divider"></span>

        <button
          type="button"
          class="rte-btn"
          title="Paragraph"
          [disabled]="disabled()"
          (mousedown)="$event.preventDefault()"
          (click)="applyBlock('p')"
        >
          P
        </button>
        <button
          type="button"
          class="rte-btn"
          title="Subheading"
          [disabled]="disabled()"
          (mousedown)="$event.preventDefault()"
          (click)="applyBlock('h3')"
        >
          H3
        </button>

        <span class="rte-divider"></span>

        <button
          type="button"
          class="rte-btn"
          title="Bullet list"
          [disabled]="disabled()"
          (mousedown)="$event.preventDefault()"
          (click)="applyCommand('insertUnorderedList')"
        >
          <i class="fa-solid fa-list-ul"></i>
        </button>
        <button
          type="button"
          class="rte-btn"
          title="Numbered list"
          [disabled]="disabled()"
          (mousedown)="$event.preventDefault()"
          (click)="applyCommand('insertOrderedList')"
        >
          <i class="fa-solid fa-list-ol"></i>
        </button>

        <span class="rte-divider"></span>

        <button
          type="button"
          class="rte-btn"
          title="Insert link"
          [disabled]="disabled()"
          (mousedown)="$event.preventDefault(); toggleLinkBar()"
        >
          <i class="fa-solid fa-link"></i>
        </button>
        <button
          type="button"
          class="rte-btn"
          title="Clear formatting"
          [disabled]="disabled()"
          (mousedown)="$event.preventDefault()"
          (click)="applyCommand('removeFormat')"
        >
          <i class="fa-solid fa-eraser"></i>
        </button>
      </div>

      @if (showLinkBar()) {
        <div class="rte-link-bar">
          <input
            type="url"
            class="rte-link-input"
            placeholder="https://example.com"
            [(ngModel)]="linkUrl"
            (keydown.enter)="$event.preventDefault(); insertLink()"
          />
          <button type="button" class="btn btn-sm btn-primary" (click)="insertLink()">
            Apply Link
          </button>
          <button type="button" class="btn btn-sm btn-light" (click)="cancelLink()">
            Cancel
          </button>
        </div>
      }

      <div
        #editorEl
        class="rte-surface"
        [attr.contenteditable]="!disabled()"
        [attr.data-placeholder]="placeholder()"
        role="textbox"
        aria-multiline="true"
        (input)="emitContent()"
        (blur)="emitContent(); blurred.emit()"
      ></div>
    </div>
  `,
})
export class RichTextEditorComponent implements AfterViewInit {
  readonly value = input<string>('');
  readonly placeholder = input<string>('Write the notice message here...');
  readonly disabled = input<boolean>(false);
  readonly invalid = input<boolean>(false);

  readonly valueChange = output<string>();
  readonly blurred = output<void>();

  readonly editorEl = viewChild<ElementRef<HTMLDivElement>>('editorEl');
  readonly showLinkBar = signal<boolean>(false);
  linkUrl = '';
  private savedRange: Range | null = null;
  private lastEmittedHtml = '';

  constructor() {
    effect(() => {
      const incoming = this.value() || '';
      const host = this.editorEl()?.nativeElement;
      if (!host) return;
      if (incoming !== this.lastEmittedHtml && host.innerHTML !== incoming) {
        host.innerHTML = incoming;
        this.lastEmittedHtml = incoming;
      }
    });
  }

  ngAfterViewInit(): void {
    const host = this.editorEl()?.nativeElement;
    if (host) {
      const initial = this.value() || '';
      host.innerHTML = initial;
      this.lastEmittedHtml = initial;
    }
  }

  applyCommand(command: string): void {
    const host = this.editorEl()?.nativeElement;
    if (!host || this.disabled()) return;
    host.focus();
    document.execCommand(command, false);
    this.emitContent();
  }

  applyBlock(tag: 'p' | 'h3'): void {
    const host = this.editorEl()?.nativeElement;
    if (!host || this.disabled()) return;
    host.focus();
    document.execCommand('formatBlock', false, `<${tag}>`);
    this.emitContent();
  }

  toggleLinkBar(): void {
    if (this.disabled()) return;
    const selection = window.getSelection();
    if (selection && selection.rangeCount > 0) {
      this.savedRange = selection.getRangeAt(0).cloneRange();
    }
    this.linkUrl = 'https://';
    this.showLinkBar.set(true);
  }

  insertLink(): void {
    const raw = this.linkUrl.trim();
    if (!raw || !/^https?:\/\//i.test(raw)) {
      this.cancelLink();
      return;
    }
    const host = this.editorEl()?.nativeElement;
    if (!host) return;
    host.focus();
    if (this.savedRange) {
      const selection = window.getSelection();
      selection?.removeAllRanges();
      selection?.addRange(this.savedRange);
    }
    const selection = window.getSelection();
    if (selection && selection.isCollapsed) {
      document.execCommand(
        'insertHTML',
        false,
        `<a href="${this.escapeAttr(raw)}" target="_blank" rel="noopener noreferrer">${this.escapeHtml(raw)}</a>`
      );
    } else {
      document.execCommand('createLink', false, raw);
      host.querySelectorAll('a').forEach((anchor) => {
        anchor.setAttribute('target', '_blank');
        anchor.setAttribute('rel', 'noopener noreferrer');
      });
    }
    this.cancelLink();
    this.emitContent();
  }

  cancelLink(): void {
    this.showLinkBar.set(false);
    this.savedRange = null;
    this.linkUrl = '';
  }

  emitContent(): void {
    const host = this.editorEl()?.nativeElement;
    if (!host) return;
    const textOnly = (host.textContent || '').replace(/\u00a0/g, ' ').trim();
    const cleaned = textOnly.length === 0 ? '' : host.innerHTML;
    this.lastEmittedHtml = cleaned;
    this.valueChange.emit(cleaned);
  }

  private escapeAttr(value: string): string {
    return value.replace(/["'<>]/g, '');
  }

  private escapeHtml(value: string): string {
    return value
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');
  }
}
