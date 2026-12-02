import { useInfiniteQuery, useMutation, useQuery } from '@tanstack/react-query';

import { listAudit, listAuditEventTypes, verifyAudit } from '@/api/client';

export interface AuditFilters {
  /** Local calendar days (``YYYY-MM-DD`` from a date input). */
  fromDay: string;
  toDay: string;
  fileId: string;
  eventType: string;
  operationId: string;
}

export const EMPTY_FILTERS: AuditFilters = {
  fromDay: '',
  toDay: '',
  fileId: '',
  eventType: '',
  operationId: '',
};

const PAGE = 50;

function localMidnight(day: string, plusDays = 0): Date {
  const [y, m, d] = day.split('-').map(Number);
  return new Date(y ?? 1970, (m ?? 1) - 1, (d ?? 1) + plusDays);
}

/**
 * API query for the filters. Days are the user's local days, sent as UTC instants: ``from`` = local
 * midnight, ``to`` = the last millisecond of the local day (the API treats ``to`` as inclusive).
 */
export function auditQuery(f: AuditFilters): Record<string, string> {
  const q: Record<string, string> = {};
  if (f.fromDay) q.from = localMidnight(f.fromDay).toISOString();
  if (f.toDay) q.to = new Date(localMidnight(f.toDay, 1).getTime() - 1).toISOString();
  if (f.fileId) q.fileId = f.fileId;
  if (f.eventType) q.eventType = f.eventType;
  if (f.operationId.trim()) q.operationId = f.operationId.trim();
  return q;
}

export function useAuditPages(workspaceId: string, filters: AuditFilters) {
  const query = auditQuery(filters);
  return useInfiniteQuery({
    queryKey: ['audit', workspaceId, query],
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam, signal }) =>
      (
        await listAudit({
          query: { workspaceId, limit: PAGE, ...query, ...(pageParam ? { cursor: pageParam } : {}) },
          signal,
          throwOnError: true,
        })
      ).data,
    getNextPageParam: (last) => last.nextCursor ?? null,
    retry: false,
  });
}

export function useAuditEventTypes(workspaceId: string) {
  return useQuery({
    queryKey: ['audit-event-types', workspaceId],
    queryFn: async ({ signal }) =>
      (await listAuditEventTypes({ query: { workspaceId }, signal, throwOnError: true })).data.items,
    retry: false,
  });
}

export function useVerifyAudit(workspaceId: string) {
  return useMutation({
    mutationFn: async () => (await verifyAudit({ body: { workspaceId }, throwOnError: true })).data,
  });
}

/** ``file.imported`` + ``file.saved`` → also offer ``file.*`` (the API matches a prefix). */
export function eventTypeOptions(types: readonly string[]): string[] {
  const groups = new Set<string>();
  for (const type of types) {
    const dot = type.indexOf('.');
    if (dot > 0) groups.add(`${type.slice(0, dot)}.*`);
  }
  return [...[...groups].sort(), ...types];
}
