import { Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';
import { AuthService } from '../../../../core/services/auth.service';

@Component({
  selector: 'app-access-denied',
  standalone: true,
  imports: [RouterLink],
  template: `
    <main class="standalone-state">
      <div class="state-icon danger"><i class="fa-solid fa-shield-halved"></i></div>
      <h1>Access denied</h1>
      <p>Your current role does not have permission to open this area.</p>
      <div style="display: flex; gap: 10px; flex-wrap: wrap; justify-content: center;">
        <a class="btn btn-primary" [routerLink]="homeRoute()">Go to Home</a>
        <button type="button" class="btn btn-light" (click)="auth.logout()">Sign in again</button>
      </div>
    </main>
  `,
})
export class AccessDeniedComponent {
  readonly auth = inject(AuthService);

  readonly homeRoute = computed(() => {
    const fallback = this.auth.getDefaultRoute();
    return fallback === '/access-denied' ? '/auth/login' : fallback;
  });
}
