import { inject } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';

import { AuthService } from '../services/auth.service';

export const authGuard: CanActivateFn = () => {
  const auth = inject(AuthService);
  const router = inject(Router);

  if (!auth.isAuthenticated()) {
    return router.createUrlTree(['/auth/login']);
  }

  if (auth.isTemporaryPasswordChangeRequired()) {
    if (auth.isTokenExpired()) {
      auth.logout();
      return router.createUrlTree(['/auth/login']);
    }
    return router.createUrlTree(['/auth/change-temporary-password']);
  }

  if (!auth.isMockSession() && auth.isTokenExpired() && !auth.getRefreshToken()) {
    auth.logout();
    return router.createUrlTree(['/auth/login']);
  }

  return true;
};
