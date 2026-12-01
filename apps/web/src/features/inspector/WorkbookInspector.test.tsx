import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import '@/api/client';
import i18n from '@/i18n';
import { renderWithQuery } from '@/test/render';

import { cellText, columnLetter } from './cellText';
import { WorkbookInspector } from './WorkbookInspector';

const sheet = {
  id: '01S',
  fileId: '01F',
  index: 0,
  name: 'الطلاب',
  state: 'visible',
  kind: 'worksheet',
  dimension: 'A1:C3',
  maxRow: 3,
  maxCol: 3,
  headerRow: 1,
  dataFirstRow: 2,
  dataLastRow: 3,
  isRtl: true,
  isProtected: false,
  editable: true,
  notEditableReason: null,
  recordCount: 3,
  features: {},
};

const risk = {
  fileId: '01F',
  versionId: '01V',
  overall: 'WARN',
  compatibility: 'limited',
  features: [
    {
      feature: 'MERGE_CELLS',
      cellEdit: 'OK',
      reasonKey: 'risk.sheet.mergeCells',
      sheet: 'الطلاب',
      params: { count: 2 },
    },
    {
      feature: 'LONG_NUMBERS',
      cellEdit: 'WARN',
      reasonKey: 'risk.sheet.longNumbers',
      sheet: 'الطلاب',
      params: { count: 1 },
    },
  ],
};

const rows = {
  worksheetId: '01S',
  startRow: 1,
  endRow: 100,
  rows: [
    {
      recordUid: 'r1',
      row: 1,
      cells: [
        { t: 's', raw: 'الرقم' },
        { t: 's', raw: 'الاسم' },
        { t: 's', raw: 'المجموع' },
      ],
    },
    {
      recordUid: 'r2',
      row: 2,
      cells: [
        { t: 's', raw: '1001' },
        { t: 's', raw: 'أحمد' },
        { t: 'f', formula: 'A2*2', cached: { t: 'n', raw: '2002' }, kind: 'normal' },
      ],
      edited: [2],
    },
  ],
};

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': status >= 400 ? 'application/problem+json' : 'application/json' },
  });

function server(handler: (req: Request) => Response) {
  const calls: Request[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn((req: Request) => {
      calls.push(req.clone());
      return Promise.resolve(handler(req));
    }),
  );
  return calls;
}

const route = (req: Request) => {
  const p = new URL(req.url).pathname;
  if (p === '/api/v1/workbooks/01F/risk') return json(risk);
  if (p === '/api/v1/workbooks/01F/worksheets') return json([sheet]);
  if (p === '/api/v1/worksheets/01S')
    return json({
      worksheet: sheet,
      columns: [
        { index: 1, letter: 'A', header: 'الرقم', inferredType: 'identifier', hidden: false, nonEmpty: 2 },
        { index: 2, letter: 'B', header: 'الاسم', inferredType: 'text', hidden: false, nonEmpty: 2 },
      ],
    });
  if (p === '/api/v1/worksheets/01S/rows') return json(rows);
  if (p === '/api/v1/worksheets/01S/cells/C2')
    return json({
      worksheetId: '01S',
      ref: 'C2',
      row: 2,
      col: 3,
      recordUid: 'r2',
      edited: false,
      original: { t: 'f', formula: 'A2*2', cached: { t: 'n', raw: '2002' }, kind: 'normal', stale: true },
      current: { t: 'f', formula: 'A2*2', cached: { t: 'n', raw: '2002' }, kind: 'normal', stale: true },
    });
  if (p === '/api/v1/workspaces/01WS')
    return json({
      id: '01WS',
      name: 'w',
      status: 'active',
      revision: 4,
      schemaRevision: 'w0002',
      createdAt: '',
      lastOpenedAt: null,
    });
  if (p === '/api/v1/worksheets/01S/header') return json({ jobId: '01J' }, 202);
  if (p === '/api/v1/jobs/01J')
    return json({
      id: '01J',
      status: 'succeeded',
      progress: 1,
      kind: 'x',
      workspaceId: '01WS',
      cancellable: false,
      createdAt: '',
      startedAt: null,
      finishedAt: null,
      stageKey: null,
      result: null,
      error: null,
    });
  return json({ status: 404, code: 'NOT_FOUND', messageKey: 'errors.notFound' }, 404);
};

describe('WorkbookInspector', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('ar');
  });

  it('shows the risk assessment with per-feature levels', async () => {
    server(route);
    renderWithQuery(<WorkbookInspector fileId="01F" workspaceId="01WS" onClose={() => undefined} />);
    expect(await screen.findByText('يتطلب انتباهاً')).toBeInTheDocument();
    expect(screen.getByText('توافق محدود')).toBeInTheDocument();
    expect(screen.getByText('خلايا مدمجة: 2')).toBeInTheDocument();
    expect(screen.getByText('أرقام بأكثر من 15 خانة: 1')).toBeInTheDocument();
    expect(screen.getByText('تحذير')).toBeInTheDocument();
  });

  it('previews rows exactly as stored and opens cell details', async () => {
    server(route);
    const user = userEvent.setup();
    renderWithQuery(<WorkbookInspector fileId="01F" workspaceId="01WS" onClose={() => undefined} />);
    expect(await screen.findByText('أحمد')).toBeInTheDocument();
    expect(screen.getByText('2002')).toBeInTheDocument();
    expect(screen.getByText('معرّف رقمي')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'C2' }));
    expect(await screen.findByText('=A2*2')).toBeInTheDocument();
    expect(screen.getByText(/قد تكون قديمة حتى يعيد Excel الحساب/)).toBeInTheDocument();
  });

  it('applies a header row with If-Match', async () => {
    const calls = server(route);
    const user = userEvent.setup();
    renderWithQuery(<WorkbookInspector fileId="01F" workspaceId="01WS" onClose={() => undefined} />);
    const input = await screen.findByLabelText('رقم صف العناوين');
    await user.clear(input);
    await user.type(input, '2');
    await user.click(screen.getByRole('button', { name: 'اعتماد' }));
    await waitFor(() => {
      expect(calls.some((c) => c.method === 'PUT')).toBe(true);
    });
    const put = calls.find((c) => c.method === 'PUT');
    expect(put?.headers.get('if-match')).toBe('"4"');
    expect(await put?.json()).toEqual({ headerRow: 2 });
    expect(await screen.findByText('تم تحديث صف العناوين.')).toBeInTheDocument();
  });
});

describe('cellText', () => {
  const t = i18n.t.bind(i18n);
  it('keeps raw values untouched', () => {
    expect(cellText({ t: 'n', raw: '0.1000000000000000055511' }, t)).toBe('0.1000000000000000055511');
    expect(cellText({ t: 's', raw: '00123' }, t)).toBe('00123');
    expect(cellText({ t: 'd', raw: '2024-03-01' }, t)).toBe('2024-03-01');
    expect(cellText({ t: 'z' }, t)).toBe('');
    expect(cellText({ t: 'f', formula: 'SUM(A1:A2)' }, t)).toBe('=SUM(A1:A2)');
  });
  it('converts column numbers to letters', () => {
    expect([1, 26, 27, 52, 703, 16384].map(columnLetter)).toEqual(['A', 'Z', 'AA', 'AZ', 'AAA', 'XFD']);
  });
});
