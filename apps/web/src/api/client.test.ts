import { beforeEach, describe, expect, it, vi } from 'vitest';

import { createWorkspace, listWorkspaces } from '@/api/client';

import { readCsrfToken, useSessionStore } from './session';

function captureFetch(status = 200, body: unknown = { items: [] }) {
  const requests: Request[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn((input: Request) => {
      requests.push(input);
      return Promise.resolve(
        new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }),
      );
    }),
  );
  return requests;
}

describe('API client security wiring', () => {
  beforeEach(() => {
    document.cookie = 'dg_csrf=tok%2Den; path=/';
    useSessionStore.setState({ unauthorized: false });
  });

  it('reads the CSRF cookie', () => {
    expect(readCsrfToken('a=1; dg_csrf=xyz; b=2')).toBe('xyz');
    expect(readCsrfToken('a=1')).toBeNull();
  });

  it('sends X-DataGuard-CSRF on state-changing requests only', async () => {
    const requests = captureFetch(201, { id: '1' });
    await createWorkspace({ body: { name: 'x' } });
    await listWorkspaces();
    expect(requests[0]?.headers.get('X-DataGuard-CSRF')).toBe('tok-en');
    expect(requests[1]?.headers.get('X-DataGuard-CSRF')).toBeNull();
    for (const r of requests) expect(new URL(r.url).origin).toBe(window.location.origin);
  });

  it('flags the session as unauthorized on 401', async () => {
    captureFetch(401, { code: 'UNAUTHORIZED', messageKey: 'errors.security.unauthorized', status: 401 });
    await listWorkspaces();
    expect(useSessionStore.getState().unauthorized).toBe(true);
  });
});
