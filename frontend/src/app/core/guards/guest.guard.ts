import { inject } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';

import { AuthService } from '../services/auth.service';

export const guestGuard: CanActivateFn = () => {
  const auth = inject(AuthService);
  const router = inject(Router);

  if (!auth.isAuthenticated()) {
    return true;
  }

  if (auth.isTemporaryPasswordChangeRequired()) {
    if (auth.isTokenExpired()) {
      auth.logout(false);
      return true;
    }
    return router.createUrlTree(['/auth/change-temporary-password']);
  }

  if (!auth.isMockSession() && auth.isTokenExpired() && !auth.getRefreshToken()) {
    auth.logout(false);
    return true;
  }

  const defaultRoute = auth.getDefaultRoute();
  if (defaultRoute && defaultRoute !== '/auth/login') {
    return router.createUrlTree([defaultRoute]);
  }

  return true;
};
