import {
  ChevronDown,
  ChevronUp,
  Columns3,
  Copy,
  Eraser,
  Hash,
  Pencil,
  Redo2,
  Rows3,
  Search,
  Undo2,
} from 'lucide-react';
import { useCallback, useEffect, useMemo, useRef, useState, type SyntheticEvent } from 'react';
import { useTranslation } from 'react-i18next';

import { isProblem, type SearchHitDto, type SourceFileDto, type WorksheetDto } from '@/api/client';
import { Button } from '@/components/ui/button';
import {
  ContextMenu,
  ContextMenuContent,
  ContextMenuItem,
  ContextMenuSeparator,
  ContextMenuTrigger,
} from '@/components/ui/context-menu';
import { Input } from '@/components/ui/input';
import { useWorksheetDetail } from '@/features/files/useFiles';
import { CellDetail } from '@/features/inspector/WorkbookInspector';
import { columnLetter, isLtrValue } from '@/features/inspector/cellText';
import { problemText, ProblemMessage } from '@/features/workspaces/ProblemMessage';

import { GridAdapter, type GridCell, type GridColumn, type GridHandle, type GridKeyEvent } from './adapter';
import { RiskConfirmDialog, type PendingEdit } from './RiskConfirmDialog';
import type { StructureTarget } from './StructureDeleteDialog';
import { createRowLoader, locate, search, useEditCell, type ViewState } from './useEditor';
import { useGridLabels } from './useGridLabels';
import {
  cellRef,
  displayText,
  editText,
  inferValue,
  parseRef,
  valueAt,
  type DisplayMode,
  type EditorRow,
  type FileFormat,
} from './values';

const MAX_COLUMNS = 1000;

/** 127.0.0.1 is a secure context, so the async Clipboard API is available. */
async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

interface SearchState {
  q: string;
  hits: SearchHitDto[];
  pos: number;
  nextAfterRow: number | null;
}

export function SheetEditor({
  sheet,
  file,
  workspaceId,
  revision,
  onChanged,
  onHistoryStep,
  onDeleteStructure,
  initialRef,
}: {
  sheet: WorksheetDto;
  file: SourceFileDto;
  workspaceId: string;
  revision: number;
  onChanged: () => void;
  onHistoryStep: (direction: 'undo' | 'redo') => void;
  /** Delete the whole row / column of the right-clicked cell (preview + confirmation upstream). */
  onDeleteStructure?: (target: StructureTarget) => void;
  /** Cell to move to once the first rows are loaded (e.g. "C5" from an issue). */
  initialRef?: string;
}) {
  const { t } = useTranslation();
  const labels = useGridLabels();
  const grid = useRef<GridHandle>(null);
  const detail = useWorksheetDetail(sheet.id);
  const format: FileFormat = file.format;
  const editable = sheet.editable && format !== 'xls';

  const [mode, setMode] = useState<DisplayMode>({ formulas: false, original: false });
  const [editedOnly, setEditedOnly] = useState(false);
  const [view, setView] = useState<ViewState | null>(null);
  const [rowCount, setRowCount] = useState<number | null>(null);
  const [focused, setFocused] = useState<GridCell<EditorRow> | null>(null);
  const [menuCell, setMenuCell] = useState<GridCell<EditorRow> | null>(null);
  const [status, setStatus] = useState<string>('');
  const [loadError, setLoadError] = useState<unknown>(null);
  const [pending, setPending] = useState<PendingEdit | null>(null);
  const [gotoText, setGotoText] = useState('');
  const [searchText, setSearchText] = useState('');
  const [found, setFound] = useState<SearchState | null>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  const gotoInput = useRef<HTMLInputElement>(null);
  const edit = useEditCell(workspaceId, file.id);

  const columns = useMemo<GridColumn[]>(() => {
    const headers = new Map((detail.data?.columns ?? []).map((c) => [c.index, c.header ?? undefined]));
    const width = Math.min(Math.max(sheet.maxCol, 1), MAX_COLUMNS);
    return Array.from({ length: width }, (_, i) => {
      const col = i + 1;
      const header = headers.get(col);
      const letter = columnLetter(col);
      return {
        col,
        title: header ? `${letter} · ${header}` : letter,
        tooltip: header,
        editable,
      };
    });
  }, [detail.data, sheet.maxCol, editable]);

  const resetKey = `${sheet.id}|${String(editedOnly)}`;
  const loadRows = useMemo(
    () =>
      createRowLoader(sheet.id, editedOnly, (v) => {
        setView(v);
      }),
    // A new loader per reset key; resetKey already encodes sheet and editedOnly.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [resetKey],
  );

  const renderKey = `${String(mode.formulas)}|${String(mode.original)}`;
  const text = useCallback(
    (row: EditorRow, col: number) => displayText(valueAt(row, col, mode), mode, t),
    [mode, t],
  );
  const editValue = useCallback((row: EditorRow, col: number) => editText(row.data.cells[col - 1], t), [t]);
  const classes = useCallback(
    (row: EditorRow, col: number) => {
      const out: string[] = [];
      const cell = valueAt(row, col, mode);
      if (row.data.edited?.includes(col)) out.push(mode.original ? 'dg-original' : 'dg-edited');
      if (cell?.t === 'f' && cell.stale && !mode.original) out.push('dg-stale');
      if (cell?.t === 'f' && mode.formulas) out.push('dg-formula');
      if (sheet.headerRow && row.rowNo === sheet.headerRow) out.push('dg-header-row');
      return out;
    },
    [mode, sheet.headerRow],
  );
  const isLtr = useCallback((row: EditorRow, col: number) => isLtrValue(valueAt(row, col, mode)), [mode]);

  // ------------------------------------------------------------------ edits
  const submit = useCallback(
    (input: PendingEdit) => {
      edit.mutate(
        { recordUid: input.recordUid, col: input.col, value: input.value, acknowledged: input.acknowledged },
        {
          onSuccess: () => {
            setPending(null);
            setStatus(t('editor.status.edited', { ref: input.ref }));
            onChanged();
          },
          onError: (error) => {
            if (isProblem(error) && error.code === 'CONFIRMATION_REQUIRED' && !input.acknowledged) {
              const risks = (error.params?.risks ?? []) as PendingEdit['risks'];
              setPending({ ...input, risks });
              return;
            }
            setPending(null);
            setStatus(problemText(error, t));
            // Another change won the race (412): reload so the grid shows the current values (test N).
            if (isProblem(error) && error.code === 'CONCURRENCY_CONFLICT') onChanged();
          },
        },
      );
    },
    [edit, onChanged, t],
  );

  const requestEdit = useCallback(
    (cell: GridCell<EditorRow>, newText: string) => {
      if (!cell.row || !editable) return;
      const current = cell.row.data.cells[cell.col - 1];
      if (newText === editText(current, t)) return;
      const value = inferValue(newText, current, format);
      submit({
        recordUid: cell.row.key,
        col: cell.col,
        ref: cellRef(cell.row.rowNo, cell.col),
        value,
        risks: [],
      });
    },
    [editable, format, submit, t],
  );

  const copyCell = useCallback(
    (cell: GridCell<EditorRow> | null) => {
      if (!cell?.row) return;
      const ref = cellRef(cell.row.rowNo, cell.col);
      void copyText(text(cell.row, cell.col)).then((ok) => {
        setStatus(ok ? t('editor.status.copied', { ref }) : t('editor.status.copyFailed'));
      });
    },
    [text, t],
  );

  const onKey = useCallback(
    (cell: GridCell<EditorRow>, key: GridKeyEvent) => {
      const k = key.key.toLowerCase();
      if (key.ctrl && k === 'c') {
        copyCell(cell);
        return true;
      }
      if (key.ctrl && (k === 'y' || (k === 'z' && key.shift))) {
        onHistoryStep('redo');
        return true;
      }
      if (key.ctrl && k === 'z') {
        onHistoryStep('undo');
        return true;
      }
      if (key.ctrl && k === 'f') {
        searchInput.current?.focus();
        return true;
      }
      if (key.ctrl && k === 'g') {
        gotoInput.current?.focus();
        return true;
      }
      if (key.key === 'Delete' && editable) {
        requestEdit(cell, '');
        return true;
      }
      return false;
    },
    [copyCell, onHistoryStep, editable, requestEdit],
  );

  // ------------------------------------------------------------------ navigation
  const goToRef = useCallback(
    async (ref: string, announce = false): Promise<boolean> => {
      try {
        const where = await locate(sheet.id, ref, view?.viewId ?? null);
        if (where.viewIndex == null) {
          setStatus(t('editor.status.outsideView', { ref: where.ref }));
          return false;
        }
        grid.current?.goTo(where.viewIndex, where.col);
        if (announce) setStatus(t('editor.status.at', { ref: where.ref }));
        return true;
      } catch (error) {
        setStatus(problemText(error, t));
        return false;
      }
    },
    [sheet.id, view, t],
  );

  // Issue / proposal navigation: go to the cell once the grid has its first block (and a view).
  const initialDone = useRef(false);
  useEffect(() => {
    if (!initialRef || initialDone.current || view === null) return;
    initialDone.current = true;
    void goToRef(initialRef, true);
  }, [initialRef, view, goToRef]);

  const onGoto = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const parsed = parseRef(gotoText);
    if (!parsed) {
      setStatus(t('editor.goto.invalid'));
      return;
    }
    void goToRef(cellRef(parsed.row, parsed.col), true);
  };

  const showHit = useCallback(
    async (state: SearchState, pos: number) => {
      const hit = state.hits[pos];
      if (!hit) return;
      setFound({ ...state, pos });
      if (await goToRef(hit.ref)) {
        setStatus(t('editor.search.position', { pos: pos + 1, total: state.hits.length, ref: hit.ref }));
      }
    },
    [goToRef, t],
  );

  const onSearch = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const q = searchText.trim();
    if (!q) return;
    search(sheet.id, q, 0)
      .then((page) => {
        const state = { q, hits: page.items, pos: 0, nextAfterRow: page.nextAfterRow ?? null };
        if (page.items.length === 0) {
          setFound(null);
          setStatus(t('editor.search.none', { q }));
          return;
        }
        void showHit(state, 0);
      })
      .catch((error: unknown) => {
        setStatus(problemText(error, t));
      });
  };

  const stepHit = async (delta: 1 | -1) => {
    if (!found) return;
    let state = found;
    let pos = state.pos + delta;
    if (pos >= state.hits.length && state.nextAfterRow != null) {
      const page = await search(sheet.id, state.q, state.nextAfterRow);
      state = { ...state, hits: [...state.hits, ...page.items], nextAfterRow: page.nextAfterRow ?? null };
    }
    if (pos >= state.hits.length) pos = 0;
    if (pos < 0) pos = state.hits.length - 1;
    await showHit(state, pos);
  };

  const target = menuCell ?? focused;
  const focusedRef = focused?.row ? cellRef(focused.row.rowNo, focused.col) : null;
  const targetEdited = target?.row?.data.edited?.includes(target.col) ?? false;
  const canDeleteStructure = editable && sheet.kind !== 'chartsheet';
  const headerOf = (col: number) => detail.data?.columns.find((c) => c.index === col)?.header ?? null;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end gap-3">
        <form onSubmit={onGoto} className="flex items-end gap-1">
          <label className="grid gap-1 text-xs">
            <span>{t('editor.goto.label')}</span>
            <Input
              ref={gotoInput}
              className="h-8 w-24 font-mono"
              dir="ltr"
              placeholder="A1"
              value={gotoText}
              onChange={(e) => {
                setGotoText(e.target.value);
              }}
            />
          </label>
          <Button type="submit" size="sm" variant="outline">
            <Hash aria-hidden />
            {t('editor.goto.submit')}
          </Button>
        </form>
        <form
          onSubmit={onSearch}
          className="flex items-end gap-1"
          role="search"
          aria-label={t('editor.search.label')}
        >
          <label className="grid gap-1 text-xs">
            <span>{t('editor.search.label')}</span>
            <Input
              ref={searchInput}
              className="h-8 w-52"
              dir="auto"
              value={searchText}
              onChange={(e) => {
                setSearchText(e.target.value);
              }}
            />
          </label>
          <Button type="submit" size="sm" variant="outline">
            <Search aria-hidden />
            {t('editor.search.submit')}
          </Button>
          <Button
            type="button"
            size="icon-sm"
            variant="ghost"
            disabled={!found}
            aria-label={t('editor.search.prev')}
            onClick={() => void stepHit(-1)}
          >
            <ChevronUp aria-hidden />
          </Button>
          <Button
            type="button"
            size="icon-sm"
            variant="ghost"
            disabled={!found}
            aria-label={t('editor.search.next')}
            onClick={() => void stepHit(1)}
          >
            <ChevronDown aria-hidden />
          </Button>
        </form>
        <fieldset className="flex flex-wrap items-center gap-3 text-sm">
          <legend className="sr-only">{t('editor.display.label')}</legend>
          <label className="flex items-center gap-1">
            <input
              type="checkbox"
              checked={mode.formulas}
              onChange={(e) => {
                setMode({ ...mode, formulas: e.target.checked });
              }}
            />
            {t('editor.display.formulas')}
          </label>
          <label className="flex items-center gap-1">
            <input
              type="checkbox"
              checked={mode.original}
              onChange={(e) => {
                setMode({ ...mode, original: e.target.checked });
              }}
            />
            {t('editor.display.original')}
          </label>
          <label className="flex items-center gap-1">
            <input
              type="checkbox"
              checked={editedOnly}
              onChange={(e) => {
                setEditedOnly(e.target.checked);
              }}
            />
            {t('editor.display.editedOnly')}
          </label>
        </fieldset>
      </div>

      <p className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
        {rowCount !== null && <span>{t('editor.rowCount', { count: rowCount })}</span>}
        <span>
          <span className="dg-legend dg-edited" aria-hidden /> {t('editor.legend.edited')}
        </span>
        <span>
          <span className="dg-legend dg-stale-mark" aria-hidden>
            ⟳
          </span>{' '}
          {t('editor.legend.stale')}
        </span>
        {!editable && <span className="font-medium text-foreground">{t('editor.readOnly')}</span>}
        <span>{t('editor.keys')}</span>
      </p>

      <ProblemMessage error={loadError} />

      <ContextMenu
        onOpenChange={(open) => {
          if (!open) setMenuCell(null);
        }}
      >
        <ContextMenuTrigger asChild>
          <div className="h-[62vh] min-h-[420px] rounded-md border" dir={sheet.isRtl ? 'rtl' : 'ltr'}>
            <GridAdapter<EditorRow>
              ref={grid}
              columns={columns}
              rtl={sheet.isRtl}
              resetKey={resetKey}
              revision={revision}
              renderKey={renderKey}
              loadRows={loadRows}
              text={text}
              editValue={editValue}
              classes={classes}
              isLtr={isLtr}
              onEdit={requestEdit}
              onFocus={setFocused}
              onKey={onKey}
              onContextMenu={setMenuCell}
              onLoadError={setLoadError}
              onRowCount={(n) => {
                setLoadError(null);
                setRowCount(n);
              }}
              labels={labels}
              rowHeaderTitle={t('editor.rowHeader')}
              ariaLabel={t('editor.gridLabel', { name: sheet.name })}
            />
          </div>
        </ContextMenuTrigger>
        <ContextMenuContent>
          <ContextMenuItem
            disabled={!target?.row}
            onSelect={() => {
              copyCell(target);
            }}
          >
            <Copy aria-hidden />
            {t('editor.menu.copy')}
          </ContextMenuItem>
          <ContextMenuItem
            disabled={!target?.row}
            onSelect={() => {
              if (target?.row) void copyText(cellRef(target.row.rowNo, target.col));
            }}
          >
            <Hash aria-hidden />
            {t('editor.menu.copyRef')}
          </ContextMenuItem>
          <ContextMenuSeparator />
          <ContextMenuItem
            disabled={!editable || !target?.row}
            onSelect={() => {
              if (target) grid.current?.edit(target.index, target.col);
            }}
          >
            <Pencil aria-hidden />
            {t('editor.menu.edit')}
          </ContextMenuItem>
          <ContextMenuItem
            disabled={!editable || !target?.row}
            onSelect={() => {
              if (target) requestEdit(target, '');
            }}
          >
            <Eraser aria-hidden />
            {t('editor.menu.clear')}
          </ContextMenuItem>
          {onDeleteStructure && (
            <>
              <ContextMenuSeparator />
              <ContextMenuItem
                variant="destructive"
                disabled={!canDeleteStructure || !target?.row}
                onSelect={() => {
                  if (target?.row)
                    onDeleteStructure({ worksheetId: sheet.id, axis: 'row', indexes: [target.row.rowNo] });
                }}
              >
                <Rows3 aria-hidden />
                {t('editor.menu.deleteRow')}
              </ContextMenuItem>
              <ContextMenuItem
                variant="destructive"
                disabled={!canDeleteStructure || !target}
                onSelect={() => {
                  if (target)
                    onDeleteStructure({
                      worksheetId: sheet.id,
                      axis: 'col',
                      indexes: [target.col],
                      header: headerOf(target.col),
                    });
                }}
              >
                <Columns3 aria-hidden />
                {t('editor.menu.deleteCol')}
              </ContextMenuItem>
            </>
          )}
          <ContextMenuSeparator />
          <ContextMenuItem
            onSelect={() => {
              onHistoryStep('undo');
            }}
          >
            <Undo2 aria-hidden />
            {t('editor.undo')}
          </ContextMenuItem>
          <ContextMenuItem
            onSelect={() => {
              onHistoryStep('redo');
            }}
          >
            <Redo2 aria-hidden />
            {t('editor.redo')}
          </ContextMenuItem>
          {targetEdited && (
            <>
              <ContextMenuSeparator />
              <ContextMenuItem
                onSelect={() => {
                  setMode({ ...mode, original: !mode.original });
                }}
              >
                {mode.original ? t('editor.menu.showCurrent') : t('editor.menu.showOriginal')}
              </ContextMenuItem>
            </>
          )}
        </ContextMenuContent>
      </ContextMenu>

      <p role="status" aria-live="polite" className="min-h-5 text-sm">
        {edit.isPending ? t('editor.status.saving') : status}
      </p>

      {focusedRef && (
        <CellDetail
          key={`${focusedRef}-${String(revision)}`}
          worksheetId={sheet.id}
          cellRef={focusedRef}
          headingLevel={2}
        />
      )}

      <RiskConfirmDialog
        pending={pending}
        busy={edit.isPending}
        onConfirm={(p) => {
          submit({ ...p, acknowledged: [...new Set(p.risks.map((r) => r.code))] });
        }}
        onCancel={() => {
          setPending(null);
          setStatus(t('editor.status.cancelled'));
        }}
      />
    </div>
  );
}
