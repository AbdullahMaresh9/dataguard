import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import {
  getCell,
  getRisk,
  getRows,
  getWorksheet,
  getWorkspace,
  listFiles,
  listWorksheets,
  removeFile,
  setWorksheetHeader,
  uploadFiles,
  type SourceFileDto,
} from '@/api/client';

const BUSY: ReadonlySet<SourceFileDto['status']> = new Set(['new', 'analyzing']);

export const filesKey = (workspaceId: string) => ['files', workspaceId] as const;

/** Current workspace revision as an If-Match value (optimistic concurrency, API_CONTRACTS §2). */
export async function ifMatch(workspaceId: string): Promise<string> {
  const ws = (await getWorkspace({ path: { workspace_id: workspaceId }, throwOnError: true })).data;
  return `"${ws.revision ?? 0}"`;
}

/** ``fresh``: refetch on every mount (pages that gate an action on ``pendingChanges``). */
export function useFileList(workspaceId: string, { fresh = false }: { fresh?: boolean } = {}) {
  return useQuery({
    refetchOnMount: fresh ? 'always' : true,
    queryKey: filesKey(workspaceId),
    queryFn: async ({ signal }) =>
      (
        await listFiles({
          path: { workspace_id: workspaceId },
          query: { limit: 200 },
          signal,
          throwOnError: true,
        })
      ).data.items,
    // Keep polling while an analysis is running so statuses update without a manual refresh.
    refetchInterval: (q) => (q.state.data?.some((f) => BUSY.has(f.status)) ? 1000 : false),
    retry: false,
  });
}

export function useUploadFiles(workspaceId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (files: File[]) =>
      (await uploadFiles({ path: { workspace_id: workspaceId }, body: { files }, throwOnError: true })).data,
    onSettled: () => qc.invalidateQueries({ queryKey: filesKey(workspaceId) }),
  });
}

export function useRemoveFile(workspaceId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (fileId: string) =>
      (
        await removeFile({
          path: { file_id: fileId },
          headers: { 'if-match': await ifMatch(workspaceId) },
          body: { confirm: true },
          throwOnError: true,
        })
      ).data,
    onSettled: () => qc.invalidateQueries({ queryKey: filesKey(workspaceId) }),
  });
}

export function useRisk(fileId: string) {
  return useQuery({
    queryKey: ['risk', fileId],
    queryFn: async ({ signal }) =>
      (await getRisk({ path: { file_id: fileId }, signal, throwOnError: true })).data,
    retry: false,
  });
}

export function useWorksheets(fileId: string) {
  return useQuery({
    queryKey: ['worksheets', fileId],
    queryFn: async ({ signal }) =>
      (await listWorksheets({ path: { file_id: fileId }, signal, throwOnError: true })).data,
    retry: false,
  });
}

export function useWorksheetDetail(worksheetId: string) {
  return useQuery({
    queryKey: ['worksheet', worksheetId],
    enabled: worksheetId !== '',
    queryFn: async ({ signal }) =>
      (await getWorksheet({ path: { worksheet_id: worksheetId }, signal, throwOnError: true })).data,
    retry: false,
  });
}

export const ROW_BLOCK = 100;

export function useRows(worksheetId: string, startRow: number) {
  return useQuery({
    queryKey: ['rows', worksheetId, startRow],
    queryFn: async ({ signal }) =>
      (
        await getRows({
          path: { worksheet_id: worksheetId },
          query: { startRow, endRow: startRow + ROW_BLOCK - 1 },
          signal,
          throwOnError: true,
        })
      ).data,
    placeholderData: (previous) => previous,
    retry: false,
  });
}

export function useCell(worksheetId: string, ref: string | null) {
  return useQuery({
    queryKey: ['cell', worksheetId, ref],
    enabled: ref !== null,
    queryFn: async ({ signal }) =>
      (
        await getCell({
          path: { worksheet_id: worksheetId, ref: ref ?? 'A1' },
          signal,
          throwOnError: true,
        })
      ).data,
    retry: false,
  });
}

export function useSetHeader(workspaceId: string) {
  return useMutation({
    mutationFn: async ({ worksheetId, headerRow }: { worksheetId: string; headerRow: number | null }) =>
      (
        await setWorksheetHeader({
          path: { worksheet_id: worksheetId },
          headers: { 'if-match': await ifMatch(workspaceId) },
          body: { headerRow },
          throwOnError: true,
        })
      ).data,
  });
}
