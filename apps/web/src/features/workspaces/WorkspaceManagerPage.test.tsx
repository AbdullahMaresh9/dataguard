import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import '@/api/client';
import i18n from '@/i18n';
import { renderWithQuery } from '@/test/render';

import { WorkspaceManagerPage } from './WorkspaceManagerPage';

const ws = {
  id: '01WS',
  name: 'مساحة الطلاب',
  status: 'active',
  revision: null,
  schemaRevision: 'w0001',
  createdAt: '2026-12-01T10:00:00Z',
  lastOpenedAt: null,
};

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': status >= 400 ? 'application/problem+json' : 'application/json' },
  });

type Handler = (req: Request) => Response | Promise<Response>;

function server(handler: Handler) {
  const calls: Request[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (req: Request) => {
      calls.push(req.clone());
      return handler(req);
    }),
  );
  return calls;
}

const path = (req: Request) => new URL(req.url).pathname;

describe('WorkspaceManagerPage', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('ar');
  });

  it('lists workspaces returned by the backend', async () => {
    server(() => json({ items: [ws], nextCursor: null }));
    renderWithQuery(<WorkspaceManagerPage />);
    expect(await screen.findByText('مساحة الطلاب')).toBeInTheDocument();
    expect(screen.getByText('نشطة')).toBeInTheDocument();
    expect(screen.getByText('عدد المساحات المعروضة: 1')).toBeInTheDocument();
  });

  it('creates a workspace and shows the server-side name conflict', async () => {
    const calls = server(async (req) => {
      if (req.method === 'POST') {
        const body = (await req.json()) as { name: string };
        return body.name === 'مكرر'
          ? json({ status: 409, code: 'WORKSPACE_NAME_TAKEN', messageKey: 'errors.workspace.nameTaken' }, 409)
          : json({ ...ws, id: '02', name: body.name, revision: 0 }, 201);
      }
      return json({ items: [], nextCursor: null });
    });
    const user = userEvent.setup();
    renderWithQuery(<WorkspaceManagerPage />);
    await screen.findByText('لا توجد مساحات عمل بعد. أنشئ أول مساحة.');
    await user.type(screen.getByLabelText('اسم مساحة العمل الجديدة'), 'مكرر');
    await user.click(screen.getByRole('button', { name: 'إنشاء' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('يوجد مساحة عمل نشطة بنفس الاسم.');
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1);
  });

  it('renames with If-Match taken from the current revision', async () => {
    const calls = server((req) => {
      if (req.method === 'GET' && path(req) === '/api/v1/workspaces/01WS')
        return json({ ...ws, revision: 3 });
      if (req.method === 'PATCH') return json({ ...ws, name: 'جديد', revision: 4 });
      return json({ items: [ws], nextCursor: null });
    });
    const user = userEvent.setup();
    renderWithQuery(<WorkspaceManagerPage />);
    await user.click(await screen.findByRole('button', { name: 'إعادة تسمية' }));
    const input = screen.getByLabelText('الاسم الجديد');
    await user.clear(input);
    await user.type(input, 'جديد');
    await user.click(screen.getByRole('button', { name: 'حفظ' }));
    await waitFor(() => {
      expect(calls.some((c) => c.method === 'PATCH')).toBe(true);
    });
    const patch = calls.find((c) => c.method === 'PATCH');
    expect(patch?.headers.get('if-match')).toBe('"3"');
    expect(await patch?.json()).toEqual({ name: 'جديد' });
  });

  it('runs the integrity check job and shows the real result', async () => {
    let polls = 0;
    server((req) => {
      if (path(req).endsWith('/integrity-check')) return json({ jobId: 'J1' }, 202);
      if (path(req) === '/api/v1/jobs/J1') {
        polls += 1;
        return json({
          id: 'J1',
          workspaceId: '01WS',
          kind: 'workspace.integrity_check',
          status: polls > 1 ? 'succeeded' : 'running',
          progress: polls > 1 ? 1 : 0.5,
          stageKey: null,
          cancellable: true,
          result:
            polls > 1
              ? {
                  ok: false,
                  sqliteIntegrityOk: true,
                  foreignKeyViolations: 0,
                  auditChain: { valid: false, checked: 4, firstBrokenSeq: 3 },
                }
              : null,
          error: null,
          createdAt: 't',
          startedAt: 't',
          finishedAt: null,
        });
      }
      return json({ items: [ws], nextCursor: null });
    });
    const user = userEvent.setup();
    renderWithQuery(<WorkspaceManagerPage />);
    await user.click(await screen.findByRole('button', { name: 'فحص السلامة' }));
    expect(await screen.findByText('وُجدت مشكلات في السلامة', {}, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.getByText('سلسلة سجل التدقيق مكسورة عند القيد رقم 3')).toBeInTheDocument();
  });

  it('shows missing workspaces without actions', async () => {
    server(() => json({ items: [{ ...ws, status: 'missing' }], nextCursor: null }));
    renderWithQuery(<WorkspaceManagerPage />);
    const item = (await screen.findByText('مساحة الطلاب')).closest('li');
    expect(item).not.toBeNull();
    expect(within(item as HTMLElement).queryByRole('button', { name: 'فتح' })).toBeNull();
    expect(within(item as HTMLElement).getByText(/لم يُحذف أي شيء تلقائياً/)).toBeInTheDocument();
  });
});
