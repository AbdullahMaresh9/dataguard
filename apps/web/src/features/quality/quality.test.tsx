import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import '@/api/client';
import { useActiveWorkspace } from '@/features/files/activeWorkspace';
import i18n from '@/i18n';
import { renderWithQuery } from '@/test/render';

import { CleaningPage, visibleText } from './CleaningPage';
import { parseParam, VALIDATION_PARAMS } from './ruleParams';
import { ValidationPage } from './ValidationPage';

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
  sheetCount: 1,
  recordCount: 7,
  currentVersion: { id: '01V', versionNo: 1, sha256: 'a'.repeat(64) },
  warnings: [],
};
const location = { fileId: '01F', worksheetId: '01S', sheet: 'البيانات', row: 3, col: 2, ref: 'B3' };
const run = (kind: string) => ({
  id: '01RUN',
  kind,
  profileId: '01P',
  profileName: 'افتراضي',
  status: 'completed',
  jobId: '01J',
  scope: { fileIds: ['01F'], worksheetIds: ['01S'] },
  stats: {},
  startedAt: '2026-12-01T10:00:00Z',
  finishedAt: '2026-12-01T10:00:01Z',
});
const rule = {
  id: '01R',
  ruleType: 'required',
  scope: 'column',
  target: { worksheetId: '01S', col: 2 },
  params: {},
  severity: 'critical',
  enabled: true,
  order: 1,
};
const vProfile = {
  id: '01P',
  name: 'افتراضي',
  description: null,
  isDefault: true,
  version: 1,
  updatedAt: '2026-12-01T10:00:00Z',
  rules: [rule],
};
const issue = {
  id: '01I',
  runId: '01RUN',
  ruleId: '01R',
  ruleType: 'required',
  severity: 'critical',
  location,
  recordUid: '01REC',
  originalValue: null,
  explanationKey: 'validation.issue.required',
  explanationParams: {},
  suggestedValue: null,
  status: 'open',
  statusReason: null,
  changedSinceRun: false,
};

function common(url: URL): Response | undefined {
  const p = url.pathname;
  if (p === '/api/v1/workspaces/01WS/files') return json({ items: [file], nextCursor: null });
  if (p === '/api/v1/workspaces/01WS') return json({ id: '01WS', revision: 7 });
  if (p.endsWith('/canonical-fields')) return json({ items: [] });
  if (p === '/api/v1/workbooks/01F/worksheets') return json([]);
  if (p === '/api/v1/worksheets/01S')
    return json({
      worksheet: { id: '01S', fileId: '01F', name: 'البيانات', index: 0, kind: 'worksheet' },
      columns: [{ index: 2, letter: 'B', header: 'الاسم', hidden: false, inferredType: 'text', nonEmpty: 5 }],
    });
  return undefined;
}

describe('quality helpers', () => {
  it('makes spaces and hidden characters visible', () => {
    expect(visibleText(' a\u00A0b\u200Fc  ')).toBe('·a⍽b◌c··');
  });

  it('parses parameter inputs to JSON values', () => {
    const [minParts] = VALIDATION_PARAMS.name_completeness;
    expect(minParts && parseParam(minParts, ' 3 ')).toBe(3);
    expect(minParts && parseParam(minParts, '')).toBeUndefined();
    const [values] = VALIDATION_PARAMS.allowed_values;
    expect(values && parseParam(values, 'ذكر، أنثى,\nآخر')).toEqual(['ذكر', 'أنثى', 'آخر']);
  });
});

describe('ValidationPage', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('ar');
    useActiveWorkspace.getState().setWorkspace({ id: '01WS', name: 'مساحة' });
  });
  afterEach(() => {
    useActiveWorkspace.getState().setWorkspace(null);
    vi.unstubAllGlobals();
  });

  it('shows brief counts, filters by a count and opens the issue cell', async () => {
    const calls = server((_req, url) => {
      const p = url.pathname;
      if (p.endsWith('/validation/profiles')) return json({ items: [vProfile] });
      if (p.endsWith('/validation/runs')) return json({ items: [run('validation')] });
      if (p === '/api/v1/validation/runs/01RUN') return json(run('validation'));
      if (p.endsWith('/counts'))
        return json({
          bySeverity: { critical: 2, warning: 5 },
          byStatus: { open: 7 },
          byRule: { '01R': 2 },
        });
      if (p.endsWith('/issues')) return json({ items: [issue], nextCursor: null });
      return common(url);
    });
    const onOpenCell = vi.fn();
    renderWithQuery(<ValidationPage onOpenCell={onOpenCell} />);

    const severity = await screen.findByRole('list', { name: 'حسب الخطورة' });
    expect(within(severity).getByText('حرج: 2')).toBeInTheDocument();
    expect(within(severity).getByText('تحذير: 5')).toBeInTheDocument();
    expect(screen.getByText('الحقل إلزامي وهو فارغ.')).toBeInTheDocument();
    expect(screen.getAllByText('(فارغ)').length).toBeGreaterThan(0);

    await userEvent.click(screen.getByRole('button', { name: /الانتقال إلى الخلية/ }));
    expect(onOpenCell).toHaveBeenCalledWith({ fileId: '01F', worksheetId: '01S', ref: 'B3' });

    await userEvent.click(within(severity).getByRole('button', { name: 'حرج: 2' }));
    await waitFor(() => {
      expect(calls.some((c) => new URL(c.url).searchParams.get('severity') === 'critical')).toBe(true);
    });
  });

  it('applies a suggestion with the workspace revision as If-Match', async () => {
    const suggested = {
      ...issue,
      suggestedValue: { t: 'n', raw: '15' },
      explanationKey: 'validation.issue.numberAsText',
    };
    const calls = server((req, url) => {
      const p = url.pathname;
      if (p.endsWith('/validation/profiles')) return json({ items: [vProfile] });
      if (p.endsWith('/validation/runs')) return json({ items: [run('validation')] });
      if (p === '/api/v1/validation/runs/01RUN') return json(run('validation'));
      if (p.endsWith('/counts')) return json({ bySeverity: {}, byStatus: { open: 1 }, byRule: {} });
      if (p.endsWith('/issues')) return json({ items: [suggested], nextCursor: null });
      if (p.endsWith('/apply-suggestion') && req.method === 'POST') return json({ id: '01OP' });
      return common(url);
    });
    renderWithQuery(<ValidationPage onOpenCell={vi.fn()} />);
    await userEvent.click(await screen.findByRole('button', { name: 'تطبيق الاقتراح' }));
    await waitFor(() => {
      const post = calls.find((c) => c.method === 'POST' && c.url.endsWith('/apply-suggestion'));
      expect(post?.headers.get('if-match')).toBe('"7"');
    });
    expect(await screen.findByText(/طُبّق الاقتراح على B3/)).toBeInTheDocument();
  });
});

describe('CleaningPage', () => {
  const proposal = {
    id: '01PR',
    runId: '01RUN',
    location,
    recordUid: '01REC',
    originalValue: { t: 's', raw: '  أحمد  علي ' },
    proposedValue: { t: 's', raw: 'أحمد علي' },
    appliedRules: [{ ruleType: 'trim', descriptionKey: 'cleaning.rule.trim' }],
    invisibleChars: [],
    status: 'proposed',
    operationId: null,
  };
  const cProfile = {
    id: '01CP',
    name: 'افتراضي',
    description: null,
    isDefault: true,
    version: 1,
    updatedAt: '2026-12-01T10:00:00Z',
    rules: [{ id: '01CR', ruleType: 'trim', targets: [], params: {}, enabled: true, order: 1 }],
  };

  beforeEach(async () => {
    await i18n.changeLanguage('ar');
    useActiveWorkspace.getState().setWorkspace({ id: '01WS', name: 'مساحة' });
  });
  afterEach(() => {
    useActiveWorkspace.getState().setWorkspace(null);
    vi.unstubAllGlobals();
  });

  function cleaningServer(extra?: Handler) {
    return server(async (req, url) => {
      const own = await extra?.(req, url);
      if (own) return own;
      const p = url.pathname;
      if (p.endsWith('/cleaning/profiles')) return json({ items: [cProfile] });
      if (p.endsWith('/cleaning/runs')) return json({ items: [run('cleaning')] });
      if (p === '/api/v1/cleaning/runs/01RUN') return json(run('cleaning'));
      if (p.endsWith('/counts')) return json({ byStatus: { proposed: 1, approved: 2 }, byRule: { trim: 1 } });
      if (p.endsWith('/proposals')) return json({ items: [proposal], nextCursor: null });
      return common(url);
    });
  }

  it('shows proposals with visible spaces and sends approve decisions for the selection', async () => {
    const calls = cleaningServer((req, url) =>
      url.pathname.endsWith('/decisions') && req.method === 'POST'
        ? json({ changed: 1, stale: 0, counts: {} })
        : undefined,
    );
    renderWithQuery(<CleaningPage onOpenCell={vi.fn()} />);
    expect(await screen.findByText('··أحمد··علي·')).toBeInTheDocument();
    expect(screen.getByText('أحمد·علي')).toBeInTheDocument();
    expect(
      within(screen.getByRole('list', { name: 'حسب الحالة' })).getByText('معتمد: 2'),
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole('checkbox', { name: 'تحديد اقتراح B3' }));
    await userEvent.click(screen.getByRole('button', { name: 'اعتماد المحدد (1)' }));
    await waitFor(async () => {
      const post = calls.find((c) => c.method === 'POST' && c.url.endsWith('/decisions'));
      expect(post && (await post.clone().json())).toEqual({ approve: ['01PR'] });
    });
    expect(await screen.findByText(/تم تحديث القرارات: 1/)).toBeInTheDocument();
  });

  it('asks before applying when the server reports WARN risks, then resends them acknowledged', async () => {
    let attempts = 0;
    const calls = cleaningServer((req, url) => {
      if (!(url.pathname.endsWith('/apply') && req.method === 'POST')) return undefined;
      attempts += 1;
      if (attempts === 1)
        return json(
          {
            type: 'about:blank',
            title: 'Confirmation required',
            status: 409,
            code: 'CONFIRMATION_REQUIRED',
            messageKey: 'errors.confirmationRequired',
            params: {
              risks: [{ code: 'FORMULA_DEPENDENTS', level: 'warn', reasonKey: 'risk.formulaDependents' }],
            },
          },
          409,
        );
      return json({ operation: { id: '01OP' }, applied: 2, remaining: 0 });
    });
    renderWithQuery(<CleaningPage onOpenCell={vi.fn()} />);
    await userEvent.click(await screen.findByRole('button', { name: 'تطبيق المعتمد (2)' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'تطبيق رغم ذلك' }));
    await waitFor(async () => {
      const posts = calls.filter((c) => c.method === 'POST' && c.url.endsWith('/apply'));
      expect(posts).toHaveLength(2);
      expect(posts[1]?.headers.get('if-match')).toBe('"7"');
      expect((await posts[1]?.clone().json()) as unknown).toMatchObject({
        acknowledgedRisks: ['FORMULA_DEPENDENTS'],
      });
    });
    expect(await screen.findByText(/طُبّقت الاقتراحات: 2/)).toBeInTheDocument();
  });
});
