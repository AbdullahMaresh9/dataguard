import { act, fireEvent, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import '@/api/client';
import i18n from '@/i18n';
import { renderWithQuery } from '@/test/render';

import type { GridAdapterProps, GridBlock } from './adapter';
import type { EditorRow } from './values';
import { WorkbookEditor } from './WorkbookEditor';

// The adapter boundary (ADR-014) lets the feature be tested without AG Grid: the fake renders the
// loaded rows as text and exposes its props so a test can raise grid events.
const grid: { props: unknown } = vi.hoisted(() => ({ props: null }));
vi.mock('./adapter', async () => {
  const React = await import('react');
  function FakeGrid(props: GridAdapterProps<EditorRow>) {
    grid.props = props;
    const [rows, setRows] = React.useState<EditorRow[]>([]);
    const { loadRows, resetKey, revision } = props;
    React.useEffect(() => {
      void loadRows({ sort: [], filters: [] }, 0, 100).then((b: GridBlock<EditorRow>) => {
        setRows(b.rows);
      });
    }, [loadRows, resetKey, revision]);
    return (
      <div data-testid="grid">
        {rows.map((r) => (
          <p key={r.key}>
            {props.columns.map((c) => (
              <span key={c.col} data-classes={props.classes(r, c.col).join(' ')}>
                {props.text(r, c.col)}|
              </span>
            ))}
          </p>
        ))}
      </div>
    );
  }
  return { GridAdapter: FakeGrid, toQuery: () => ({ sort: [], filters: [] }) };
});
const props = () => grid.props as GridAdapterProps<EditorRow>;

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
  recordCount: 2,
  currentVersion: { id: '01V', versionNo: 1, sha256: 'a'.repeat(64) },
  warnings: [],
};
const sheet = {
  id: '01S',
  fileId: '01F',
  index: 0,
  name: 'الطلاب',
  state: 'visible',
  kind: 'worksheet',
  dimension: 'A1:B2',
  maxRow: 2,
  maxCol: 2,
  headerRow: 1,
  dataFirstRow: 2,
  dataLastRow: 2,
  isRtl: true,
  isProtected: false,
  editable: true,
  notEditableReason: null,
  recordCount: 2,
  features: {},
};
const rowsBlock = (amount: string, edited: number[] = []) => ({
  viewId: 'V1',
  worksheetId: '01S',
  start: 0,
  end: 2,
  rowCount: 2,
  rows: [
    {
      recordUid: 'r1',
      row: 1,
      cells: [
        { t: 's', raw: 'الاسم' },
        { t: 's', raw: 'المبلغ' },
      ],
      edited: [],
      originals: [],
    },
    {
      recordUid: 'r2',
      row: 2,
      cells: [
        { t: 's', raw: 'أحمد' },
        { t: 'n', raw: amount },
      ],
      edited,
      originals: edited.length ? [{ col: 2, value: { t: 'n', raw: '10' } }] : [],
    },
  ],
});

const json = (body: unknown, status = 200, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': status >= 400 ? 'application/problem+json' : 'application/json', ...headers },
  });
const problem = (status: number, code: string, messageKey: string, params: Record<string, unknown> = {}) =>
  json({ type: 'about:blank', title: code, status, code, messageKey, params }, status);

interface State {
  amount: string;
  edited: number[];
  pending: number;
  canUndo: boolean;
}

function server(state: State, override?: (req: Request, body: unknown) => Response | undefined) {
  const calls: { method: string; path: string; body: unknown; ifMatch: string | null }[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (req: Request) => {
      const path = new URL(req.url).pathname;
      const text = req.method === 'GET' ? '' : await req.clone().text();
      const body: unknown = text ? JSON.parse(text) : null;
      calls.push({ method: req.method, path, body, ifMatch: req.headers.get('if-match') });
      const custom = override?.(req, body);
      if (custom) return custom;
      const r = (p: string, m = 'GET') => path === `/api/v1${p}` && req.method === m;
      if (r('/files/01F')) return json({ ...file, pendingChanges: state.pending });
      if (r('/workbooks/01F/worksheets')) return json([sheet]);
      if (r('/worksheets/01S'))
        return json({
          ...sheet,
          columns: [
            { index: 1, letter: 'A', header: 'الاسم', hidden: false, nonEmpty: 2 },
            { index: 2, letter: 'B', header: 'المبلغ', hidden: false, nonEmpty: 2 },
          ],
        });
      if (r('/workspaces/01WS')) return json({ id: '01WS', name: 'W', revision: 7 }, 200, { ETag: '"7"' });
      if (r('/workspaces/01WS/history'))
        return json({
          undo: state.canUndo
            ? [
                {
                  operationId: 'op1',
                  type: 'cell_set',
                  fileId: '01F',
                  fileName: 'الطلاب.xlsx',
                  itemCount: 1,
                  createdAt: '',
                  saved: false,
                },
              ]
            : [],
          redo: [],
          canUndo: state.canUndo,
          canRedo: false,
          revision: 7,
        });
      if (r('/worksheets/01S/views', 'POST'))
        return json({ viewId: 'V1', worksheetId: '01S', rowCount: 2, natural: true });
      if (r('/worksheets/01S/views/V1/rows')) return json(rowsBlock(state.amount, state.edited));
      return json({ code: 'NOT_FOUND', messageKey: 'errors.notFound' }, 404);
    }),
  );
  return calls;
}

function renderEditor() {
  return renderWithQuery(<WorkbookEditor fileId="01F" workspaceId="01WS" onClose={() => undefined} />);
}

const r2 = (): EditorRow => ({ key: 'r2', rowNo: 2, data: rowsBlock('10').rows[1] as EditorRow['data'] });

describe('WorkbookEditor', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('ar');
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('loads the sheet through a server view and shows the values', async () => {
    const calls = server({ amount: '10', edited: [], pending: 0, canUndo: false });
    renderEditor();
    expect(await screen.findByText('أحمد|')).toBeInTheDocument();
    expect(screen.getByText('10|')).toBeInTheDocument();
    expect(calls.some((c) => c.method === 'POST' && c.path === '/api/v1/worksheets/01S/views')).toBe(true);
    expect(props().columns.map((c) => c.title)).toEqual(['A · الاسم', 'B · المبلغ']);
    expect(screen.getByRole('button', { name: 'حفظ' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'تراجع' })).toBeDisabled();
  });

  it('turns an edit into a cell_set operation and asks before acknowledging WARN risks', async () => {
    const state = { amount: '10', edited: [] as number[], pending: 0, canUndo: false };
    let attempts = 0;
    const calls = server(state, (req) => {
      if (new URL(req.url).pathname === '/api/v1/operations') {
        attempts += 1;
        if (attempts === 1)
          return problem(409, 'CONFIRMATION_REQUIRED', 'errors.confirmationRequired', {
            risks: [
              {
                code: 'DATA_VALIDATION_UNCHECKED',
                level: 'WARN',
                reasonKey: 'risk.edit.dataValidationUnchecked',
              },
            ],
          });
        Object.assign(state, { amount: '25', edited: [2], pending: 1, canUndo: true });
        return json({ id: 'op1', revision: 8, itemCount: 1 });
      }
      return undefined;
    });
    renderEditor();
    await screen.findByText('10|');
    act(() => {
      props().onEdit({ index: 1, col: 2, row: r2() }, '25');
    });
    expect(
      await screen.findByText('قاعدة التحقق من البيانات لا تُطبَّق على القيمة الجديدة'),
    ).toBeInTheDocument();
    const first = calls.find((c) => c.path === '/api/v1/operations');
    expect(first?.body).toMatchObject({
      type: 'cell_set',
      workspaceId: '01WS',
      items: [{ recordUid: 'r2', col: 2, newValue: { t: 'n', raw: '25' } }],
      acknowledgedRisks: [],
    });
    expect(first?.ifMatch).toBe('"7"');
    await userEvent.click(screen.getByRole('button', { name: 'تطبيق رغم ذلك' }));
    await waitFor(() => {
      expect(screen.getByText('25|')).toBeInTheDocument();
    });
    const second = calls.filter((c) => c.path === '/api/v1/operations')[1];
    expect(second?.body).toMatchObject({ acknowledgedRisks: ['DATA_VALIDATION_UNCHECKED'] });
    expect(screen.getByText('تعديلات غير محفوظة: 1')).toBeInTheDocument();
    expect(screen.getByText('25|').getAttribute('data-classes')).toContain('dg-edited');
    // show-original mode displays the imported value for edited cells
    await userEvent.click(screen.getByLabelText('إظهار القيم الأصلية'));
    expect(screen.getByText('10|')).toBeInTheDocument();
  });

  it('a stale revision (412) changes nothing and reloads the current values (test N)', async () => {
    const state = { amount: '10', edited: [] as number[], pending: 0, canUndo: false };
    const calls = server(state, (req) => {
      if (new URL(req.url).pathname === '/api/v1/operations') {
        state.amount = '77'; // someone else's change landed first
        return problem(412, 'CONCURRENCY_CONFLICT', 'errors.concurrency', { currentRevision: 8 });
      }
      return undefined;
    });
    renderEditor();
    await screen.findByText('10|');
    act(() => {
      props().onEdit({ index: 1, col: 2, row: r2() }, '25');
    });
    expect(
      await screen.findByText('تغيّرت البيانات منذ آخر تحميل. حدّث الصفحة ثم أعد المحاولة.'),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText('77|')).toBeInTheDocument();
    });
    expect(screen.queryByText('25|')).not.toBeInTheDocument();
    expect(calls.filter((c) => c.path === '/api/v1/operations')).toHaveLength(1);
  });

  it('cancelling the risk dialog changes nothing', async () => {
    const calls = server({ amount: '10', edited: [], pending: 0, canUndo: false }, (req) =>
      new URL(req.url).pathname === '/api/v1/operations'
        ? problem(409, 'CONFIRMATION_REQUIRED', 'errors.confirmationRequired', {
            risks: [
              { code: 'FORMULA_OVERWRITTEN', level: 'WARN', reasonKey: 'risk.edit.formulaOverwritten' },
            ],
          })
        : undefined,
    );
    renderEditor();
    await screen.findByText('10|');
    act(() => {
      props().onEdit({ index: 1, col: 2, row: r2() }, '99');
    });
    await userEvent.click(await screen.findByRole('button', { name: 'إلغاء' }));
    expect(await screen.findByText('أُلغي التعديل؛ لم يتغير شيء.')).toBeInTheDocument();
    expect(calls.filter((c) => c.path === '/api/v1/operations')).toHaveLength(1);
  });

  it('undo sends If-Match and reports a compensating undo', async () => {
    const state = { amount: '25', edited: [2], pending: 0, canUndo: true };
    const calls = server(state, (req) => {
      if (new URL(req.url).pathname === '/api/v1/transactions/undo') {
        Object.assign(state, { amount: '10', edited: [], pending: 1, canUndo: false });
        return json({ operationId: 'op1', direction: 'undo', mode: 'compensation', cells: 1, revision: 8 });
      }
      return undefined;
    });
    renderEditor();
    await screen.findByText('25|');
    await userEvent.click(await screen.findByRole('button', { name: 'تراجع' }));
    expect(
      await screen.findByText('تم التراجع كتغيير جديد غير محفوظ (الخلايا: 1)؛ احفظ لكتابته في الملف.'),
    ).toBeInTheDocument();
    const undo = calls.find((c) => c.path === '/api/v1/transactions/undo');
    expect(undo?.body).toEqual({ workspaceId: '01WS' });
    expect(undo?.ifMatch).toBe('"7"');
    await waitFor(() => {
      expect(screen.getByText('10|')).toBeInTheDocument();
    });
  });

  it('Ctrl+Z inside the grid undoes; nothing to undo shows the server message', async () => {
    server({ amount: '10', edited: [], pending: 0, canUndo: false }, (req) =>
      new URL(req.url).pathname === '/api/v1/transactions/undo'
        ? problem(409, 'NOTHING_TO_UNDO', 'errors.history.empty')
        : undefined,
    );
    renderEditor();
    await screen.findByText('10|');
    let handled = false;
    act(() => {
      handled = props().onKey({ index: 1, col: 2, row: r2() }, { key: 'z', ctrl: true, shift: false });
    });
    expect(handled).toBe(true);
    expect(await screen.findByText('لا يوجد ما يمكن التراجع عنه أو إعادته.')).toBeInTheDocument();
  });

  it('saves through a job and reports the result', async () => {
    const state = { amount: '25', edited: [2], pending: 1, canUndo: true };
    let polls = 0;
    const calls = server(state, (req) => {
      const path = new URL(req.url).pathname;
      if (path === '/api/v1/files/01F/save') return json({ jobId: 'J1', saveId: 'S1' }, 202);
      if (path === '/api/v1/jobs/J1') {
        polls += 1;
        if (polls < 2)
          return json({
            id: 'J1',
            status: 'running',
            stageKey: 'save.writing',
            progress: 0.3,
            kind: 'files.save',
          });
        state.pending = 0;
        return json({ id: 'J1', status: 'succeeded', stageKey: null, progress: 1, kind: 'files.save' });
      }
      return undefined;
    });
    renderEditor();
    const save = await screen.findByRole('button', { name: 'حفظ' });
    await waitFor(() => {
      expect(save).toBeEnabled();
    });
    await userEvent.click(save);
    expect(
      await screen.findByText(
        'تم الحفظ: أصبح إصدار جديد متحقق منه من الملف هو النشط.',
        {},
        { timeout: 4000 },
      ),
    ).toBeInTheDocument();
    expect(calls.some((c) => c.method === 'POST' && c.path === '/api/v1/files/01F/save')).toBe(true);
  });

  it('restore original previews the loss and posts a confirmed request', async () => {
    const calls = server({ amount: '25', edited: [2], pending: 1, canUndo: true }, (req) => {
      const path = new URL(req.url).pathname;
      if (path === '/api/v1/files/01F/restore-original' && req.method === 'GET')
        return json({ editedCells: 3, pendingChanges: 1, versionNo: 2 });
      if (path === '/api/v1/files/01F/restore-original') return json({ jobId: 'J2', saveId: 'S2' }, 202);
      if (path === '/api/v1/jobs/J2')
        return json({
          id: 'J2',
          status: 'succeeded',
          stageKey: null,
          progress: 1,
          kind: 'files.restore_original',
        });
      return undefined;
    });
    renderEditor();
    await userEvent.click(await screen.findByRole('button', { name: 'استعادة النسخة الأصلية' }));
    expect(await screen.findByText('الخلايا المعدلة التي ستُفقد: 3')).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('السبب (اختياري)'), 'بداية جديدة');
    await userEvent.click(screen.getByRole('button', { name: 'استعادة الأصل' }));
    expect(await screen.findByText('تمت استعادة الملف الأصلي.')).toBeInTheDocument();
    const post = calls.find((c) => c.method === 'POST' && c.path === '/api/v1/files/01F/restore-original');
    expect(post?.body).toEqual({ confirm: true, reason: 'بداية جديدة' });
    expect(post?.ifMatch).toBe('"7"');
  });

  it('deletes a whole row from the context menu after a preview, then offers undo', async () => {
    let applied = false;
    const calls = server({ amount: '10', edited: [], pending: 0, canUndo: false }, (req) => {
      const path = new URL(req.url).pathname;
      if (path === '/api/v1/files/01F/structure/preview')
        return json({
          fileId: '01F',
          worksheetId: '01S',
          sheet: 'الطلاب',
          axis: 'row',
          indexes: [2],
          blockers: [],
          warnings: [
            {
              code: 'STRUCT_VALUES_REMOVED',
              messageKey: 'risk.structure.structValuesRemoved',
              params: { count: 2 },
            },
          ],
          adjustments: { rowsRemoved: 1, mergeShifted: 1 },
          removed: {
            nonEmptyCells: 2,
            records: 1,
            headers: [],
            samples: [{ index: 2, values: ['أحمد', '10'] }],
          },
          canApply: true,
        });
      if (path === '/api/v1/files/01F/structure/delete') {
        applied = true;
        return json({ jobId: 'J3', saveId: 'S3' }, 202);
      }
      if (path === '/api/v1/jobs/J3')
        return json({
          id: 'J3',
          status: 'succeeded',
          stageKey: null,
          progress: 1,
          kind: 'files.structure_delete',
        });
      if (path === '/api/v1/files/01F/structure/last')
        return json(
          applied
            ? {
                id: 'E1',
                fileId: '01F',
                worksheetId: '01S',
                axis: 'row',
                indexes: [2],
                status: 'applied',
                createdAt: '',
                undoable: true,
              }
            : null,
        );
      return undefined;
    });
    renderEditor();
    expect(await screen.findByText('أحمد|')).toBeInTheDocument();
    act(() => {
      props().onContextMenu({ index: 1, col: 2, row: r2() });
    });
    fireEvent.contextMenu(screen.getByTestId('grid'));
    await userEvent.click(await screen.findByRole('menuitem', { name: 'حذف الصف كاملاً' }));
    expect(await screen.findByText('ستُحذف 2 خلية غير فارغة.')).toBeInTheDocument();
    expect(screen.getByText('أحمد | 10')).toBeInTheDocument();
    const preview = calls.find((c) => c.path === '/api/v1/files/01F/structure/preview');
    expect(preview?.body).toEqual({ worksheetId: '01S', axis: 'row', indexes: [2] });
    await userEvent.click(screen.getByRole('button', { name: 'حذف الصف' }));
    expect(await screen.findByText('تم الحذف وحُفظ إصدار جديد متحقق منه.')).toBeInTheDocument();
    const post = calls.find((c) => c.method === 'POST' && c.path === '/api/v1/files/01F/structure/delete');
    expect(post?.body).toEqual({ worksheetId: '01S', axis: 'row', indexes: [2], confirm: true });
    expect(post?.ifMatch).toBe('"7"');
    expect(await screen.findByRole('button', { name: 'تراجع عن الحذف' })).toBeEnabled();
  });

  it('a blocked deletion explains why and cannot be confirmed', async () => {
    server({ amount: '10', edited: [], pending: 0, canUndo: false }, (req) => {
      const path = new URL(req.url).pathname;
      if (path === '/api/v1/files/01F/structure/preview')
        return json({
          fileId: '01F',
          worksheetId: '01S',
          sheet: 'الطلاب',
          axis: 'col',
          indexes: [2],
          blockers: [{ code: 'STRUCT_TABLE', messageKey: 'risk.structure.structTable', params: {} }],
          warnings: [],
          adjustments: {},
          removed: { nonEmptyCells: 2, records: 0, headers: ['المبلغ'], samples: [] },
          canApply: false,
        });
      return undefined;
    });
    renderEditor();
    expect(await screen.findByText('أحمد|')).toBeInTheDocument();
    act(() => {
      props().onContextMenu({ index: 1, col: 2, row: r2() });
    });
    fireEvent.contextMenu(screen.getByTestId('grid'));
    await userEvent.click(await screen.findByRole('menuitem', { name: 'حذف العمود كاملاً' }));
    expect(await screen.findByText('لا يمكن الحذف بأمان')).toBeInTheDocument();
    expect(screen.getByText('الورقة تحتوي جداول Excel منسّقة؛ لا يمكن إزاحتها بأمان.')).toBeInTheDocument();
    expect(screen.getByText(/العمود B · المبلغ/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'حذف العمود' })).toBeDisabled();
  });
});
