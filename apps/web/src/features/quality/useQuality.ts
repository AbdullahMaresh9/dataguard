import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import {
  addValidationRule,
  applyCleaningProposals,
  applyIssueSuggestion,
  createCanonicalField,
  createCleaningProfile,
  createValidationProfile,
  decideCleaningProposals,
  deleteCleaningProfile,
  deleteValidationProfile,
  deleteValidationRule,
  getCleaningCounts,
  getCleaningRun,
  getValidationCounts,
  getValidationRun,
  listCanonicalFields,
  listCleaningProfiles,
  listCleaningProposals,
  listCleaningRuns,
  listColumnMappings,
  listValidationIssues,
  listValidationProfiles,
  listValidationRuns,
  previewCleaning,
  putColumnMappings,
  startCleaningRun,
  startValidationRun,
  updateCleaningProfile,
  updateValidationIssue,
  updateValidationRule,
  type CleaningRuleWrite,
  type DecisionsRequest,
  type FieldCreate,
  type MappingItem,
  type RunDto,
  type ScopeDto,
  type ValidationRuleWrite,
} from '@/api/client';
import { ifMatch } from '@/features/files/useFiles';

export type Kind = 'validation' | 'cleaning';

const PAGE = 100;
const RUN_DONE: ReadonlySet<RunDto['status']> = new Set(['completed', 'failed', 'cancelled', 'superseded']);

export const isRunDone = (run: RunDto | undefined) => run !== undefined && RUN_DONE.has(run.status);

/** Every quality query key starts with this, so one invalidation refreshes the page. */
export const qualityKey = (workspaceId: string) => ['quality', workspaceId] as const;

// ------------------------------------------------------------------ fields + mappings
export function useFields(workspaceId: string) {
  return useQuery({
    queryKey: [...qualityKey(workspaceId), 'fields'],
    queryFn: async ({ signal }) =>
      (await listCanonicalFields({ path: { workspace_id: workspaceId }, signal, throwOnError: true })).data
        .items,
  });
}

export function useMappings(workspaceId: string, worksheetId: string | null) {
  return useQuery({
    queryKey: [...qualityKey(workspaceId), 'mappings', worksheetId],
    enabled: worksheetId !== null,
    queryFn: async ({ signal }) =>
      (
        await listColumnMappings({
          path: { workspace_id: workspaceId },
          query: { worksheet_id: worksheetId },
          signal,
          throwOnError: true,
        })
      ).data.items,
  });
}

export function useSaveMappings(workspaceId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (input: { worksheetId: string; mappings: MappingItem[] }) =>
      (
        await putColumnMappings({
          path: { workspace_id: workspaceId },
          body: input,
          throwOnError: true,
        })
      ).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: [...qualityKey(workspaceId), 'mappings'] }),
  });
}

export function useCreateField(workspaceId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: FieldCreate) =>
      (await createCanonicalField({ path: { workspace_id: workspaceId }, body, throwOnError: true })).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: [...qualityKey(workspaceId), 'fields'] }),
  });
}

// ------------------------------------------------------------------ profiles
export function useValidationProfiles(workspaceId: string) {
  return useQuery({
    queryKey: [...qualityKey(workspaceId), 'validation', 'profiles'],
    queryFn: async ({ signal }) =>
      (await listValidationProfiles({ path: { workspace_id: workspaceId }, signal, throwOnError: true })).data
        .items,
  });
}

export function useCleaningProfiles(workspaceId: string) {
  return useQuery({
    queryKey: [...qualityKey(workspaceId), 'cleaning', 'profiles'],
    queryFn: async ({ signal }) =>
      (await listCleaningProfiles({ path: { workspace_id: workspaceId }, signal, throwOnError: true })).data
        .items,
  });
}

function useInvalidate(workspaceId: string, kind?: Kind) {
  const qc = useQueryClient();
  return () =>
    qc.invalidateQueries({ queryKey: kind ? [...qualityKey(workspaceId), kind] : qualityKey(workspaceId) });
}

export function useProfileMutations(workspaceId: string) {
  const invalidateV = useInvalidate(workspaceId, 'validation');
  const invalidateC = useInvalidate(workspaceId, 'cleaning');
  const createV = useMutation({
    mutationFn: async (name: string) =>
      (
        await createValidationProfile({
          path: { workspace_id: workspaceId },
          body: { name, rules: [] },
          throwOnError: true,
        })
      ).data,
    onSuccess: invalidateV,
  });
  const removeV = useMutation({
    mutationFn: async (id: string) =>
      (await deleteValidationProfile({ path: { profile_id: id }, throwOnError: true })).data,
    onSuccess: invalidateV,
  });
  const addRule = useMutation({
    mutationFn: async (input: { profileId: string; rule: ValidationRuleWrite }) =>
      (
        await addValidationRule({
          path: { profile_id: input.profileId },
          body: input.rule,
          throwOnError: true,
        })
      ).data,
    onSuccess: invalidateV,
  });
  const updateRule = useMutation({
    mutationFn: async (input: { ruleId: string; rule: ValidationRuleWrite }) =>
      (await updateValidationRule({ path: { rule_id: input.ruleId }, body: input.rule, throwOnError: true }))
        .data,
    onSuccess: invalidateV,
  });
  const removeRule = useMutation({
    mutationFn: async (ruleId: string) =>
      (await deleteValidationRule({ path: { rule_id: ruleId }, throwOnError: true })).data,
    onSuccess: invalidateV,
  });
  const createC = useMutation({
    mutationFn: async (input: { name: string; rules: CleaningRuleWrite[] }) =>
      (await createCleaningProfile({ path: { workspace_id: workspaceId }, body: input, throwOnError: true }))
        .data,
    onSuccess: invalidateC,
  });
  const updateC = useMutation({
    mutationFn: async (input: { id: string; name: string; rules: CleaningRuleWrite[] }) =>
      (
        await updateCleaningProfile({
          path: { profile_id: input.id },
          body: { name: input.name, rules: input.rules },
          throwOnError: true,
        })
      ).data,
    onSuccess: invalidateC,
  });
  const removeC = useMutation({
    mutationFn: async (id: string) =>
      (await deleteCleaningProfile({ path: { profile_id: id }, throwOnError: true })).data,
    onSuccess: invalidateC,
  });
  return { createV, removeV, addRule, updateRule, removeRule, createC, updateC, removeC };
}

// ------------------------------------------------------------------ runs
export function useRuns(workspaceId: string, kind: Kind) {
  return useQuery({
    queryKey: [...qualityKey(workspaceId), kind, 'runs'],
    queryFn: async ({ signal }) => {
      const opts = {
        path: { workspace_id: workspaceId },
        query: { limit: 20 },
        signal,
        throwOnError: true as const,
      };
      return (kind === 'validation' ? await listValidationRuns(opts) : await listCleaningRuns(opts)).data
        .items;
    },
  });
}

/** One run, polled until it finishes. */
export function useRun(workspaceId: string, kind: Kind, runId: string | null) {
  return useQuery({
    queryKey: [...qualityKey(workspaceId), kind, 'run', runId],
    enabled: runId !== null,
    queryFn: async ({ signal }) => {
      const opts = { path: { run_id: runId ?? '' }, signal, throwOnError: true as const };
      return (kind === 'validation' ? await getValidationRun(opts) : await getCleaningRun(opts)).data;
    },
    refetchInterval: (q) => (q.state.data && !isRunDone(q.state.data) ? 700 : false),
  });
}

export function useStartRun(workspaceId: string, kind: Kind) {
  const invalidate = useInvalidate(workspaceId, kind);
  return useMutation({
    mutationFn: async (input: { profileId: string; scope: ScopeDto }) => {
      const opts = { path: { workspace_id: workspaceId }, body: input, throwOnError: true as const };
      return (kind === 'validation' ? await startValidationRun(opts) : await startCleaningRun(opts)).data;
    },
    onSuccess: invalidate,
  });
}

// ------------------------------------------------------------------ validation issues
export interface IssueFilters {
  severity?: string;
  status?: string;
  worksheetId?: string;
  ruleId?: string;
}

export function useIssueCounts(workspaceId: string, runId: string | null) {
  return useQuery({
    queryKey: [...qualityKey(workspaceId), 'validation', 'counts', runId],
    enabled: runId !== null,
    queryFn: async ({ signal }) =>
      (await getValidationCounts({ path: { run_id: runId ?? '' }, signal, throwOnError: true })).data,
  });
}

export function useIssues(workspaceId: string, runId: string | null, f: IssueFilters) {
  return useInfiniteQuery({
    queryKey: [...qualityKey(workspaceId), 'validation', 'issues', runId, f],
    enabled: runId !== null,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam, signal }) =>
      (
        await listValidationIssues({
          path: { run_id: runId ?? '' },
          query: {
            severity: f.severity || null,
            status: f.status || null,
            worksheet_id: f.worksheetId || null,
            rule_id: f.ruleId || null,
            limit: PAGE,
            cursor: pageParam ?? null,
          },
          signal,
          throwOnError: true,
        })
      ).data,
    getNextPageParam: (last) => last.nextCursor ?? undefined,
  });
}

/** Cell data changed (apply): the editor's file, history and row caches are stale. */
function useInvalidateCells(workspaceId: string) {
  const qc = useQueryClient();
  return () =>
    Promise.all(
      [['files', workspaceId], ['file'], ['history', workspaceId], ['rows'], ['cell']].map((queryKey) =>
        qc.invalidateQueries({ queryKey }),
      ),
    );
}

export function useIssueMutations(workspaceId: string) {
  const invalidate = useInvalidate(workspaceId, 'validation');
  const invalidateCells = useInvalidateCells(workspaceId);
  const setStatus = useMutation({
    mutationFn: async (input: { id: string; status: 'ignored' | 'open'; reason?: string }) =>
      (
        await updateValidationIssue({
          path: { issue_id: input.id },
          body: { status: input.status, reason: input.reason ?? null },
          throwOnError: true,
        })
      ).data,
    onSuccess: invalidate,
  });
  const applySuggestion = useMutation({
    mutationFn: async (input: { id: string; acknowledged?: string[] }) =>
      (
        await applyIssueSuggestion({
          path: { issue_id: input.id },
          body: { acknowledgedRisks: input.acknowledged ?? [] },
          headers: { 'if-match': await ifMatch(workspaceId) },
          throwOnError: true,
        })
      ).data,
    onSuccess: async () => {
      await invalidate();
      await invalidateCells();
    },
  });
  return { setStatus, applySuggestion };
}

// ------------------------------------------------------------------ cleaning proposals
export interface ProposalFilters {
  status?: string;
  ruleType?: string;
  worksheetId?: string;
  fileId?: string;
}

export function useProposalCounts(workspaceId: string, runId: string | null) {
  return useQuery({
    queryKey: [...qualityKey(workspaceId), 'cleaning', 'counts', runId],
    enabled: runId !== null,
    queryFn: async ({ signal }) =>
      (await getCleaningCounts({ path: { run_id: runId ?? '' }, signal, throwOnError: true })).data,
  });
}

export function useProposals(workspaceId: string, runId: string | null, f: ProposalFilters) {
  return useInfiniteQuery({
    queryKey: [...qualityKey(workspaceId), 'cleaning', 'proposals', runId, f],
    enabled: runId !== null,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam, signal }) =>
      (
        await listCleaningProposals({
          path: { run_id: runId ?? '' },
          query: {
            status: f.status || null,
            rule_type: f.ruleType || null,
            worksheet_id: f.worksheetId || null,
            file_id: f.fileId || null,
            limit: PAGE,
            cursor: pageParam ?? null,
          },
          signal,
          throwOnError: true,
        })
      ).data,
    getNextPageParam: (last) => last.nextCursor ?? undefined,
  });
}

export function useProposalMutations(workspaceId: string, runId: string | null) {
  const invalidate = useInvalidate(workspaceId, 'cleaning');
  const invalidateAll = useInvalidate(workspaceId);
  const invalidateCells = useInvalidateCells(workspaceId);
  const decide = useMutation({
    mutationFn: async (body: DecisionsRequest) =>
      (await decideCleaningProposals({ path: { run_id: runId ?? '' }, body, throwOnError: true })).data,
    onSuccess: invalidate,
  });
  const apply = useMutation({
    mutationFn: async (input: { fileId?: string; proposalIds?: string[]; acknowledged?: string[] }) =>
      (
        await applyCleaningProposals({
          path: { run_id: runId ?? '' },
          body: {
            fileId: input.fileId ?? null,
            proposalIds: input.proposalIds ?? null,
            acknowledgedRisks: input.acknowledged ?? [],
          },
          headers: { 'if-match': await ifMatch(workspaceId) },
          throwOnError: true,
        })
      ).data,
    // Applying edits cells, which can resolve validation issues too.
    onSuccess: async () => {
      await invalidateAll();
      await invalidateCells();
    },
  });
  return { decide, apply };
}

export function usePreview() {
  return useMutation({
    mutationFn: async (input: { value: string; rules: CleaningRuleWrite[] }) =>
      (
        await previewCleaning({
          body: { value: { t: 's', raw: input.value }, rules: input.rules },
          throwOnError: true,
        })
      ).data,
  });
}
