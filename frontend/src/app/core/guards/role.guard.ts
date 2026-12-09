import { inject } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';
import { AuthService } from '../services/auth.service';

export const roleGuard: CanActivateFn = (route, state) => {
  const auth = inject(AuthService);
  const router = inject(Router);
  if (!auth.isAuthenticated()) {
    return router.createUrlTree(['/auth/login']);
  }

  const permissions = route.data?.['permissions'] as string[] | undefined;
  const allowAssignedMenu = Boolean(route.data?.['allowAssignedMenu']);
  const menuName = route.data?.['menu'] as string | undefined;
  const cleanUrl = (state?.url || '').split('?')[0].split('#')[0];

  const hasPerm = !permissions?.length || auth.hasAnyPermission(permissions);
  const hasMenuFallback = allowAssignedMenu && menuName ? auth.hasMenu(menuName) : false;
  const isPermDenied = !hasPerm && !hasMenuFallback;

  if (isPermDenied) {
    // When default landing hits /dashboard for a user without Dashboard permission,
    // send them to their first permitted module instead of an Access Denied dead end.
    if (cleanUrl === '/dashboard' || cleanUrl === '/' || cleanUrl === '') {
      const fallback = auth.getDefaultRoute();
      if (fallback && fallback !== '/dashboard' && fallback !== '/access-denied') {
        return router.createUrlTree([fallback]);
      }
    }
    return router.createUrlTree(['/access-denied']);
  }

  return true;
};
