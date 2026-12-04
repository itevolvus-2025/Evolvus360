import { DestroyRef, inject } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { Subject, debounceTime, distinctUntilChanged } from 'rxjs';

export function debouncedSearch(apply: (value: string) => void): (value: string) => void {
  const values = new Subject<string>();
  values.pipe(debounceTime(300), distinctUntilChanged(), takeUntilDestroyed(inject(DestroyRef))).subscribe(apply);
  return (value) => values.next(value);
}
