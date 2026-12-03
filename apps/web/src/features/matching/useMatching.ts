import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import {
  applyMatchingTemplate,
  createMatchingProfile,
  deleteMatchingTemplate,
  listMatchingTemplates,
  decideMatchGroup,
  deleteMatchingProfile,
  getMatchGroup,
  getMatchGroupCounts,
  getMatchingRun,
  listMatchGroups,
  listMatchingProfiles,
  listMatchingRuns,
  startMatchingRun,
  suggestMatchingColumns,
  updateMatchingProfile,
  type GroupDecisionRequest,
  type ListMatchGroupsData,
  type MatchingProfileWrite,
  type MatchingRunDto,
} from '@/api/client';

const PAGE = 50;
const RUN_DONE: ReadonlySet<MatchingRunDto['status']> = new Set([
  'completed',
  'failed',
  'cancelled',
  'superseded',
]);

export const isMatchRunDone = (run: MatchingRunDto | undefined) =>
  run !== undefined && RUN_DONE.has(run.status);

/** Every matching query key starts with this, so one invalidation refreshes the page. */
export const matchingKey = (workspaceId: string) => ['matching', workspaceId] as const;

export type GroupFilters = NonNullable<ListMatchGroupsData['query']>;

export function useMatchingProfiles(workspaceId: string) {
  return useQuery({
    queryKey: [...matchingKey(workspaceId), 'profiles'],
    enabled: workspaceId !== '',
    queryFn: async ({ signal }) =>
      (await listMatchingProfiles({ path: { workspace_id: workspaceId }, signal, throwOnError: true })).data
        .items,
  });
}

export function useMatchingProfileMutations(workspaceId: string) {
  const qc = useQueryClient();
  // Saving a profile also keeps its fields as a reusable template (by header name).
  const invalidate = () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: [...matchingKey(workspaceId), 'profiles'] }),
      qc.invalidateQueries({ queryKey: [...matchingKey(workspaceId), 'templates'] }),
    ]);
  const create = useMutation({
    mutationFn: async (body: MatchingProfileWrite) =>
      (await createMatchingProfile({ path: { workspace_id: workspaceId }, body, throwOnError: true })).data,
    onSuccess: invalidate,
  });
  const update = useMutation({
    mutationFn: async ({ profileId, body }: { profileId: string; body: MatchingProfileWrite }) =>
      (await updateMatchingProfile({ path: { profile_id: profileId }, body, throwOnError: true })).data,
    onSuccess: invalidate,
  });
  const remove = useMutation({
    mutationFn: async (profileId: string) =>
      (await deleteMatchingProfile({ path: { profile_id: profileId }, throwOnError: true })).data,
    onSuccess: invalidate,
  });
  return { create, update, remove };
}

export function useSuggestColumns(workspaceId: string) {
  return useMutation({
    mutationFn: async (body: { sourceWorksheetId: string; targetWorksheetId: string }) =>
      (await suggestMatchingColumns({ path: { workspace_id: workspaceId }, body, throwOnError: true })).data
        .items,
  });
}

// ------------------------------------------------------------------ rule templates
export function useMatchingTemplates(workspaceId: string) {
  return useQuery({
    queryKey: [...matchingKey(workspaceId), 'templates'],
    enabled: workspaceId !== '',
    queryFn: async ({ signal }) =>
      (await listMatchingTemplates({ path: { workspace_id: workspaceId }, signal, throwOnError: true })).data
        .items,
  });
}

export function useApplyTemplate(workspaceId: string) {
  return useMutation({
    mutationFn: async (body: {
      sourceWorksheetId: string;
      targetWorksheetId: string | null;
      templateId?: string | null;
    }) =>
      (await applyMatchingTemplate({ path: { workspace_id: workspaceId }, body, throwOnError: true })).data ??
      null,
  });
}

export function useDeleteTemplate(workspaceId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (templateId: string) =>
      (
        await deleteMatchingTemplate({
          path: { workspace_id: workspaceId, template_id: templateId },
          throwOnError: true,
        })
      ).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: [...matchingKey(workspaceId), 'templates'] }),
  });
}

// ------------------------------------------------------------------ runs
export function useMatchingRuns(workspaceId: string) {
  return useQuery({
    queryKey: [...matchingKey(workspaceId), 'runs'],
    enabled: workspaceId !== '',
    queryFn: async ({ signal }) =>
      (
        await listMatchingRuns({
          path: { workspace_id: workspaceId },
          query: { limit: 20 },
          signal,
          throwOnError: true,
        })
      ).data.items,
  });
}

/** One run, polled until it finishes; the run list refreshes when it does. */
export function useMatchingRun(workspaceId: string, runId: string | null) {
  const qc = useQueryClient();
  return useQuery({
    queryKey: [...matchingKey(workspaceId), 'run', runId],
    enabled: runId !== null,
    queryFn: async ({ signal }) => {
      const run = (await getMatchingRun({ path: { run_id: runId ?? '' }, signal, throwOnError: true })).data;
      if (isMatchRunDone(run)) void qc.invalidateQueries({ queryKey: [...matchingKey(workspaceId), 'runs'] });
      return run;
    },
    refetchInterval: (q) => (q.state.data && !isMatchRunDone(q.state.data) ? 700 : false),
  });
}

export function useStartMatchingRun(workspaceId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (profileId: string) =>
      (
        await startMatchingRun({
          path: { workspace_id: workspaceId },
          body: { profileId },
          throwOnError: true,
        })
      ).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: [...matchingKey(workspaceId), 'runs'] }),
  });
}

// ------------------------------------------------------------------ results
export function useGroupCounts(workspaceId: string, runId: string | null) {
  return useQuery({
    queryKey: [...matchingKey(workspaceId), 'counts', runId],
    enabled: runId !== null,
    queryFn: async ({ signal }) =>
      (await getMatchGroupCounts({ path: { run_id: runId ?? '' }, signal, throwOnError: true })).data,
  });
}

export function useGroups(workspaceId: string, runId: string | null, filters: GroupFilters) {
  return useInfiniteQuery({
    queryKey: [...matchingKey(workspaceId), 'groups', runId, filters],
    enabled: runId !== null,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam, signal }) =>
      (
        await listMatchGroups({
          path: { run_id: runId ?? '' },
          query: { ...filters, limit: PAGE, cursor: pageParam ?? null },
          signal,
          throwOnError: true,
        })
      ).data,
    getNextPageParam: (last) => last.nextCursor ?? undefined,
  });
}

export function useGroupDetail(workspaceId: string, groupId: string | null) {
  return useQuery({
    queryKey: [...matchingKey(workspaceId), 'group', groupId],
    enabled: groupId !== null,
    queryFn: async ({ signal }) =>
      (await getMatchGroup({ path: { group_id: groupId ?? '' }, signal, throwOnError: true })).data,
  });
}

export function useDecideGroup(workspaceId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ groupId, body }: { groupId: string; body: GroupDecisionRequest }) =>
      (await decideMatchGroup({ path: { group_id: groupId }, body, throwOnError: true })).data,
    onSuccess: (detail) => {
      qc.setQueryData([...matchingKey(workspaceId), 'group', detail.group.id], detail);
      void qc.invalidateQueries({ queryKey: [...matchingKey(workspaceId), 'groups'] });
      void qc.invalidateQueries({ queryKey: [...matchingKey(workspaceId), 'counts'] });
    },
  });
}
