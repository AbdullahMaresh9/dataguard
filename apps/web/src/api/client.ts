import { client } from './generated/client.gen';

// Same-origin only: the backend (or the Vite dev proxy) serves /api on the page's own origin, so no
// host is hard-coded in the bundle (ADR-018). The origin is passed explicitly because `new Request()`
// rejects relative URLs outside a browser document (e.g. test runners).
// Security headers (session token, CSRF) are added here in Phase 2.
client.setConfig({ baseUrl: window.location.origin });

export * from './generated';
