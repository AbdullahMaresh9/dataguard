import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import '@/api/client';
import i18n from '@/i18n';
import { renderWithQuery } from '@/test/render';

import { useActiveWorkspace } from './activeWorkspace';
import { FilesPage } from './FilesPage';

const file = {
  id: '01F',
  displayName: 'الطلاب.xlsx',
  originalFilename: 'الطلاب.xlsx',
  format: 'xlsx',
  sizeBytes: 2048,
  sha256: 'a'.repeat(64),
  status: 'analyzed',
  createdAt: '2026-12-01T10:00:00Z',
  pendingChanges: 0,
  sheetCount: 2,
  recordCount: 12,
  currentVersion: { id: '01V', versionNo: 1, sha256: 'a'.repeat(64) },
  warnings: [],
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

describe('FilesPage', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('ar');
    useActiveWorkspace.getState().setWorkspace({ id: '01WS', name: 'مساحة الطلاب' });
  });
  afterEach(() => {
    useActiveWorkspace.getState().setWorkspace(null);
    vi.unstubAllGlobals();
  });

  it('asks to open a workspace first', () => {
    useActiveWorkspace.getState().setWorkspace(null);
    server(() => json({ items: [] }));
    renderWithQuery(<FilesPage />);
    expect(screen.getByText('افتح مساحة عمل أولاً من صفحة «مساحات العمل».')).toBeInTheDocument();
  });

  it('lists files with status, format and counts', async () => {
    server(() => json({ items: [file, { ...file, id: '02F', displayName: 'old.csv', status: 'removed' }] }));
    renderWithQuery(<FilesPage />);
    expect(await screen.findByText('الطلاب.xlsx')).toBeInTheDocument();
    expect(screen.getByText('تم التحليل')).toBeInTheDocument();
    expect(screen.getByText('الأوراق: 2')).toBeInTheDocument();
    expect(screen.getByText('الإصدار 1')).toBeInTheDocument();
    expect(screen.queryByText('old.csv')).not.toBeInTheDocument();
  });

  it('opens the editor for ready files; XLS opens read-only; analysing files cannot be opened', async () => {
    server(() =>
      json({
        items: [
          file,
          { ...file, id: '02F', displayName: 'قديم.xls', format: 'xls' },
          { ...file, id: '03F', displayName: 'جديد.xlsx', status: 'analyzing' },
        ],
      }),
    );
    const onOpenEditor = vi.fn();
    renderWithQuery(<FilesPage onOpenEditor={onOpenEditor} />);
    const list = await screen.findByRole('list', { name: 'قائمة الملفات' });
    const rowOf = (name: string) => within(list).getByText(name).closest('li') as HTMLElement;
    await userEvent.click(within(rowOf('الطلاب.xlsx')).getByRole('button', { name: 'فتح المحرر' }));
    expect(onOpenEditor).toHaveBeenCalledWith('01F');
    await userEvent.click(within(rowOf('قديم.xls')).getByRole('button', { name: 'عرض' }));
    expect(onOpenEditor).toHaveBeenLastCalledWith('02F');
    expect(within(rowOf('جديد.xlsx')).getByRole('button', { name: 'فتح المحرر' })).toBeDisabled();
  });

  it('uploads as multipart "files" and reports duplicates and rejections with the reason', async () => {
    const calls = server((req) => {
      if (req.method === 'POST' && path(req) === '/api/v1/workspaces/01WS/files')
        return json(
          {
            files: [{ ...file, id: '01F', duplicateOf: '01F' }],
            rejected: [
              {
                filename: 'bomb.xlsx',
                code: 'UNSAFE_ARCHIVE',
                messageKey: 'errors.file.unsafeArchive',
                params: { reason: 'ratio' },
              },
            ],
            jobId: null,
          },
          202,
        );
      return json({ items: [] });
    });
    const user = userEvent.setup();
    renderWithQuery(<FilesPage />);
    const input = screen.getByLabelText('اختيار ملفات');
    // Record the multipart body: jsdom's File cannot be serialised by Node's fetch implementation.
    const appended: [string, unknown][] = [];
    vi.stubGlobal(
      'FormData',
      class {
        append(key: string, value: unknown) {
          appended.push([key, value]);
        }
      },
    );
    await user.upload(input, [new File(['x'], 'الطلاب.xlsx'), new File(['y'], 'bomb.xlsx')]);
    expect(screen.getByText('ملفات مختارة: 2')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'استيراد' }));
    expect(await screen.findByText('«الطلاب.xlsx» مستورد مسبقاً بالمحتوى نفسه')).toBeInTheDocument();
    expect(screen.getByText(/رُفض «bomb.xlsx»: رُفض الملف لأسباب أمان./)).toBeInTheDocument();
    expect(screen.getByText(/نسبة ضغط غير طبيعية/)).toBeInTheDocument();
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1);
    expect(appended.map(([k, v]) => [k, (v as File).name])).toEqual([
      ['files', 'الطلاب.xlsx'],
      ['files', 'bomb.xlsx'],
    ]);
  });

  it('shows why an analysis failed', async () => {
    server(() =>
      json({
        items: [
          {
            ...file,
            status: 'failed',
            currentVersion: null,
            error: {
              code: 'CORRUPT_FILE',
              messageKey: 'errors.file.corrupt',
              params: { reason: 'xls_read' },
            },
          },
        ],
      }),
    );
    renderWithQuery(<FilesPage />);
    expect(await screen.findByText(/الملف تالف ولا يمكن قراءته./)).toBeInTheDocument();
    expect(screen.getByText(/تعذرت قراءة مصنف XLS/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'فحص' })).toBeDisabled();
  });

  it('removes only after confirmation, sending confirm=true and If-Match', async () => {
    const calls = server((req) => {
      if (req.method === 'GET' && path(req) === '/api/v1/workspaces/01WS')
        return json({
          id: '01WS',
          name: 'x',
          status: 'active',
          revision: 7,
          schemaRevision: 'w0002',
          createdAt: '',
          lastOpenedAt: null,
        });
      if (req.method === 'DELETE') return json({ ...file, status: 'removed' });
      return json({ items: [file] });
    });
    const user = userEvent.setup();
    renderWithQuery(<FilesPage />);
    const list = await screen.findByRole('list', { name: 'قائمة الملفات' });
    await user.click(within(list).getByRole('button', { name: 'إزالة' }));
    expect(calls.filter((c) => c.method === 'DELETE')).toHaveLength(0);
    expect(screen.getByText('يُزال الملف من المساحة فقط؛ لا يُحذف أي ملف من جهازك.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'تأكيد الإزالة' }));
    await waitFor(() => {
      expect(calls.filter((c) => c.method === 'DELETE')).toHaveLength(1);
    });
    const del = calls.find((c) => c.method === 'DELETE');
    expect(del?.headers.get('if-match')).toBe('"7"');
    expect(await del?.json()).toEqual({ confirm: true });
    expect(path(del as Request)).toBe('/api/v1/files/01F');
  });
});
