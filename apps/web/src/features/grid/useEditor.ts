import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import {
  createOperation,
  createView,
  getFile,
  getHistory,
  getViewRows,
  isProblem,
  locateCell,
  previewRestoreOriginal,
  redo,
  restoreOriginal,
  saveFile,
  searchWorksheet,
  undo,
  type CellValueDtoInput,
  type ViewRequest,
} from '@/api/client';
import { filesKey, ifMatch } from '@/features/files/useFiles';

import type { GridBlock, GridQuery } from './adapter';
import type { EditorRow } from './values';

export const fileKey = (fileId: string) => ['file', fileId] as const;
export const historyKey = (workspaceId: string) => ['history', workspaceId] as const;

export function useFile(fileId: string) {
  return useQuery({
    queryKey: fileKey(fileId),
    queryFn: async ({ signal }) =>
      (await getFile({ path: { file_id: fileId }, signal, throwOnError: true })).data,
    retry: false,
  });
}

export function useHistory(workspaceId: string) {
  return useQuery({
    queryKey: historyKey(workspaceId),
    queryFn: async ({ signal }) =>
      (await getHistory({ path: { workspace_id: workspaceId }, signal, throwOnError: true })).data,
    retry: false,
  });
}

/** Everything that depends on cell data after a change: file (pending count), history, lists, and
 *  quality results (an edit resolves issues / stales proposals; undo reverts applied proposals). */
export function useInvalidateAfterChange(workspaceId: string, fileId: string) {
  const qc = useQueryClient();
  return () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: ['quality', workspaceId] }),
      qc.invalidateQueries({ queryKey: fileKey(fileId) }),
      qc.invalidateQueries({ queryKey: historyKey(workspaceId) }),
      qc.invalidateQueries({ queryKey: filesKey(workspaceId) }),
      qc.invalidateQueries({ queryKey: ['rows'] }),
      qc.invalidateQueries({ queryKey: ['cell'] }),
      qc.invalidateQueries({ queryKey: ['matching', workspaceId] }), // results may become stale
    ]);
}

// ------------------------------------------------------------------ views
export interface ViewState {
  viewId: string;
  rowCount: number;
}

function viewRequest(query: GridQuery, editedOnly: boolean): ViewRequest {
  return { sort: query.sort, filters: query.filters, editedOnly };
}

/** Block loader for the grid: one server view snapshot per (sort, filter, editedOnly) key; an
 *  expired view (404 after the workspace was reopened) is recreated once. */
export function createRowLoader(worksheetId: string, editedOnly: boolean, onView: (v: ViewState) => void) {
  let current: { key: string; view: Promise<ViewState> } | null = null;
  const make = (query: GridQuery) =>
    createView({
      path: { worksheet_id: worksheetId },
      body: viewRequest(query, editedOnly),
      throwOnError: true,
    }).then((r) => {
      const v = { viewId: r.data.viewId, rowCount: r.data.rowCount };
      onView(v);
      return v;
    });
  const view = (query: GridQuery, fresh = false) => {
    const key = JSON.stringify(query);
    if (fresh || current?.key !== key) current = { key, view: make(query) };
    return current.view;
  };
  const fetchBlock = async (v: ViewState, start: number, end: number): Promise<GridBlock<EditorRow>> => {
    const r = await getViewRows({
      path: { worksheet_id: worksheetId, view_id: v.viewId },
      query: { start, end },
      throwOnError: true,
    });
    return {
      rowCount: r.data.rowCount,
      rows: r.data.rows.map((row) => ({ key: row.recordUid, rowNo: row.row, data: row })),
    };
  };
  return async (query: GridQuery, start: number, end: number): Promise<GridBlock<EditorRow>> => {
    const v = await view(query);
    if (start >= v.rowCount) return { rows: [], rowCount: v.rowCount };
    try {
      return await fetchBlock(v, start, Math.min(end, v.rowCount));
    } catch (error) {
      if (isProblem(error) && error.code === 'NOT_FOUND')
        return fetchBlock(await view(query, true), start, end);
      throw error;
    }
  };
}

export async function locate(worksheetId: string, ref: string, viewId: string | null) {
  return (
    await locateCell({ path: { worksheet_id: worksheetId }, query: { ref, viewId }, throwOnError: true })
  ).data;
}

export async function search(worksheetId: string, q: string, afterRow: number) {
  return (
    await searchWorksheet({
      path: { worksheet_id: worksheetId },
      body: { q, afterRow, limit: 200 },
      throwOnError: true,
    })
  ).data;
}

// ------------------------------------------------------------------ edits
export interface EditInput {
  recordUid: string;
  col: number;
  value: CellValueDtoInput;
  acknowledged?: string[];
}

export function useEditCell(workspaceId: string, fileId: string) {
  const invalidate = useInvalidateAfterChange(workspaceId, fileId);
  return useMutation({
    mutationFn: async (input: EditInput) =>
      (
        await createOperation({
          headers: { 'if-match': await ifMatch(workspaceId) },
          body: {
            workspaceId,
            type: 'cell_set',
            items: [{ recordUid: input.recordUid, col: input.col, newValue: input.value }],
            acknowledgedRisks: input.acknowledged ?? [],
          },
          throwOnError: true,
        })
      ).data,
    onSuccess: invalidate,
  });
}

export function useHistoryStep(workspaceId: string, fileId: string) {
  const invalidate = useInvalidateAfterChange(workspaceId, fileId);
  return useMutation({
    mutationFn: async (direction: 'undo' | 'redo') => {
      const call = direction === 'undo' ? undo : redo;
      return (
        await call({
          headers: { 'if-match': await ifMatch(workspaceId) },
          body: { workspaceId },
          throwOnError: true,
        })
      ).data;
    },
    onSettled: invalidate,
  });
}

export function useSave(fileId: string) {
  return useMutation({
    mutationFn: async () => (await saveFile({ path: { file_id: fileId }, throwOnError: true })).data,
  });
}

export function useRestorePreview(fileId: string, enabled: boolean) {
  return useQuery({
    queryKey: ['restore-preview', fileId],
    enabled,
    queryFn: async ({ signal }) =>
      (await previewRestoreOriginal({ path: { file_id: fileId }, signal, throwOnError: true })).data,
    retry: false,
    gcTime: 0,
  });
}

export function useRestoreOriginal(workspaceId: string, fileId: string) {
  return useMutation({
    mutationFn: async (reason: string) =>
      (
        await restoreOriginal({
          path: { file_id: fileId },
          headers: { 'if-match': await ifMatch(workspaceId) },
          body: { confirm: true, reason: reason.trim() || null },
          throwOnError: true,
        })
      ).data,
  });
}
