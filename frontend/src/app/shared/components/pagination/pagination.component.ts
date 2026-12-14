import { ChangeDetectionStrategy, Component, computed, input, output } from '@angular/core';

@Component({
  selector: 'app-pagination',
  standalone: true,
  template: `
    <div class="pagination-bar" role="navigation" aria-label="Table pagination">
      <div class="pagination-summary">Showing <strong>{{ startItem() }}–{{ endItem() }}</strong> of <strong>{{ total() }}</strong></div>
      <label class="pagination-size"><span>Rows per page</span>
        <select [value]="pageSize()" (change)="changeSize($event)" aria-label="Rows per page">
          @for (size of pageSizeOptions(); track size) { <option [value]="size">{{ size }}</option> }
        </select>
      </label>
      <div class="pagination-navigation">
        <button type="button" (click)="go(1)" [disabled]="page() <= 1" aria-label="First page">«</button>
        <label class="pagination-jump"><span>Page</span>
          <input #pageInput type="number" min="1" [max]="totalPages()" [value]="page()"
            (change)="jump(pageInput.value)" aria-label="Go to page" />
          <span>of {{ totalPages() }}</span>
        </label>
        <button type="button" (click)="go(page() - 1)" [disabled]="page() <= 1" aria-label="Previous page">‹</button>
        @for (pageNumber of visiblePages(); track pageNumber) {
          <button type="button" class="page-number" [class.active]="pageNumber === page()" [attr.aria-current]="pageNumber === page() ? 'page' : null" (click)="go(pageNumber)" [attr.aria-label]="'Page ' + pageNumber">{{ pageNumber }}</button>
        }
        <button type="button" (click)="go(page() + 1)" [disabled]="page() >= totalPages()" aria-label="Next page">›</button>
        <button type="button" (click)="go(totalPages())" [disabled]="page() >= totalPages()" aria-label="Last page">»</button>
      </div>
    </div>
  `,
  styles: [`
    :host { display:block; }
    .pagination-bar { display:flex; align-items:center; gap:22px; min-height:58px; padding:10px 20px; border-top:1px solid #edf0f4; color:#667085; font:12px 'Poppins',sans-serif; }
    .pagination-summary { margin-right:auto; white-space:nowrap; }
    .pagination-summary strong { color:#344054; font-weight:600; }
    .pagination-size, .pagination-jump { display:inline-flex; align-items:center; gap:8px; white-space:nowrap; }
    select, input { height:32px; border:1px solid #d0d5dd; border-radius:4px; background:#fff; color:#344054; font:inherit; outline:none; }
    select { min-width:70px; padding:0 9px; }
    input { width:48px; padding:0 6px; text-align:center; appearance:textfield; }
    input::-webkit-inner-spin-button, input::-webkit-outer-spin-button { appearance:none; margin:0; }
    select:focus, input:focus { border-color:#98a2b3; box-shadow:0 0 0 2px rgba(16,24,40,.06); }
    .pagination-navigation { display:flex; align-items:center; gap:4px; }
    .pagination-navigation button { width:30px; height:30px; padding:0; border:1px solid transparent; border-radius:4px; background:#fff; color:#475467; font:18px/1 'Poppins',sans-serif; cursor:pointer; }
    .pagination-navigation button:hover:not(:disabled) { background:#f2f4f7; }
    .pagination-navigation button:disabled { color:#c0c5ce; cursor:not-allowed; }
    .pagination-navigation .page-number { font:600 12px 'Poppins',sans-serif; }
    .pagination-navigation .page-number.active { border-color:#d0d5dd; background:#f8fafc; color:#1d4ed8; }
    @media(max-width:700px) { .pagination-bar { justify-content:flex-start; flex-wrap:wrap; gap:10px 16px; padding:12px 16px; } .pagination-summary { width:100%; } .pagination-navigation { margin-left:auto; } }
  `],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class PaginationComponent {
  readonly page = input(1);
  readonly pageSize = input(25);
  readonly total = input(0);
  readonly totalPagesOverride = input<number | null>(null);
  readonly pageSizeOptions = input<number[]>([25, 50, 75, 100]);
  readonly pageChange = output<number>();
  readonly pageSizeChange = output<number>();
  readonly totalPages = computed(() => this.totalPagesOverride() ?? Math.max(1, Math.ceil(this.total() / this.pageSize())));
  readonly visiblePages = computed(() => {
    const count = this.totalPages();
    const current = Math.max(1, Math.min(this.page(), count));
    const start = Math.max(1, Math.min(current - 2, count - 4));
    return Array.from({ length: Math.min(count, 5) }, (_, index) => start + index);
  });
  readonly startItem = computed(() => this.total() ? (this.page() - 1) * this.pageSize() + 1 : 0);
  readonly endItem = computed(() => Math.min(this.page() * this.pageSize(), this.total()));
  go(page: number): void { this.pageChange.emit(Math.max(1, Math.min(page, this.totalPages()))); }
  jump(raw: string): void { const n = Number(raw); if (Number.isInteger(n) && n >= 1) this.go(n); }
  changeSize(event: Event): void { const size = Number((event.target as HTMLSelectElement).value); if (this.pageSizeOptions().includes(size)) this.pageSizeChange.emit(size); }
}
