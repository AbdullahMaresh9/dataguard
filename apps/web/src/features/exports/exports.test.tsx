import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import '@/api/client';
import { AuditPage } from '@/features/audit/AuditPage';
import { auditQuery, EMPTY_FILTERS, eventTypeOptions } from '@/features/audit/useAudit';
import { useActiveWorkspace } from '@/features/files/activeWorkspace';
import i18n from '@/i18n';
import { renderWithQuery } from '@/test/render';

import { ExportPage } from './ExportPage';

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
  sheetCount: 1,
  recordCount: 12,
  currentVersion: { id: '01V', versionNo: 2, sha256: 'b'.repeat(64) },
  warnings: [],
};

const completed = {
  id: '01E',
  fileId: '01F',
  exportType: 'corrected_workbook',
  format: 'xlsx',
  target: 'download',
  fileName: 'الطلاب-corrected-v2.xlsx',
  targetPath: null,
  status: 'completed',
  sourceVersionNo: 2,
  sha256: 'b'.repeat(64),
  sizeBytes: 2048,
  overwritten: false,
  downloadable: true,
  verification: { passed: true, checks: ['sha256_matches_version', 'container_safe', 'manifest_equal'] },
  error: null,
  jobId: '01J',
  createdAt: '2026-12-01T10:00:00Z',
  finishedAt: '2026-12-01T10:00:01Z',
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

beforeEach(async () => {
  await i18n.changeLanguage('ar');
  useActiveWorkspace.getState().setWorkspace({ id: '01WS', name: 'مساحة' });
});
afterEach(() => {
  useActiveWorkspace.getState().setWorkspace(null);
  vi.unstubAllGlobals();
});

describe('ExportPage', () => {
  it('exports the saved version and offers the verified copy for download', async () => {
    const calls = server((req) => {
      const p = path(req);
      if (p.endsWith('/files')) return json({ items: [file] });
      if (p === '/api/v1/exports' && req.method === 'POST')
        return json({ exportId: '01E', jobId: '01J' }, 202);
      if (p === '/api/v1/exports') return json({ items: [] });
      if (p === '/api/v1/exports/01E') return json(completed);
      return json({}, 404);
    });
    renderWithQuery(<ExportPage />);
    expect(await screen.findByRole('heading', { name: 'التصدير' })).toBeInTheDocument();
    expect(await screen.findByText('الصيغة: XLSX (صيغة الملف نفسها)')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'تصدير' }));
    const link = await screen.findByRole('link', { name: 'تنزيل الملف' });
    expect(link).toHaveAttribute('href', '/api/v1/exports/01E/download');
    expect(screen.getByText('تم التصدير: الطلاب-corrected-v2.xlsx')).toBeInTheDocument();
    expect(screen.getByText('الملف مطابق بايتياً للإصدار المحفوظ (SHA-256)')).toBeInTheDocument();
    const post = calls.find((c) => c.method === 'POST');
    expect(await post?.json()).toEqual({
      fileId: '01F',
      format: 'xlsx',
      target: { mode: 'download' },
      fileName: null,
      overwrite: false,
    });
  });

  it('blocks the export while changes are unsaved, and explains XLS / XLSM', async () => {
    server((req) =>
      path(req).endsWith('/files')
        ? json({
            items: [
              { ...file, pendingChanges: 3 },
              { ...file, id: '02F', displayName: 'old.xls', format: 'xls' },
              { ...file, id: '03F', displayName: 'macro.xlsm', format: 'xlsm' },
            ],
          })
        : json({ items: [] }),
    );
    renderWithQuery(<ExportPage />);
    expect(await screen.findByText(/توجد 3 تعديلات غير محفوظة/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'تصدير' })).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText('الملف'), '02F');
    expect(screen.getByText(/تُصدَّر كملف XLSX جديد بالقيم فقط/)).toBeInTheDocument();
    expect(screen.getByText('الصيغة: XLSX (صيغة الملف نفسها)')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'تصدير' })).toBeEnabled();
    await userEvent.selectOptions(screen.getByLabelText('الملف'), '03F');
    expect(screen.getByText(/مع بقاء الماكرو مطابقاً بايتياً/)).toBeInTheDocument();
    expect(screen.getByText('الصيغة: XLSM (صيغة الملف نفسها)')).toBeInTheDocument();
  });

  it('asks before replacing an existing file in the export folder', async () => {
    const posts: unknown[] = [];
    server(async (req) => {
      const p = path(req);
      if (p.endsWith('/files')) return json({ items: [file] });
      if (p === '/api/v1/settings/export-folder') return json({ path: 'C:\\Exports', isDefault: true });
      if (p === '/api/v1/exports' && req.method === 'POST') {
        const body = (await req.json()) as { overwrite: boolean };
        posts.push(body);
        return body.overwrite
          ? json({ exportId: '01E', jobId: '01J' }, 202)
          : json(
              {
                status: 409,
                code: 'CONFIRMATION_REQUIRED',
                messageKey: 'errors.confirmationRequired',
                params: { reason: 'target_exists', fileName: 'out.xlsx' },
              },
              409,
            );
      }
      if (p === '/api/v1/exports') return json({ items: [] });
      if (p === '/api/v1/exports/01E')
        return json({
          ...completed,
          target: 'export_folder',
          targetPath: 'C:\\Exports\\out.xlsx',
          overwritten: true,
          downloadable: false,
        });
      return json({}, 404);
    });
    renderWithQuery(<ExportPage />);
    await userEvent.click(await screen.findByLabelText('حفظ في مجلد التصدير'));
    expect(await screen.findByTestId('export-folder-path')).toHaveTextContent('C:\\Exports');
    expect(screen.getByText('افتراضي')).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('اسم ملف الإخراج (اختياري)'), 'out');
    await userEvent.click(screen.getByRole('button', { name: 'تصدير' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/يوجد ملف باسم «out.xlsx»/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: 'استبدال' }));
    expect(await screen.findByText('C:\\Exports\\out.xlsx')).toBeInTheDocument();
    expect(screen.getByText(/استُبدل الملف الموجود/)).toBeInTheDocument();
    expect(posts).toEqual([
      expect.objectContaining({ overwrite: false, fileName: 'out', target: { mode: 'export_folder' } }),
      expect.objectContaining({ overwrite: true }),
    ]);
  });

  it('shows a failed export with its reason and that nothing was written', async () => {
    server((req) => {
      const p = path(req);
      if (p.endsWith('/files')) return json({ items: [file] });
      if (p === '/api/v1/exports' && req.method === 'POST')
        return json({ exportId: '01E', jobId: '01J' }, 202);
      if (p === '/api/v1/exports')
        return json({ items: [{ ...completed, status: 'failed', downloadable: false }] });
      return json({
        ...completed,
        status: 'failed',
        downloadable: false,
        verification: null,
        error: {
          code: 'EXPORT_VERIFICATION_FAILED',
          messageKey: 'errors.export.verificationFailed',
          params: { check: 'manifest_equal' },
        },
      });
    });
    renderWithQuery(<ExportPage />);
    await userEvent.click(await screen.findByRole('button', { name: 'تصدير' }));
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('فشل التحقق من الملف المصدَّر، ولم يُسلَّم شيء.');
    expect(alert).toHaveTextContent('لم يبق أي ملف جزئي في الوجهة');
    expect(screen.queryByRole('link', { name: 'تنزيل الملف' })).not.toBeInTheDocument();
    expect(await screen.findByText('فشل')).toBeInTheDocument(); // recent exports table
  });

  it('rejects an export folder inside the application data', async () => {
    server((req) => {
      const p = path(req);
      if (p.endsWith('/files')) return json({ items: [file] });
      if (p === '/api/v1/settings/export-folder' && req.method === 'PUT')
        return json(
          {
            status: 422,
            code: 'EXPORT_TARGET_INVALID',
            messageKey: 'errors.export.targetInvalid',
            params: { reason: 'inside_app_data' },
          },
          422,
        );
      if (p === '/api/v1/settings/export-folder') return json({ path: '/home/u/Exports', isDefault: true });
      return json({ items: [] });
    });
    renderWithQuery(<ExportPage />);
    await userEvent.click(await screen.findByLabelText('حفظ في مجلد التصدير'));
    await userEvent.click(await screen.findByRole('button', { name: 'تغيير' }));
    const input = screen.getByLabelText('مسار المجلد');
    await userEvent.clear(input);
    await userEvent.type(input, '/data');
    await userEvent.click(screen.getByRole('button', { name: 'حفظ المجلد' }));
    expect(await screen.findByText('لا يمكن استخدام مجلد التصدير.')).toBeInTheDocument();
  });
});

describe('AuditPage', () => {
  const entry = (seq: number, eventType: string, extra: Record<string, unknown> = {}) => ({
    id: `E${String(seq)}`,
    seq,
    at: '2026-12-01T10:00:00.000Z',
    eventType,
    actor: 'local_user',
    operationId: null,
    fileId: '01F',
    sheetName: null,
    location: null,
    oldValue: null,
    newValue: null,
    reason: null,
    approvalStatus: null,
    result: 'success',
    rollbackStatus: 'none',
    detail: null,
    ...extra,
  });

  it('lists events, filters by type and operation, pages and verifies the chain', async () => {
    const calls = server((req) => {
      const url = new URL(req.url);
      const p = url.pathname;
      if (p.endsWith('/files')) return json({ items: [file] });
      if (p === '/api/v1/audit/event-types') return json({ items: ['export.completed', 'file.imported'] });
      if (p === '/api/v1/audit/verify') return json({ valid: true, checked: 12, firstBrokenSeq: null });
      if (url.searchParams.get('cursor') === 'c2') return json({ items: [entry(1, 'workspace.created')] });
      if (url.searchParams.get('operationId') === '01OP')
        return json({ items: [entry(5, 'cell.set', { operationId: '01OP' })] });
      return json({
        items: [
          entry(9, 'export.completed'),
          entry(5, 'cell.set', {
            operationId: '01OP',
            sheetName: 'الطلاب',
            location: 'B2',
            oldValue: { t: 's', raw: 'احمد' },
            newValue: { t: 's', raw: 'أحمد' },
          }),
        ],
        nextCursor: 'c2',
      });
    });
    renderWithQuery(<AuditPage />);
    const table = await screen.findByRole('table');
    expect(within(table).getByText('export.completed')).toBeInTheDocument();
    expect(screen.getByText('احمد')).toBeInTheDocument();
    expect(screen.getByText('أحمد')).toBeInTheDocument();
    expect(screen.getByText('حدثان معروضان')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'عرض المزيد' }));
    expect(await within(table).findByText('workspace.created')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'التحقق من سلامة السجل' }));
    expect(await screen.findByText(/السجل سليم: تم التحقق من 12 حدثاً/)).toBeInTheDocument();

    const typeSelect = screen.getByLabelText('نوع الحدث');
    expect(within(typeSelect).getByRole('option', { name: 'export (الكل)' })).toHaveValue('export.*');
    await userEvent.selectOptions(typeSelect, 'export.*');
    await userEvent.click(screen.getByRole('button', { name: 'تطبيق' }));
    await waitFor(() => {
      expect(calls.some((c) => new URL(c.url).searchParams.get('eventType') === 'export.*')).toBe(true);
    });

    await userEvent.click(screen.getAllByRole('button', { name: 'عرض هذه العملية' })[0] as HTMLElement);
    await waitFor(() => {
      expect(within(screen.getByRole('table')).queryByText('export.completed')).not.toBeInTheDocument();
    });
    expect(screen.getByLabelText('معرّف العملية')).toHaveValue('01OP');
  });

  it('reports a broken chain and rejects an inverted date range', async () => {
    server((req) => {
      const p = path(req);
      if (p === '/api/v1/audit/verify') return json({ valid: false, checked: 7, firstBrokenSeq: 4 });
      return json({ items: [] });
    });
    renderWithQuery(<AuditPage />);
    expect(await screen.findByText('لا توجد أحداث تطابق عوامل التصفية.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'التحقق من سلامة السجل' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('تنقطع السلسلة عند الحدث رقم 4');
    await userEvent.type(screen.getByLabelText('من'), '2026-12-05');
    await userEvent.type(screen.getByLabelText('إلى'), '2026-12-01');
    expect(screen.getByText('تاريخ البداية يجب ألا يكون بعد تاريخ النهاية.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'تطبيق' })).toBeDisabled();
  });

  it('turns local days into UTC instants and groups event types', () => {
    const q = auditQuery({
      ...EMPTY_FILTERS,
      fromDay: '2026-12-01',
      toDay: '2026-12-01',
      operationId: ' x ',
    });
    expect(new Date(q.from ?? '').getTime()).toBe(new Date(2026, 11, 1).getTime());
    expect(new Date(q.to ?? '').getTime()).toBe(new Date(2026, 11, 2).getTime() - 1);
    expect(q.operationId).toBe('x');
    expect(auditQuery(EMPTY_FILTERS)).toEqual({});
    expect(eventTypeOptions(['file.saved', 'export.completed', 'file.imported'])).toEqual([
      'export.*',
      'file.*',
      'file.saved',
      'export.completed',
      'file.imported',
    ]);
  });
});
