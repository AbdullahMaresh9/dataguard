import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import {
  createExport,
  getExport,
  getExportFolder,
  listExports,
  setExportFolder,
  type CreateExportRequest,
  type ExportDto,
} from '@/api/client';

const TERMINAL: ReadonlySet<ExportDto['status']> = new Set(['completed', 'failed', 'cancelled']);

export const isExportDone = (e: ExportDto | undefined): boolean => e !== undefined && TERMINAL.has(e.status);

export const exportsKey = (workspaceId: string) => ['exports', workspaceId] as const;

/** Relative URL of the stored copy: same origin, the session cookie authorises it (ADR-017). */
export const downloadUrl = (exportId: string) => `/api/v1/exports/${encodeURIComponent(exportId)}/download`;

export function useExportFolder() {
  return useQuery({
    queryKey: ['settings', 'export-folder'],
    queryFn: async ({ signal }) => (await getExportFolder({ signal, throwOnError: true })).data,
    retry: false,
  });
}

export function useSetExportFolder() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (path: string | null) =>
      (await setExportFolder({ body: { path }, throwOnError: true })).data,
    onSuccess: (folder) => {
      qc.setQueryData(['settings', 'export-folder'], folder);
    },
  });
}

export function useExportList(workspaceId: string) {
  return useQuery({
    queryKey: exportsKey(workspaceId),
    queryFn: async ({ signal }) =>
      (await listExports({ query: { workspaceId, limit: 20 }, signal, throwOnError: true })).data.items,
    refetchInterval: (q) => (q.state.data?.some((e) => !TERMINAL.has(e.status)) ? 1000 : false),
    retry: false,
  });
}

export function useExport(exportId: string | null) {
  return useQuery({
    queryKey: ['export', exportId],
    enabled: exportId !== null,
    queryFn: async ({ signal }) =>
      (await getExport({ path: { export_id: exportId ?? '' }, signal, throwOnError: true })).data,
    refetchInterval: (q) => (isExportDone(q.state.data) ? false : 500),
    retry: false,
  });
}

export function useStartExport(workspaceId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: CreateExportRequest) => (await createExport({ body, throwOnError: true })).data,
    onSettled: () => qc.invalidateQueries({ queryKey: exportsKey(workspaceId) }),
  });
}
