import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import '@/api/client';
import type { GroupDetailDto } from '@/api/client';
import i18n from '@/i18n';
import { renderWithQuery } from '@/test/render';

import { MergeDialog } from './MergeDialog';
import { cellState } from './OperationPreview';
import { ReconcileSection } from './ReconcileSection';

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': status >= 400 ? 'application/problem+json' : 'application/json' },
  });

function server(handler: (req: Request, url: URL) => Response | undefined) {
  const calls: Request[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn((req: Request) => {
      calls.push(req.clone());
      const url = new URL(req.url);
      return Promise.resolve(handler(req, url) ?? json({ items: [] }));
    }),
  );
  return calls;
}

const s = (raw: string) => ({ t: 's' as const, raw });
const side = (row: number) => ({
  fileId: '01F',
  worksheetId: '01S',
  sheet: 'المسجلون',
  row,
  ref: `A${String(row)}`,
});
const detail: GroupDetailDto = {
  group: {
    id: '01G',
    runId: '01RUN',
    groupType: 'duplicate_cluster' as const,
    classification: 'high' as const,
    maxScore: 92,
    minPairScore: 92,
    leftCount: 2,
    rightCount: 2,
    candidateCount: 1,
    status: 'open' as const,
    best: null,
    cohesion: null,
    primaryRecordUid: null,
    decisionOpId: null,
    statusReason: null,
  },
  candidates: [
    {
      id: '01C',
      groupId: '01G',
      left: side(4),
      right: side(5),
      score: 92,
      coverage: 1,
      classification: 'high' as const,
      reasons: [],
      flags: [],
      status: 'candidate' as const,
      duplicateKind: 'by_id' as const,
    },
  ],
  records: [
    { recordUid: 'u4', worksheetId: '01S', row: 4, values: [s('1002'), s('فاطمة'), s('077'), s('قديم')] },
    {
      recordUid: 'u5',
      worksheetId: '01S',
      row: 5,
      values: [s('1002'), s('فاطمه'), { t: 'z' as const, raw: '' }, s('جديد')],
    },
  ],
  fields: [
    { leftCol: 1, rightCol: 1, header: 'الرقم الوطني' },
    { leftCol: 2, rightCol: 2, header: 'الاسم' },
    { leftCol: 3, rightCol: 3, header: 'الهاتف' },
    { leftCol: 4, rightCol: 4, header: 'ملاحظات' },
  ],
};
const preview = {
  id: '01OP',
  seq: 1,
  type: 'merge_fields',
  status: 'previewed',
  approval: 'pending',
  reason: null,
  fileId: '01F',
  itemCount: 2,
  createdAt: '2026-12-01T10:00:00Z',
  revision: 3,
  destructive: true,
  impact: {
    fileId: '01F',
    cellsChanged: 2,
    sample: [
      {
        location: {
          fileId: '01F',
          worksheetId: '01S',
          sheet: 'المسجلون',
          recordUid: 'u4',
          row: 4,
          col: 3,
          ref: 'C4',
        },
        oldValue: s('077'),
        newValue: s('078'),
      },
    ],
  },
  risks: [],
  confirmationToken: 'tok',
};

describe('merge and reconciliation', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('ar');
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('compares like the server: trimmed text, formulas by cached value, empty is missing', () => {
    expect(cellState(s('أ '), s('أ'))).toBe('equal');
    expect(cellState(s('أ'), s('ا'))).toBe('different');
    expect(cellState(null, s('x'))).toBe('missing_left');
    expect(cellState(s('x'), s('  '))).toBe('missing_right');
    expect(
      cellState({ t: 'f', raw: '', formula: 'A1', cached: { t: 'n', raw: '5' } }, { t: 'n', raw: '5' }),
    ).toBe('equal');
  });

  it('needs a source for every differing field, previews, and changes nothing before approval', async () => {
    const calls = server((req, url) => {
      if (url.pathname === '/api/v1/workspaces/01WS' && req.method === 'GET') return json({ revision: 3 });
      if (url.pathname === '/api/v1/operations' && req.method === 'POST') return json(preview);
      if (url.pathname === '/api/v1/operations/01OP/approve')
        return json({ ...preview, status: 'applied', approval: 'approved', confirmationToken: null });
      return undefined;
    });
    const onClose = vi.fn();
    renderWithQuery(<MergeDialog workspaceId="01WS" detail={detail} open onClose={onClose} />);
    const dialog = await screen.findByRole('dialog');
    // primary = row 4: the name differs, the note differs; phone only missing in the secondary
    expect(within(dialog).getByText('حقلان مختلفان بلا مصدر.')).toBeInTheDocument();
    expect(within(dialog).getAllByText('مختلف')).toHaveLength(2);
    expect(within(dialog).getByText('ناقص في الثاني')).toBeInTheDocument();
    const previewBtn = within(dialog).getByRole('button', { name: 'معاينة التغيير' });
    expect(previewBtn).toBeDisabled();
    const name = within(dialog).getByRole('group', { name: 'مصدر قيمة «الاسم»' });
    await userEvent.click(within(name).getByRole('radio', { name: 'الأساسي' }));
    const note = within(dialog).getByRole('group', { name: 'مصدر قيمة «ملاحظات»' });
    await userEvent.click(within(note).getByRole('radio', { name: 'قيمة أخرى' }));
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'القيمة الجديدة لـ«ملاحظات»' }), 'مدمج');
    expect(within(dialog).getByText('كل الحقول المختلفة لها مصدر.')).toBeInTheDocument();
    await userEvent.click(previewBtn);
    expect(
      await within(dialog).findByRole('heading', { name: 'معاينة: لم يتغير شيء بعد' }),
    ).toBeInTheDocument();
    expect(within(dialog).getByText('ستتغير خليتان.')).toBeInTheDocument();
    expect(within(dialog).getByText('ستُستبدل قيم موجودة. يمكن التراجع لاحقاً.')).toBeInTheDocument();
    const post = calls.find((c) => c.method === 'POST' && c.url.endsWith('/operations'));
    expect(post?.headers.get('if-match')).toBe('"3"');
    expect(await post?.json()).toEqual({
      type: 'merge_fields',
      workspaceId: '01WS',
      primaryRecordUid: 'u4',
      secondaryRecordUid: 'u5',
      matchGroupId: '01G',
      fieldSources: [
        { col: 2, source: 'primary', secondaryCol: 2, value: null },
        { col: 4, source: 'custom', secondaryCol: 4, value: { t: 's', raw: 'مدمج' } },
      ],
      reason: null,
    });
    expect(calls.some((c) => c.url.includes('/approve'))).toBe(false); // TEST L: no auto-apply
    await userEvent.click(within(dialog).getByRole('button', { name: 'موافقة وتطبيق' }));
    await waitFor(() => {
      expect(onClose).toHaveBeenCalled();
    });
    const approve = calls.find((c) => c.url.endsWith('/operations/01OP/approve'));
    expect(await approve?.json()).toEqual({ confirmationToken: 'tok' });
  });

  it('lists reconciliation items by category with a symbol-and-text cell diff', async () => {
    const session = {
      id: '01SES',
      runId: '01RUN',
      sourceWorksheetId: '01L',
      targetWorksheetId: '01R',
      fields: [
        { leftCol: 1, rightCol: 2, header: 'الرقم الوطني' },
        { leftCol: 2, rightCol: 1, header: 'الاسم' },
      ],
      categories: { partial: 1, only_target: 1 },
      statusCounts: { open: 2 },
      items: 2,
      createdAt: '2026-12-01T10:00:00Z',
    };
    const item = {
      id: '01IT',
      sessionId: '01SES',
      seq: 1,
      category: 'partial',
      leftRecordUid: 'l3',
      rightRecordUid: 'r3',
      leftRow: 3,
      rightRow: 3,
      candidateId: '01C',
      groupId: '01G',
      score: 88,
      status: 'open',
      operationId: null,
    };
    let created = false;
    const calls = server((req, url) => {
      if (url.pathname === '/api/v1/matching/runs/01RUN/reconciliation') {
        if (req.method === 'POST') {
          created = true;
          return json(session, 201);
        }
        return created
          ? json(session)
          : json({ status: 404, code: 'NOT_FOUND', messageKey: 'errors.notFound', params: {} }, 404);
      }
      if (url.pathname === '/api/v1/reconciliation/01SES/items')
        return json({
          items: [
            {
              item,
              left: { recordUid: 'l3', worksheetId: '01L', row: 3, values: [s('1002'), s('فاطمة')] },
              right: { recordUid: 'r3', worksheetId: '01R', row: 3, values: [s('فاطمه'), s('1002')] },
              states: ['equal', 'different'],
            },
          ],
          nextCursor: null,
        });
      if (url.pathname === '/api/v1/workspaces/01WS' && req.method === 'GET') return json({ revision: 7 });
      if (url.pathname === '/api/v1/operations' && req.method === 'POST')
        return json({ ...preview, type: 'reconcile_apply', destructive: true });
      return undefined;
    });
    const run = {
      id: '01RUN',
      profileId: '01P',
      profileName: 'x',
      status: 'completed' as const,
      jobId: '01J',
      sourceWorksheetId: '01L',
      targetWorksheetId: '01R',
      stats: {},
      startedAt: '2026-12-01T10:00:00Z',
      finishedAt: null,
    };
    renderWithQuery(<ReconcileSection workspaceId="01WS" run={run} />);
    await userEvent.click(await screen.findByRole('button', { name: 'بدء المقارنة' }));
    const cats = await screen.findByRole('list', { name: 'حسب الفئة' });
    expect(within(cats).getByText('متشابه مع اختلافات: 1')).toBeInTheDocument();
    expect(within(cats).getByText('في الهدف فقط: 1')).toBeInTheDocument();
    await userEvent.click(await screen.findByRole('button', { name: 'مقارنة' }));
    const diff = await screen.findByRole('table', { name: 'مقارنة الخلايا' });
    expect(within(diff).getByText('≠')).toBeInTheDocument();
    expect(within(diff).getByText('متطابق')).toBeInTheDocument();
    expect(within(diff).getAllByRole('checkbox')).toHaveLength(1); // equal fields have nothing to copy
    await userEvent.click(within(diff).getByRole('checkbox', { name: 'نسخ «الاسم» من السجل المرجعي' }));
    await userEvent.click(screen.getByRole('button', { name: 'معاينة التغيير' }));
    expect(await screen.findByRole('heading', { name: 'معاينة: لم يتغير شيء بعد' })).toBeInTheDocument();
    const post = calls.find((c) => c.method === 'POST' && c.url.endsWith('/operations'));
    expect(await post?.json()).toEqual({
      type: 'reconcile_apply',
      workspaceId: '01WS',
      entries: [{ itemId: '01IT', referenceSide: 'left', fields: [{ col: 1, source: 'reference' }] }],
      reason: null,
    });
  });
});
