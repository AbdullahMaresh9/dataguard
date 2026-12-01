import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import {
  approveOperation,
  createOperation,
  createReconciliation,
  getRunReconciliation,
  listReconciliationItems,
  rejectOperation,
  setReconciliationItemStatus,
  type CreateOperationData,
  type ListReconciliationItemsData,
  type OperationDto,
} from '@/api/client';
import { isProblem } from '@/api/problem';
import { filesKey, ifMatch } from '@/features/files/useFiles';
import { fileKey, historyKey } from '@/features/grid/useEditor';

import { matchingKey } from './useMatching';

const PAGE = 50;

/** Reconciliation queries live under the matching key, so one invalidation refreshes both. */
export const reconKey = (workspaceId: string) => [...matchingKey(workspaceId), 'recon'] as const;

export type ItemFilters = Pick<NonNullable<ListReconciliationItemsData['query']>, 'category' | 'status'>;

export function useRunReconciliation(workspaceId: string, runId: string | null) {
  return useQuery({
    queryKey: [...reconKey(workspaceId), 'run', runId],
    enabled: runId !== null,
    retry: false,
    queryFn: async ({ signal }) => {
      try {
        return (await getRunReconciliation({ path: { run_id: runId ?? '' }, signal, throwOnError: true }))
          .data;
      } catch (e) {
        if (isProblem(e) && e.status === 404) return null; // not started yet
        throw e;
      }
    },
  });
}

export function useCreateReconciliation(workspaceId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (runId: string) =>
      (await createReconciliation({ path: { run_id: runId }, throwOnError: true })).data,
    onSuccess: (session) => {
      qc.setQueryData([...reconKey(workspaceId), 'run', session.runId], session);
    },
  });
}

export function useReconItems(workspaceId: string, sessionId: string | null, filters: ItemFilters) {
  return useInfiniteQuery({
    queryKey: [...reconKey(workspaceId), 'items', sessionId, filters],
    enabled: sessionId !== null,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam, signal }) =>
      (
        await listReconciliationItems({
          path: { session_id: sessionId ?? '' },
          query: { ...filters, limit: PAGE, cursor: pageParam ?? null },
          signal,
          throwOnError: true,
        })
      ).data,
    getNextPageParam: (last) => last.nextCursor ?? undefined,
  });
}

export function useSetItemStatus(workspaceId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ itemId, status }: { itemId: string; status: 'open' | 'skipped' }) =>
      (
        await setReconciliationItemStatus({
          path: { item_id: itemId },
          body: { status, reason: null },
          throwOnError: true,
        })
      ).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: reconKey(workspaceId) }),
  });
}

export type PreviewBody = Exclude<CreateOperationData['body'], { type: 'cell_set' }>;

/** Preview -> approve / reject of a merge or reconciliation (API_CONTRACTS §10). Nothing changes
 *  until ``approve``; afterwards every view that shows cell data or match state is refreshed. */
export function useOperationFlow(workspaceId: string) {
  const qc = useQueryClient();
  const refresh = (op: OperationDto) =>
    Promise.all([
      qc.invalidateQueries({ queryKey: matchingKey(workspaceId) }),
      qc.invalidateQueries({ queryKey: ['quality', workspaceId] }),
      qc.invalidateQueries({ queryKey: historyKey(workspaceId) }),
      qc.invalidateQueries({ queryKey: filesKey(workspaceId) }),
      qc.invalidateQueries({ queryKey: ['rows'] }),
      qc.invalidateQueries({ queryKey: ['cell'] }),
      ...(op.fileId ? [qc.invalidateQueries({ queryKey: fileKey(op.fileId) })] : []),
    ]);
  const preview = useMutation({
    mutationFn: async (body: PreviewBody) =>
      (
        await createOperation({
          headers: { 'if-match': await ifMatch(workspaceId) },
          body,
          throwOnError: true,
        })
      ).data,
  });
  const approve = useMutation({
    mutationFn: async (op: OperationDto) =>
      (
        await approveOperation({
          path: { operation_id: op.id },
          body: { confirmationToken: op.confirmationToken ?? '' },
          throwOnError: true,
        })
      ).data,
    onSuccess: refresh,
  });
  const reject = useMutation({
    mutationFn: async (op: OperationDto) =>
      (await rejectOperation({ path: { operation_id: op.id }, body: { reason: null }, throwOnError: true }))
        .data,
  });
  return { preview, approve, reject };
}
