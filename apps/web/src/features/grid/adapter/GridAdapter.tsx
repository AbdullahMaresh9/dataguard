/**
 * GridAdapter (ADR-014): the only module that touches AG Grid. Features talk to a small,
 * library-neutral contract (columns, a block loader, text/class callbacks, edit/focus/key events),
 * so the grid library can be replaced without changing them.
 *
 * Data model: AG Grid Community's Infinite Row Model. Sorting and filtering are not done in the
 * browser: the column sort/filter state is turned into a GridQuery and handed to `loadRows`, which
 * asks the server for a view snapshot. Only the blocks around the viewport are in memory, and AG
 * Grid renders only the visible rows/columns (DOM size is constant at 500k rows; Phase 4 spike).
 *
 * Edits never change grid data directly (`readOnlyEdit`): the new text goes to `onEdit`, the
 * feature turns it into a server Operation, and then bumps `revision` to reload the blocks.
 */
import {
  CellStyleModule,
  ColumnApiModule,
  InfiniteRowModelModule,
  LocaleModule,
  ModuleRegistry,
  RenderApiModule,
  RowApiModule,
  ScrollApiModule,
  TextEditorModule,
  TextFilterModule,
  TooltipModule,
  ValidationModule,
  themeQuartz,
  type CellClassParams,
  type CellContextMenuEvent,
  type CellEditRequestEvent,
  type CellFocusedEvent,
  type ColDef,
  type GridApi,
  type GridReadyEvent,
  type IDatasource,
  type IGetRowsParams,
  type IFilterOptionDef,
  type SuppressKeyboardEventParams,
  type TextFilterModel,
  type ValueFormatterParams,
  type ValueGetterParams,
} from 'ag-grid-community';
import { AgGridReact } from 'ag-grid-react';
import { forwardRef, useCallback, useEffect, useImperativeHandle, useMemo, useRef, useState } from 'react';

ModuleRegistry.registerModules([
  InfiniteRowModelModule,
  TextEditorModule,
  TextFilterModule,
  CellStyleModule,
  ColumnApiModule,
  RowApiModule,
  RenderApiModule,
  ScrollApiModule,
  TooltipModule,
  LocaleModule,
  ...(import.meta.env.DEV ? [ValidationModule] : []),
]);

// ------------------------------------------------------------------ contract
export type GridFilterOp =
  | 'contains'
  | 'notContains'
  | 'equals'
  | 'notEqual'
  | 'startsWith'
  | 'endsWith'
  | 'blank'
  | 'notBlank'
  | 'gt'
  | 'gte'
  | 'lt'
  | 'lte';

export interface GridQuery {
  sort: { col: number; desc: boolean }[];
  filters: { col: number; op: GridFilterOp; value: string }[];
}

export interface GridColumn {
  col: number; // 1-based sheet column
  title: string;
  tooltip?: string;
  editable: boolean;
}

export interface GridRowData {
  key: string;
  rowNo: number; // Excel row number
}

export interface GridBlock<R> {
  rows: R[];
  rowCount: number;
}

export interface GridCell<R> {
  index: number; // position in the current view
  col: number;
  row: R | null;
}

export interface GridKeyEvent {
  key: string;
  ctrl: boolean;
  shift: boolean;
}

export interface GridHandle {
  goTo: (index: number, col: number) => void;
  edit: (index: number, col: number) => void;
  focus: () => void;
}

export interface GridAdapterProps<R extends GridRowData> {
  columns: GridColumn[];
  rtl: boolean;
  /** Changing it purges every cached block and reloads from row 0 (view parameters changed). */
  resetKey: string;
  /** Changing it reloads the cached blocks in place (data changed: edit, undo, save). */
  revision: number;
  /** Changing it re-renders visible cells without reloading (display mode changed). */
  renderKey: string;
  loadRows: (query: GridQuery, start: number, end: number) => Promise<GridBlock<R>>;
  /** Display text of a cell. */
  text: (row: R, col: number) => string;
  /** Text the cell editor starts with. */
  editValue: (row: R, col: number) => string;
  classes: (row: R, col: number) => string[];
  isLtr: (row: R, col: number) => boolean;
  onEdit: (cell: GridCell<R>, text: string) => void;
  onFocus: (cell: GridCell<R> | null) => void;
  /** Return true when the key was handled (the grid then ignores it). Not called while editing. */
  onKey: (cell: GridCell<R>, key: GridKeyEvent) => boolean;
  onContextMenu: (cell: GridCell<R>) => void;
  onLoadError: (error: unknown) => void;
  onRowCount: (rowCount: number) => void;
  labels: Record<string, string>;
  rowHeaderTitle: string;
  ariaLabel: string;
}

// ------------------------------------------------------------------ helpers
const BLOCK = 100;
const ROW_HEADER = '__row';
const colId = (col: number) => `c${String(col)}`;
const colOf = (id: string | undefined | null): number | null =>
  id && id.startsWith('c') ? Number(id.slice(1)) || null : null;

const TEXT_OPS: GridFilterOp[] = [
  'contains',
  'notContains',
  'equals',
  'notEqual',
  'startsWith',
  'endsWith',
  'blank',
  'notBlank',
];
const NUMBER_OPS: GridFilterOp[] = ['gt', 'gte', 'lt', 'lte'];
const ALL_OPS = new Set<string>([...TEXT_OPS, ...NUMBER_OPS]);

/** AG Grid sort/filter state → library-neutral query. */
export function toQuery(params: Pick<IGetRowsParams, 'sortModel' | 'filterModel'>): GridQuery {
  const sort = params.sortModel.flatMap((s) => {
    const col = colOf(s.colId);
    return col ? [{ col, desc: s.sort === 'desc' }] : [];
  });
  const filters: GridQuery['filters'] = [];
  const model = (params.filterModel ?? {}) as Record<string, TextFilterModel | undefined>;
  for (const [id, f] of Object.entries(model)) {
    const col = colOf(id);
    if (!col || !f?.type || !ALL_OPS.has(f.type)) continue;
    filters.push({ col, op: f.type as GridFilterOp, value: f.filter ?? '' });
  }
  filters.sort((a, b) => a.col - b.col);
  return { sort, filters };
}

function useLatest<T>(value: T) {
  const ref = useRef(value);
  useEffect(() => {
    ref.current = value;
  });
  return ref;
}

// ------------------------------------------------------------------ component
function GridAdapterInner<R extends GridRowData>(
  props: GridAdapterProps<R>,
  ref: React.ForwardedRef<GridHandle>,
) {
  const apiRef = useRef<GridApi<R> | null>(null);
  const latest = useLatest(props);
  // Callbacks created once and kept by AG Grid read the newest props through this bridge.
  const [bridge] = useState(() => ({ props: () => latest.current }));
  const { columns, rtl, resetKey, revision, renderKey, labels, rowHeaderTitle } = props;

  const cell = useCallback(
    (index: number | null | undefined, id: string | undefined | null): GridCell<R> | null => {
      const col = colOf(id);
      if (index == null || col == null) return null;
      const node = apiRef.current?.getDisplayedRowAtIndex(index);
      return { index, col, row: node?.data ?? null };
    },
    [],
  );

  useImperativeHandle(
    ref,
    () => ({
      goTo: (index, col) => {
        const api = apiRef.current;
        if (!api) return;
        api.ensureIndexVisible(index, 'middle');
        api.ensureColumnVisible(colId(col));
        api.setFocusedCell(index, colId(col));
        // The scrolled-to row renders on a later frame; focus it again then so the browser focus
        // (and the visible focus ring) lands on the cell, not just the grid's internal state.
        window.setTimeout(() => {
          const now = apiRef.current?.getFocusedCell();
          if (now && now.rowIndex === index && now.column.getColId() === colId(col))
            apiRef.current?.setFocusedCell(index, colId(col));
        }, 50);
      },
      edit: (index, col) => {
        const api = apiRef.current;
        if (!api) return;
        api.setFocusedCell(index, colId(col));
        api.startEditingCell({ rowIndex: index, colKey: colId(col) });
      },
      focus: () => {
        const api = apiRef.current;
        const focused = api?.getFocusedCell();
        if (api && focused) api.setFocusedCell(focused.rowIndex, focused.column);
      },
    }),
    [],
  );

  const filterOptions = useMemo<(string | IFilterOptionDef)[]>(
    () => [
      ...TEXT_OPS,
      ...NUMBER_OPS.map((op) => ({
        displayKey: op,
        displayName: labels[op] ?? op,
        predicate: () => true, // never evaluated: filtering runs on the server
        numberOfInputs: 1 as const,
      })),
    ],
    [labels],
  );

  const columnDefs = useMemo<ColDef<R>[]>(
    () => [
      {
        colId: ROW_HEADER,
        headerName: rowHeaderTitle,
        pinned: rtl ? 'right' : 'left',
        lockPinned: true,
        width: 72,
        sortable: false,
        editable: false,
        suppressMovable: true,
        valueGetter: (p: ValueGetterParams<R>) => (p.data ? String(p.data.rowNo) : ''),
        cellClass: 'dg-row-header',
      },
      ...columns.map((c): ColDef<R> => ({
        colId: colId(c.col),
        headerName: c.title,
        headerTooltip: c.tooltip,
        editable: c.editable,
        sortable: true,
        filter: 'agTextColumnFilter',
        filterParams: { filterOptions, maxNumConditions: 1, buttons: ['apply', 'reset'], closeOnApply: true },
        width: 140,
        suppressMovable: true,
        // value = what the editor starts with (formulas as "=..."); formatted = what is shown.
        valueGetter: (p: ValueGetterParams<R>) => (p.data ? bridge.props().editValue(p.data, c.col) : ''),
        valueFormatter: (p: ValueFormatterParams<R>) => (p.data ? bridge.props().text(p.data, c.col) : ''),
        cellClass: (p: CellClassParams<R>) => {
          if (!p.data) return [];
          const out = bridge.props().classes(p.data, c.col);
          return bridge.props().isLtr(p.data, c.col) ? [...out, 'dg-ltr'] : out;
        },
      })),
    ],
    [columns, rtl, filterOptions, rowHeaderTitle, bridge],
  );

  const datasource = useMemo<IDatasource>(
    () => ({
      rowCount: undefined,
      getRows: (params) => {
        bridge
          .props()
          .loadRows(toQuery(params), params.startRow, params.endRow)
          .then((block) => {
            bridge.props().onRowCount(block.rowCount);
            params.successCallback(block.rows, block.rowCount);
          })
          .catch((error: unknown) => {
            bridge.props().onLoadError(error);
            params.failCallback();
          });
      },
    }),
    // A new datasource instance is the documented way to restart the infinite model.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [resetKey, bridge],
  );

  const firstRevision = useRef(revision);
  useEffect(() => {
    if (revision !== firstRevision.current) apiRef.current?.refreshInfiniteCache();
  }, [revision]);
  useEffect(() => {
    apiRef.current?.refreshCells({ force: true });
  }, [renderKey]);

  const theme = useMemo(
    () =>
      themeQuartz.withParams({
        fontFamily: 'inherit',
        fontSize: 13,
        backgroundColor: 'var(--background)',
        foregroundColor: 'var(--foreground)',
        borderColor: 'var(--border)',
        headerBackgroundColor: 'var(--muted)',
        accentColor: 'var(--ring)',
        rowHeight: 30,
        headerHeight: 34,
      }),
    [],
  );

  return (
    <div className="h-full w-full" aria-label={props.ariaLabel} role="region">
      <AgGridReact<R>
        theme={theme}
        enableRtl={rtl}
        rowModelType="infinite"
        datasource={datasource}
        cacheBlockSize={BLOCK}
        maxBlocksInCache={30}
        maxConcurrentDatasourceRequests={2}
        infiniteInitialRowCount={1}
        blockLoadDebounceMillis={40}
        columnDefs={columnDefs}
        defaultColDef={{
          resizable: true,
          suppressKeyboardEvent: (p: SuppressKeyboardEventParams<R>) => {
            if (p.editing) return false;
            const e = p.event;
            const target = cell(p.node.rowIndex, p.column.getColId());
            if (!target || e.type !== 'keydown') return false;
            const handled = bridge.props().onKey(target, {
              key: e.key,
              ctrl: e.ctrlKey || e.metaKey,
              shift: e.shiftKey,
            });
            if (handled) e.preventDefault();
            return handled;
          },
        }}
        getRowId={(p) => p.data.key}
        readOnlyEdit
        singleClickEdit={false}
        stopEditingWhenCellsLoseFocus
        localeText={labels}
        tooltipShowDelay={400}
        animateRows={false}
        suppressColumnVirtualisation={false}
        onGridReady={(e: GridReadyEvent<R>) => {
          apiRef.current = e.api;
        }}
        onCellEditRequest={(e: CellEditRequestEvent<R>) => {
          const target = cell(e.rowIndex, e.column.getColId());
          if (target) bridge.props().onEdit(target, e.newValue == null ? '' : String(e.newValue));
        }}
        onCellFocused={(e: CellFocusedEvent<R>) => {
          const id = typeof e.column === 'string' ? e.column : e.column?.getColId();
          bridge.props().onFocus(cell(e.rowIndex, id));
        }}
        onCellContextMenu={(e: CellContextMenuEvent<R>) => {
          const target = cell(e.rowIndex, e.column.getColId());
          if (target) {
            apiRef.current?.setFocusedCell(target.index, e.column.getColId());
            bridge.props().onContextMenu(target);
          }
        }}
      />
    </div>
  );
}

export const GridAdapter = forwardRef(GridAdapterInner) as <R extends GridRowData>(
  props: GridAdapterProps<R> & { ref?: React.Ref<GridHandle> },
) => React.ReactElement;
