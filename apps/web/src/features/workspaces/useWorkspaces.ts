import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import {
  cancelJob,
  createWorkspace,
  getJob,
  getWorkspace,
  listWorkspaces,
  openWorkspace,
  startIntegrityCheck,
  updateWorkspace,
  type JobDto,
  type UpdateWorkspaceRequest,
} from '@/api/client';

export type StatusFilter = 'all' | 'active' | 'archived' | 'missing';

const KEY = ['workspaces'] as const;
const TERMINAL: ReadonlySet<JobDto['status']> = new Set(['succeeded', 'failed', 'cancelled', 'interrupted']);

export function isTerminal(job: JobDto | undefined): boolean {
  return job !== undefined && TERMINAL.has(job.status);
}

export function useWorkspaceList(filter: StatusFilter) {
  return useInfiniteQuery({
    queryKey: [...KEY, 'list', filter],
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam, signal }) =>
      (
        await listWorkspaces({
          signal,
          throwOnError: true,
          query: { limit: 100, cursor: pageParam, status: filter === 'all' ? undefined : filter },
        })
      ).data,
    getNextPageParam: (last) => last.nextCursor ?? undefined,
    retry: false,
  });
}

export function useCreateWorkspace() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (name: string) => (await createWorkspace({ body: { name }, throwOnError: true })).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
  });
}

/** PATCH with optimistic concurrency: reads the current revision, then sends it in If-Match.
 *  A concurrent change between the two calls is rejected by the server (412). */
export function useUpdateWorkspace() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, body }: { id: string; body: UpdateWorkspaceRequest }) => {
      const current = (await getWorkspace({ path: { workspace_id: id }, throwOnError: true })).data;
      const revision = current.revision ?? 0;
      return (
        await updateWorkspace({
          path: { workspace_id: id },
          headers: { 'if-match': `"${revision}"` },
          body,
          throwOnError: true,
        })
      ).data;
    },
    onSettled: () => qc.invalidateQueries({ queryKey: KEY }),
  });
}

export function useOpenWorkspace() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (id: string) =>
      (await openWorkspace({ path: { workspace_id: id }, throwOnError: true })).data,
    onSettled: () => qc.invalidateQueries({ queryKey: KEY }),
  });
}

export function useStartIntegrityCheck() {
  return useMutation({
    mutationFn: async (id: string) =>
      (await startIntegrityCheck({ path: { workspace_id: id }, throwOnError: true })).data.jobId,
  });
}

export function useJob(jobId: string | null) {
  return useQuery({
    queryKey: ['jobs', jobId],
    enabled: jobId !== null,
    queryFn: async ({ signal }) =>
      (await getJob({ path: { job_id: jobId ?? '' }, signal, throwOnError: true })).data,
    refetchInterval: (q) => (isTerminal(q.state.data) ? false : 500),
    retry: false,
  });
}

export function useCancelJob() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (jobId: string) =>
      (await cancelJob({ path: { job_id: jobId }, throwOnError: true })).data,
    onSuccess: (job) => qc.setQueryData(['jobs', job.id], job),
  });
}
