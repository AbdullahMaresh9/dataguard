import { screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import '@/api/client';
import i18n from '@/i18n';
import { renderWithQuery } from '@/test/render';

import { SystemStatusPage } from './SystemStatusPage';

const health = { status: 'ready', version: '0.1.0' };
const info = {
  appVersion: '0.1.0',
  apiVersion: 'v1',
  mode: 'test',
  bindHost: '127.0.0.1',
  pythonVersion: '3.13.18',
  platform: 'Linux',
  sqlite: { version: '3.46.1', fts5: true, jsonFunctions: true },
  dataDir: '/tmp/data',
};

function mockFetch(handler: (url: string) => Response) {
  const fn = vi.fn((input: RequestInfo | URL) => {
    const url = input instanceof Request ? input.url : String(input);
    return Promise.resolve(handler(url));
  });
  vi.stubGlobal('fetch', fn);
  return fn;
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

describe('SystemStatusPage', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('ar');
  });

  it('shows real health and info returned by the backend', async () => {
    const fetchMock = mockFetch((url) => (url.endsWith('/api/v1/system/health') ? json(health) : json(info)));
    renderWithQuery(<SystemStatusPage />);

    expect(await screen.findByText('الخادم المحلي متصل')).toBeInTheDocument();
    expect(screen.getByText('جاهز')).toBeInTheDocument();
    expect(await screen.findByText('127.0.0.1')).toBeInTheDocument();
    expect(screen.getByText('3.46.1')).toBeInTheDocument();

    const urls = fetchMock.mock.calls.map(([input]) =>
      input instanceof Request ? input.url : String(input),
    );
    expect(urls.some((u) => u.endsWith('/api/v1/system/health'))).toBe(true);
    // Relative same-origin calls only: no external host may appear in requests.
    for (const u of urls) expect(new URL(u, window.location.href).origin).toBe(window.location.origin);
  });

  it('shows an explicit error with retry when the server is unreachable', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => Promise.reject(new TypeError('Failed to fetch'))),
    );
    renderWithQuery(<SystemStatusPage />);

    expect(await screen.findByText('تعذّر الاتصال بالخادم المحلي')).toBeInTheDocument();
    expect(screen.getByText('Failed to fetch')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'إعادة المحاولة' })).toBeInTheDocument();
  });

  it('reports a missing SQLite capability instead of hiding it', async () => {
    mockFetch((url) =>
      url.endsWith('/health') ? json(health) : json({ ...info, sqlite: { ...info.sqlite, fts5: false } }),
    );
    renderWithQuery(<SystemStatusPage />);
    expect(await screen.findByText('غير متوفر')).toBeInTheDocument();
  });
});
