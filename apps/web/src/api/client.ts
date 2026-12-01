import { client } from './generated/client.gen';
import { CSRF_HEADER, readCsrfToken, useSessionStore } from './session';

// Same-origin only: the backend (or the Vite dev proxy) serves /api on the page's own origin, so no
// host is hard-coded in the bundle (ADR-017). The origin is passed explicitly because `new Request()`
// rejects relative URLs outside a browser document (e.g. test runners).
client.setConfig({ baseUrl: window.location.origin, credentials: 'same-origin' });

const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS']);

// Session cookie (HttpOnly) is sent by the browser; the CSRF token is echoed in a header on every
// state-changing request (ADR-017 §4).
client.interceptors.request.use((request) => {
  if (!SAFE_METHODS.has(request.method.toUpperCase())) {
    const token = readCsrfToken();
    if (token) request.headers.set(CSRF_HEADER, token);
  }
  return request;
});

client.interceptors.response.use((response) => {
  if (response.status === 401) useSessionStore.getState().markUnauthorized();
  return response;
});

export * from './generated';
export { isProblem, type Problem } from './problem';
