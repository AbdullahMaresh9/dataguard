import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import '@/api/client';
import { useActiveWorkspace } from '@/features/files/activeWorkspace';
import i18n from '@/i18n';
import { renderWithQuery } from '@/test/render';

import { MatchingPage } from './MatchingPage';

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': status >= 400 ? 'application/problem+json' : 'application/json' },
  });

type Handler = (req: Request, url: URL) => Response | undefined | Promise<Response | undefined>;

function server(handler: Handler) {
  const calls: Request[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (req: Request) => {
      calls.push(req.clone());
      const url = new URL(req.url);
      return (await handler(req, url)) ?? json({ items: [] });
    }),
  );
  return calls;
}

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
  recordCount: 19,
  currentVersion: { id: '01V', versionNo: 1, sha256: 'a'.repeat(64) },
  warnings: [],
};
const rules = [
  {
    id: 'r1',
    sourceCol: 1,
    targetCol: 2,
    comparator: 'identifier',
    role: 'primary',
    weight: 3,
    required: false,
    fieldThreshold: null,
    normalization: {},
    missingPolicy: null,
    conflictPolicy: 'conflict_if_different',
    tolerance: 0,
  },
  {
    id: 'r2',
    sourceCol: 2,
    targetCol: 1,
    comparator: 'token_sort',
    role: 'primary',
    weight: 2,
    required: false,
    fieldThreshold: null,
    normalization: {},
    missingPolicy: null,
    conflictPolicy: 'none',
    tolerance: 0,
  },
];
const profile = {
  id: '01P',
  name: 'طلاب مقابل السجل',
  description: null,
  purpose: 'match',
  sourceWorksheetId: '01L',
  targetWorksheetId: '01R',
  rules,
  thresholds: { high: 90, medium: 75, low: 60, minCoverage: 0.6 },
  blocking: { keys: [], maxBlockSize: 2000, window: null },
  missingValuePolicy: 'skip',
  version: 1,
  updatedAt: '2026-12-01T10:00:00Z',
};
const run = {
  id: '01RUN',
  profileId: '01P',
  profileName: profile.name,
  status: 'completed',
  jobId: '01J',
  sourceWorksheetId: '01L',
  targetWorksheetId: '01R',
  stats: {
    recordsLeft: 9,
    recordsRight: 10,
    possiblePairs: 90,
    comparisons: 14,
    reductionPct: 84.44,
    blocks: 12,
    largestBlock: 3,
    oversizedBlocks: 1,
    oversized: [{ key: 'B:first_token', value: 'محمد', size: 2400, handled: 'skipped' }],
    recordsWithoutKey: 0,
    keyLabels: ['A:exact', 'B:first_token'],
    defaultBlocking: true,
    candidates: 8,
    groups: 7,
    fullComparison: false,
  },
  startedAt: '2026-12-01T10:00:00Z',
  finishedAt: '2026-12-01T10:00:01Z',
};
const side = (ws: string, sheet: string, row: number) => ({
  fileId: '01F',
  worksheetId: ws,
  sheet,
  row,
  ref: `A${String(row)}`,
});
const candidate = {
  id: '01C',
  groupId: '01G',
  left: side('01L', 'الطلاب', 6),
  right: side('01R', 'السجل', 6),
  score: 71.4,
  coverage: 1,
  classification: 'conflicting',
  reasons: [
    {
      sourceCol: 1,
      targetCol: 2,
      comparator: 'identifier',
      present: true,
      similarity: 0,
      rawSimilarity: 0,
      weight: 3,
      contribution: 0,
      reasonKey: 'conflict',
      left: '1005',
      right: '2005',
    },
    {
      sourceCol: 2,
      targetCol: 1,
      comparator: 'token_sort',
      present: true,
      similarity: 1,
      rawSimilarity: 1,
      weight: 2,
      contribution: 40,
      reasonKey: 'equal',
      left: 'عبد الرحمن يحيى',
      right: 'عبد الرحمن يحيى',
    },
  ],
  flags: ['CONFLICT:1'],
  status: 'candidate',
  duplicateKind: 'fuzzy',
};
const group = {
  id: '01G',
  runId: '01RUN',
  groupType: 'pair',
  classification: 'conflicting',
  maxScore: 71.4,
  minPairScore: 71.4,
  leftCount: 1,
  rightCount: 1,
  candidateCount: 1,
  status: 'open',
  best: candidate,
  cohesion: null,
  primaryRecordUid: null,
  decisionOpId: null,
};
const sheet = (id: string, name: string) => ({
  worksheet: { id, fileId: '01F', name, index: 0, kind: 'worksheet' },
  columns: [
    { index: 1, letter: 'A', header: 'الرقم الوطني', hidden: false, inferredType: 'identifier', nonEmpty: 9 },
    { index: 2, letter: 'B', header: 'الاسم', hidden: false, inferredType: 'text', nonEmpty: 9 },
  ],
});

function common(url: URL): Response | undefined {
  const p = url.pathname;
  if (p === '/api/v1/workspaces/01WS/files') return json({ items: [file], nextCursor: null });
  if (p === '/api/v1/workbooks/01F/worksheets')
    return json([
      { id: '01L', name: 'الطلاب', index: 0, kind: 'worksheet' },
      { id: '01R', name: 'السجل', index: 1, kind: 'worksheet' },
    ]);
  if (p === '/api/v1/worksheets/01L') return json(sheet('01L', 'الطلاب'));
  if (p === '/api/v1/worksheets/01R') return json(sheet('01R', 'السجل'));
  if (p.endsWith('/matching/profiles')) return json({ items: [profile] });
  if (p.endsWith('/matching/runs')) return json({ items: [run] });
  if (p === '/api/v1/matching/runs/01RUN') return json(run);
  if (p === '/api/v1/matching/runs/01RUN/counts')
    return json({
      byClassification: { conflicting: 1, exact: 4, high: 2 },
      byGroupType: { pair: 6, one_to_many: 1 },
      byStatus: { open: 7 },
      candidatesByStatus: { candidate: 8 },
    });
  if (p === '/api/v1/matching/runs/01RUN/groups') return json({ items: [group], nextCursor: null });
  if (p === '/api/v1/matching/runs/01RUN/reconciliation') return json(null);
  return undefined;
}

describe('MatchingPage', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('ar');
    useActiveWorkspace.getState().setWorkspace({ id: '01WS', name: 'مساحة' });
  });
  afterEach(() => {
    useActiveWorkspace.getState().setWorkspace(null);
    vi.unstubAllGlobals();
  });

  it('warns that similarity is not identity and shows blocking statistics', async () => {
    server((_req, url) => common(url));
    renderWithQuery(<MatchingPage onOpenCell={vi.fn()} />);
    expect(await screen.findAllByText('التشابه العالي لا يعني أنه نفس الشخص')).not.toHaveLength(0);
    const stats = await screen.findByRole('region', { name: 'إحصاءات التجميع والمقارنة' });
    expect(within(stats).getByText('المقارنات الفعلية').nextSibling).toHaveTextContent('14');
    expect(within(stats).getByText('كل الأزواج الممكنة').nextSibling).toHaveTextContent('90');
    expect(within(stats).getByText(/مفاتيح تلقائية من الحقول الأساسية/)).toBeInTheDocument();
    expect(within(stats).getByText(/«محمد»: 2,400 سجل \(لم تُقارن\)/)).toBeInTheDocument();
    const byClass = await screen.findByRole('list', { name: 'حسب التصنيف' });
    expect(within(byClass).getByText('متعارض: 1')).toBeInTheDocument();
  });

  it('explains a group field by field and records a decision without touching data', async () => {
    const calls = server((req, url) => {
      if (url.pathname === '/api/v1/matching/groups/01G')
        return json({ group, candidates: [candidate], records: [], fields: [] });
      if (url.pathname === '/api/v1/matching/groups/01G/decision' && req.method === 'POST')
        return json({
          group,
          candidates: [{ ...candidate, status: 'rejected' }],
          records: [],
          fields: [],
        });
      return common(url);
    });
    const onOpenCell = vi.fn();
    renderWithQuery(<MatchingPage onOpenCell={onOpenCell} />);
    await userEvent.click(await screen.findByRole('button', { name: 'عرض' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('تعارض في A · الرقم الوطني')).toBeInTheDocument();
    expect(within(dialog).getByText('1005')).toBeInTheDocument();
    expect(within(dialog).getByText('2005')).toBeInTheDocument();
    expect(within(dialog).getByText(/علامات للمراجعة لا تغيّر أي خلية/)).toBeInTheDocument();
    expect(within(dialog).getByText('تشابه تقريبي')).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: 'ليس نفس السجل' }));
    await waitFor(() => {
      expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/matching/groups/01G/decision'))).toBe(
        true,
      );
    });
    const post = calls.find((c) => c.method === 'POST' && c.url.endsWith('/decision'));
    expect(await post?.json()).toEqual({ action: 'reject_pair', candidateId: '01C', recordUid: null });
    expect(calls.some((c) => c.url.includes('/operations') || c.headers.has('If-Match'))).toBe(false);
    await userEvent.click(
      within(dialog).getAllByRole('button', { name: /الانتقال إلى الخلية/ })[0] as HTMLElement,
    );
    expect(onOpenCell).toHaveBeenCalledWith({ fileId: '01F', worksheetId: '01L', ref: 'A6' });
  });

  it('shows column suggestions with their reasons and never saves them by itself', async () => {
    const calls = server((_req, url) => {
      if (url.pathname.endsWith('/matching/profiles')) return json({ items: [] });
      if (url.pathname.endsWith('/matching/runs')) return json({ items: [] });
      if (url.pathname.endsWith('/matching/column-suggestions'))
        return json({
          items: [
            {
              sourceCol: 2,
              targetCol: 1,
              score: 92,
              comparator: 'token_sort',
              role: 'secondary',
              conflictPolicy: 'none',
              reasons: [{ key: 'header_similar', params: { score: 92 } }],
            },
          ],
        });
      return common(url);
    });
    renderWithQuery(<MatchingPage onOpenCell={vi.fn()} />);
    const source = await screen.findByLabelText('الورقة المصدر');
    await waitFor(() => {
      expect(within(source).getAllByRole('option').length).toBeGreaterThan(1);
    });
    await userEvent.selectOptions(source, '01L');
    await userEvent.selectOptions(screen.getByLabelText('الورقة الهدف'), '01R');
    await userEvent.click(screen.getByRole('button', { name: 'اقتراح الأعمدة' }));
    expect(await screen.findByText('عنوان متشابه 92%')).toBeInTheDocument();
    expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/matching/profiles'))).toBe(false);
    await userEvent.click(screen.getByRole('button', { name: 'استخدام المحدد' }));
    expect(await screen.findByRole('table', { name: 'الحقول المقارنة' })).toBeInTheDocument();
    expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/matching/profiles'))).toBe(false);
  });

  it('applies the saved rules that fit the chosen sheets automatically', async () => {
    const calls = server((_req, url) => {
      if (url.pathname.endsWith('/matching/profiles')) return json({ items: [] });
      if (url.pathname.endsWith('/matching/runs')) return json({ items: [] });
      if (url.pathname.endsWith('/matching/templates/apply'))
        return json({
          template: {
            id: '01T',
            name: 'مطابقة المستفيدين',
            purpose: 'match',
            fields: [],
            useCount: 1,
            updatedAt: '',
          },
          rules,
          missing: ['تاريخ الميلاد'],
          coverage: 0.67,
          thresholds: { high: 92, medium: 75, low: 60, minCoverage: 0.6 },
          blocking: {
            keys: [{ sourceCol: 1, method: 'exact', length: 3 }],
            maxBlockSize: 2000,
            window: null,
          },
          missingValuePolicy: 'skip',
        });
      if (url.pathname.endsWith('/matching/templates'))
        return json({
          items: [
            {
              id: '01T',
              name: 'مطابقة المستفيدين',
              purpose: 'match',
              fields: [],
              useCount: 1,
              updatedAt: '',
            },
          ],
        });
      return common(url);
    });
    renderWithQuery(<MatchingPage onOpenCell={vi.fn()} />);
    const source = await screen.findByLabelText('الورقة المصدر');
    await waitFor(() => {
      expect(within(source).getAllByRole('option').length).toBeGreaterThan(1);
    });
    await userEvent.selectOptions(source, '01L');
    await userEvent.selectOptions(screen.getByLabelText('الورقة الهدف'), '01R');
    expect(
      await screen.findByText('طُبّقت القواعد المحفوظة «مطابقة المستفيدين» تلقائياً (2 من 3 حقول).'),
    ).toBeInTheDocument();
    expect(screen.getByText('حقول لم يُعثر عليها في هذه الأوراق: تاريخ الميلاد')).toBeInTheDocument();
    expect(await screen.findByRole('table', { name: 'الحقول المقارنة' })).toBeInTheDocument();
    const apply = calls.filter((c) => c.url.endsWith('/matching/templates/apply'));
    expect(await apply[apply.length - 1]?.json()).toEqual({
      sourceWorksheetId: '01L',
      targetWorksheetId: '01R',
      templateId: null,
    });
    expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/matching/profiles'))).toBe(false);
    expect(screen.getByRole('option', { name: 'مطابقة المستفيدين' })).toBeInTheDocument();
  });

  it('stale results keep a banner with a re-run button and block decisions on changed records', async () => {
    const stale = { ...run, stale: true, staleReasons: ['edited'] };
    const calls = server((req, url) => {
      if (url.pathname.endsWith('/matching/runs') && req.method === 'POST')
        return json({ jobId: '01J2', runId: '01RUN' }, 202);
      if (url.pathname.endsWith('/matching/runs')) return json({ items: [stale] });
      if (url.pathname === '/api/v1/matching/runs/01RUN') return json(stale);
      if (url.pathname === '/api/v1/matching/groups/01G')
        return json({
          group,
          candidates: [candidate],
          records: [{ recordUid: 'u1', worksheetId: '01L', row: 6, values: [] }],
          fields: [],
          changedRecords: ['u1'],
        });
      return common(url);
    });
    renderWithQuery(<MatchingPage onOpenCell={vi.fn()} />);
    expect(await screen.findByText('النتائج قديمة')).toBeInTheDocument();
    expect(screen.getByText('عُدّلت خلايا في الأوراق المطابقة بعد هذا التشغيل.')).toBeInTheDocument();
    await userEvent.click(await screen.findByRole('button', { name: 'عرض' }));
    const dialog = await screen.findByRole('dialog');
    expect(
      await within(dialog).findByText('تغيّرت سجلات هذه المجموعة بعد التشغيل؛ أعد التشغيل قبل اتخاذ قرار.'),
    ).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'ليس نفس السجل' })).toBeDisabled();
    expect(within(dialog).getByText('تغيّر')).toBeInTheDocument();
    await userEvent.keyboard('{Escape}');
    await userEvent.click(screen.getByRole('button', { name: 'إعادة تشغيل المطابقة' }));
    await waitFor(() => {
      expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/matching/runs'))).toBe(true);
    });
    const post = calls.find((c) => c.method === 'POST' && c.url.endsWith('/matching/runs'));
    expect(await post?.json()).toEqual({ profileId: '01P' });
  });
});
