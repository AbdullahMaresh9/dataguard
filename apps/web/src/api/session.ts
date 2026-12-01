import { create } from 'zustand';

/** Set when the backend answers 401: the page was opened without the one-time sign-in link. */
interface SessionState {
  unauthorized: boolean;
  markUnauthorized: () => void;
}

export const useSessionStore = create<SessionState>((set) => ({
  unauthorized: false,
  markUnauthorized: () => {
    set({ unauthorized: true });
  },
}));

export const CSRF_COOKIE = 'dg_csrf';
export const CSRF_HEADER = 'X-DataGuard-CSRF';

/** The CSRF token is issued by /auth/bootstrap in a same-origin, SameSite=Strict readable cookie. */
export function readCsrfToken(cookie: string = document.cookie): string | null {
  for (const part of cookie.split(';')) {
    const [name, ...rest] = part.trim().split('=');
    if (name === CSRF_COOKIE) return decodeURIComponent(rest.join('='));
  }
  return null;
}
