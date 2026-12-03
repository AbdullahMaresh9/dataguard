import { Check, Copy, Crosshair, EyeOff, Merge, RotateCcw, Star, TriangleAlert, X } from 'lucide-react';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { CandidateDto, MatchGroupDto, MatchingProfileDto, MatchingRunDto, SideDto } from '@/api/client';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog';
import { CountsBar, ValueText, type OpenCell } from '@/features/quality/common';
import { ProblemMessage } from '@/features/workspaces/ProblemMessage';
import { useWorksheetDetail } from '@/features/files/useFiles';

import { MergeDialog } from './MergeDialog';
import { useDecideGroup, useGroupCounts, useGroupDetail, useGroups, type GroupFilters } from './useMatching';

const CLASSES = ['exact', 'high', 'medium', 'low', 'conflicting'] as const;
const GROUP_TYPES = ['pair', 'one_to_many', 'many_to_one', 'many_to_many', 'duplicate_cluster'] as const;
const STATUSES = ['open', 'kept_both', 'resolved', 'ignored'] as const;
type Variant = 'default' | 'secondary' | 'destructive' | 'outline';
export const CLASS_VARIANT: Record<string, Variant> = {
  exact: 'default',
  high: 'default',
  medium: 'secondary',
  low: 'outline',
  conflicting: 'destructive',
  none: 'outline',
};

const pct = (v: number) => `${String(Math.round(v * 100))}%`;
const num = (v: unknown) => (typeof v === 'number' ? v.toLocaleString() : '—');

/** Similarity is evidence, not identity (FR-06): shown above every result. */
export function SimilarityWarning() {
  const { t } = useTranslation();
  return (
    <Alert>
      <TriangleAlert aria-hidden />
      <AlertTitle>{t('matching.warning.title')}</AlertTitle>
      <AlertDescription>
        <p>{t('matching.warning.body')}</p>
      </AlertDescription>
    </Alert>
  );
}

export function BlockingStats({ run }: { run: MatchingRunDto }) {
  const { t } = useTranslation();
  const s = run.stats;
  const oversized = Array.isArray(s.oversized) ? (s.oversized as Record<string, unknown>[]) : [];
  const labels = Array.isArray(s.keyLabels) ? (s.keyLabels as string[]) : [];
  const rows: [string, string][] = [
    ['records', `${num(s.recordsLeft)}${run.targetWorksheetId ? ` × ${num(s.recordsRight)}` : ''}`],
    ['possible', num(s.possiblePairs)],
    ['comparisons', num(s.comparisons)],
    ['reduction', typeof s.reductionPct === 'number' ? `${String(s.reductionPct)}%` : '—'],
    ['blocks', num(s.blocks)],
    ['largest', num(s.largestBlock)],
    ['withoutKey', num(s.recordsWithoutKey)],
    ['candidates', num(s.candidates)],
    ['groups', num(s.groups)],
  ];
  return (
    <section className="space-y-2" aria-label={t('matching.stats.title')}>
      <h3 className="text-sm font-semibold">{t('matching.stats.title')}</h3>
      <p className="text-sm text-muted-foreground">
        {s.fullComparison === true
          ? t('matching.stats.full')
          : t(s.defaultBlocking === true ? 'matching.stats.keysAuto' : 'matching.stats.keys', {
              keys: labels.join('، '),
            })}
      </p>
      <dl className="grid grid-cols-2 gap-x-6 gap-y-1 text-sm sm:grid-cols-3">
        {rows.map(([k, v]) => (
          <div key={k} className="flex justify-between gap-2 border-b py-1">
            <dt className="text-muted-foreground">{t(`matching.stats.${k}`)}</dt>
            <dd dir="ltr" className="font-medium tabular-nums">
              {v}
            </dd>
          </div>
        ))}
      </dl>
      {typeof s.oversizedBlocks === 'number' && s.oversizedBlocks > 0 && (
        <Alert variant="destructive">
          <TriangleAlert aria-hidden />
          <AlertTitle>{t('matching.stats.oversized', { count: s.oversizedBlocks })}</AlertTitle>
          <AlertDescription>
            <p>{t('matching.stats.oversizedHint')}</p>
            <ul className="mt-1 list-disc ps-5">
              {oversized.map((o) => (
                <li key={`${String(o.key)}:${String(o.value)}`}>
                  {t('matching.stats.oversizedItem', {
                    key: String(o.key),
                    value: String(o.value),
                    size: num(o.size),
                    handled: t(`matching.stats.handled.${String(o.handled)}`),
                  })}
                </li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      )}
      {s.truncated === true && (
        <p className="text-sm text-destructive">
          {t('matching.stats.truncated', { stored: num(s.storedCandidates), total: num(s.candidates) })}
        </p>
      )}
    </section>
  );
}

// ------------------------------------------------------------------ group detail
function SideButton({ side, onOpen }: { side: SideDto; onOpen: OpenCell }) {
  const { t } = useTranslation();
  const label = t('matching.rowRef', { sheet: side.sheet, row: String(side.row) });
  return (
    <Button
      size="sm"
      variant="link"
      className="h-auto p-0"
      aria-label={t('quality.goToCell', { location: label })}
      onClick={() => {
        onOpen({ fileId: side.fileId, worksheetId: side.worksheetId, ref: side.ref });
      }}
    >
      <Crosshair aria-hidden />
      <bdi>{label}</bdi>
    </Button>
  );
}

function CandidateCard({
  c,
  profile,
  onOpen,
  onDecide,
  busy,
}: {
  c: CandidateDto;
  profile: MatchingProfileDto | undefined;
  onOpen: OpenCell;
  onDecide: (action: 'confirm_pair' | 'reject_pair' | 'reset_pair', candidateId: string) => void;
  busy: boolean;
}) {
  const { t } = useTranslation();
  const left = useWorksheetDetail(c.left.worksheetId);
  const right = useWorksheetDetail(c.right.worksheetId);
  const header = (cols: typeof left.data, col: number) => {
    const h = cols?.columns.find((x) => x.index === col);
    return h ? (h.header ? `${h.letter} · ${h.header}` : h.letter) : String(col);
  };
  return (
    <article className="space-y-2 rounded-md border p-3" aria-label={t('matching.group.candidate')}>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <SideButton side={c.left} onOpen={onOpen} />
        <span aria-hidden>↔</span>
        <SideButton side={c.right} onOpen={onOpen} />
        <Badge variant={CLASS_VARIANT[c.classification]}>{t(`matching.class.${c.classification}`)}</Badge>
        <span dir="ltr" className="tabular-nums">
          {c.score.toFixed(1)}
        </span>
        <span className="text-muted-foreground">
          {t('matching.group.coverage', { pct: pct(c.coverage) })}
        </span>
        <Badge variant="outline">{t(`matching.duplicateKind.${c.duplicateKind}`)}</Badge>
        {c.status !== 'candidate' && (
          <Badge variant="secondary">{t(`matching.candidateStatus.${c.status}`)}</Badge>
        )}
      </div>
      {c.flags.length > 0 && (
        <ul className="flex flex-wrap gap-1">
          {c.flags.map((f) => {
            const [code, col] = f.split(':');
            return (
              <li key={f}>
                <Badge variant={code === 'CONFLICT' ? 'destructive' : 'outline'}>
                  {t(`matching.flag.${code ?? f}`, { col: col ? header(left.data, Number(col)) : '' })}
                </Badge>
              </li>
            );
          })}
        </ul>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <caption className="sr-only">{t('matching.group.reasons')}</caption>
          <thead>
            <tr className="border-b">
              {(['field', 'left', 'right', 'comparator', 'similarity', 'contribution'] as const).map((h) => (
                <th key={h} scope="col" className="py-1 text-start font-medium">
                  {t(`matching.reason.col.${h}`)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {c.reasons.map((r) => {
              const rule = profile?.rules.find((x) => x.sourceCol === r.sourceCol);
              return (
                <tr key={r.sourceCol} className="border-b">
                  <th scope="row" className="py-1 pe-2 text-start font-normal">
                    <bdi>{header(left.data, r.sourceCol)}</bdi>
                    {!profile || profile.targetWorksheetId === null ? null : (
                      <span className="text-muted-foreground">
                        {' ↔ '}
                        <bdi>{header(right.data, r.targetCol)}</bdi>
                      </span>
                    )}
                    {rule?.conflictPolicy === 'conflict_if_different' && (
                      <span className="sr-only">{t('matching.rules.conflict')}</span>
                    )}
                  </th>
                  <td className="py-1 pe-2">
                    {r.left ? (
                      <bdi>{r.left}</bdi>
                    ) : (
                      <span className="text-muted-foreground">{t('quality.empty')}</span>
                    )}
                  </td>
                  <td className="py-1 pe-2">
                    {r.right ? (
                      <bdi>{r.right}</bdi>
                    ) : (
                      <span className="text-muted-foreground">{t('quality.empty')}</span>
                    )}
                  </td>
                  <td className="py-1 pe-2">{t(`matching.comparator.${r.comparator}`)}</td>
                  <td className="py-1 pe-2">
                    {r.present && r.rawSimilarity != null ? (
                      <span dir="ltr" className="tabular-nums">
                        {pct(r.rawSimilarity)}
                      </span>
                    ) : null}{' '}
                    <span className="text-muted-foreground">{t(`matching.reasonKey.${r.reasonKey}`)}</span>
                  </td>
                  <td className="py-1 tabular-nums" dir="ltr">
                    {r.present ? r.contribution.toFixed(1) : '—'}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="flex flex-wrap gap-2">
        {c.status === 'candidate' ? (
          <>
            <Button
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={() => {
                onDecide('confirm_pair', c.id);
              }}
            >
              <Check aria-hidden />
              {t('matching.decision.confirm')}
            </Button>
            <Button
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={() => {
                onDecide('reject_pair', c.id);
              }}
            >
              <X aria-hidden />
              {t('matching.decision.reject')}
            </Button>
          </>
        ) : (
          <Button
            size="sm"
            variant="ghost"
            disabled={busy}
            onClick={() => {
              onDecide('reset_pair', c.id);
            }}
          >
            <RotateCcw aria-hidden />
            {t('matching.decision.reset')}
          </Button>
        )}
      </div>
    </article>
  );
}

function GroupDialog({
  workspaceId,
  groupId,
  profile,
  readOnly,
  onOpen,
  onClose,
}: {
  workspaceId: string;
  groupId: string | null;
  profile: MatchingProfileDto | undefined;
  readOnly: boolean;
  onOpen: OpenCell;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const detail = useGroupDetail(workspaceId, groupId);
  const decide = useDecideGroup(workspaceId);
  const g = detail.data?.group;
  const changed = new Set(detail.data?.changedRecords ?? []);
  const blocked = changed.size > 0; // records changed after the run: only labels (ignore/reopen)
  const [merging, setMerging] = useState(false);
  const act = (
    action:
      'ignore' | 'reopen' | 'confirm_pair' | 'reject_pair' | 'reset_pair' | 'keep_both' | 'choose_primary',
    candidateId?: string,
    recordUid?: string,
  ) => {
    if (groupId)
      decide.mutate({
        groupId,
        body: { action, candidateId: candidateId ?? null, recordUid: recordUid ?? null },
      });
  };
  return (
    <Dialog
      open={groupId !== null}
      onOpenChange={(o) => {
        if (!o) onClose();
      }}
    >
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-4xl">
        <DialogTitle>{t('matching.group.title')}</DialogTitle>
        <DialogDescription>{t('matching.group.hint')}</DialogDescription>
        <ProblemMessage error={detail.error ?? decide.error} />
        {detail.isPending && <p role="status">{t('workspaces.loading')}</p>}
        {g && detail.data && (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <Badge variant={CLASS_VARIANT[g.classification]}>
                {t(`matching.class.${g.classification}`)}
              </Badge>
              <Badge variant="outline">{t(`matching.groupType.${g.groupType}`)}</Badge>
              <span>{t(`matching.groupStatus.${g.status}`)}</span>
              {g.cohesion === 'low_cohesion' && (
                <Badge variant="destructive">
                  {t('matching.cohesion.low', { score: g.minPairScore.toFixed(1) })}
                </Badge>
              )}
            </div>
            {!readOnly && (
              <div className="flex flex-wrap gap-2">
                {g.status === 'open' && (
                  <>
                    <Button
                      size="sm"
                      disabled={decide.isPending || blocked}
                      onClick={() => {
                        setMerging(true);
                      }}
                    >
                      <Merge aria-hidden />
                      {t('matching.decision.merge')}
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={decide.isPending || blocked}
                      onClick={() => {
                        act('keep_both');
                      }}
                    >
                      <Copy aria-hidden />
                      {t('matching.decision.keepBoth')}
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={decide.isPending}
                      onClick={() => {
                        act('ignore');
                      }}
                    >
                      <EyeOff aria-hidden />
                      {t('matching.decision.ignore')}
                    </Button>
                  </>
                )}
                {(g.status === 'ignored' || g.status === 'kept_both') && (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={decide.isPending}
                    onClick={() => {
                      act('reopen');
                    }}
                  >
                    <RotateCcw aria-hidden />
                    {t('matching.decision.reopen')}
                  </Button>
                )}
              </div>
            )}
            {blocked && !readOnly && (
              <p
                role="alert"
                className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/10 p-2 text-sm"
              >
                <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
                {t('matching.stale.changedRecords')}
              </p>
            )}
            {g.status === 'resolved' && <p className="text-sm">{t('matching.decision.merged')}</p>}
            {g.cohesion === 'low_cohesion' && (
              <p className="text-sm text-destructive">{t('matching.cohesion.lowHint')}</p>
            )}
            {g.groupType !== 'pair' && (
              <p className="text-sm text-destructive">{t('matching.group.ambiguous')}</p>
            )}
            {readOnly && <p className="text-sm text-muted-foreground">{t('matching.group.readOnly')}</p>}
            <p className="text-sm text-muted-foreground">{t('matching.decision.note')}</p>
            {detail.data.candidates.map((c) => (
              <CandidateCard
                key={c.id}
                c={c}
                profile={profile}
                onOpen={onOpen}
                busy={decide.isPending || readOnly || blocked}
                onDecide={(action, id) => {
                  act(action, id);
                }}
              />
            ))}
            <RecordsTable
              records={detail.data.records}
              primaryUid={g.primaryRecordUid}
              changed={changed}
              canChoose={!readOnly && !blocked && g.status !== 'resolved' && !decide.isPending}
              onChoose={(uid) => {
                act('choose_primary', undefined, uid);
              }}
            />
            {merging && (
              <MergeDialog
                workspaceId={workspaceId}
                detail={detail.data}
                open={merging}
                onClose={() => {
                  setMerging(false);
                }}
              />
            )}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

function RecordsTable({
  records,
  primaryUid,
  changed,
  canChoose,
  onChoose,
}: {
  records: NonNullable<ReturnType<typeof useGroupDetail>['data']>['records'];
  primaryUid: string | null;
  changed: ReadonlySet<string>;
  canChoose: boolean;
  onChoose: (recordUid: string) => void;
}) {
  const { t } = useTranslation();
  const sheet = useWorksheetDetail(records[0]?.worksheetId ?? '');
  const width = Math.max(0, ...records.map((r) => r.values.length));
  if (records.length === 0) return null;
  return (
    <details open>
      <summary className="cursor-pointer text-sm font-medium">{t('matching.group.records')}</summary>
      <div className="overflow-x-auto">
        <table className="mt-2 w-full text-sm">
          <caption className="sr-only">{t('matching.group.records')}</caption>
          <thead>
            <tr className="border-b">
              <th scope="col" className="py-1 text-start font-medium">
                {t('matching.group.row')}
              </th>
              {Array.from({ length: width }, (_, i) => (
                <th key={i} scope="col" className="py-1 text-start font-medium">
                  {sheet.data?.columns.find((c) => c.index === i + 1)?.letter ?? String(i + 1)}
                </th>
              ))}
              <th scope="col" className="py-1 text-start font-medium">
                {t('matching.decision.primaryCol')}
              </th>
            </tr>
          </thead>
          <tbody>
            {records.map((r) => (
              <tr key={r.recordUid} className="border-b">
                <th scope="row" className="py-1 pe-2 text-start font-normal tabular-nums">
                  {r.row}
                  {changed.has(r.recordUid) && (
                    <Badge variant="outline" className="ms-1 border-warning text-warning">
                      {t('matching.stale.changedRow')}
                    </Badge>
                  )}
                </th>
                {Array.from({ length: width }, (_, i) => (
                  <td key={i} className="py-1 pe-2">
                    <ValueText cell={r.values[i]} />
                  </td>
                ))}
                <td className="py-1">
                  {r.recordUid === primaryUid ? (
                    <Badge>
                      <Star aria-hidden />
                      {t('matching.decision.primary')}
                    </Badge>
                  ) : (
                    canChoose && (
                      <Button
                        size="sm"
                        variant="outline"
                        aria-label={t('matching.decision.choosePrimaryRow', { row: String(r.row) })}
                        onClick={() => {
                          onChoose(r.recordUid);
                        }}
                      >
                        {t('matching.decision.choosePrimary')}
                      </Button>
                    )
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

// ------------------------------------------------------------------ groups list
function GroupRow({ g, onShow }: { g: MatchGroupDto; onShow: () => void }) {
  const { t } = useTranslation();
  const b = g.best;
  return (
    <tr className="border-b">
      <td className="py-2 pe-2">
        <Badge variant={CLASS_VARIANT[g.classification]}>{t(`matching.class.${g.classification}`)}</Badge>
      </td>
      <td className="py-2 pe-2 tabular-nums" dir="ltr">
        {g.maxScore.toFixed(1)}
      </td>
      <td className="py-2 pe-2">{t(`matching.groupType.${g.groupType}`)}</td>
      <td className="py-2 pe-2">
        {b && (
          <bdi>
            {t('matching.pairText', {
              left: t('matching.rowRef', { sheet: b.left.sheet, row: String(b.left.row) }),
              right: t('matching.rowRef', { sheet: b.right.sheet, row: String(b.right.row) }),
            })}
          </bdi>
        )}
        {g.candidateCount > 1 && (
          <span className="text-muted-foreground">
            {' '}
            {t('matching.group.more', { count: g.candidateCount - 1 })}
          </span>
        )}
      </td>
      <td className="py-2 pe-2">{t(`matching.groupStatus.${g.status}`)}</td>
      <td className="py-2">
        <Button size="sm" variant="outline" onClick={onShow}>
          {t('matching.group.show')}
        </Button>
      </td>
    </tr>
  );
}

export function ResultsSection({
  workspaceId,
  run,
  profile,
  onOpen,
  onRerun,
  rerunBusy = false,
}: {
  workspaceId: string;
  run: MatchingRunDto;
  profile: MatchingProfileDto | undefined;
  onOpen: OpenCell;
  /** Results are stale (records changed after the run): start the same profile again. */
  onRerun?: () => void;
  rerunBusy?: boolean;
}) {
  const { t } = useTranslation();
  const base = useId();
  const [filters, setFilters] = useState<GroupFilters>({});
  const [groupId, setGroupId] = useState<string | null>(null);
  const counts = useGroupCounts(workspaceId, run.id);
  const groups = useGroups(workspaceId, run.id, filters);
  const items = groups.data?.pages.flatMap((p) => p.items) ?? [];
  const c = counts.data;
  const toggle = <K extends keyof GroupFilters>(k: K, v: GroupFilters[K]) => {
    setFilters({ ...filters, [k]: filters[k] === v ? undefined : v });
  };
  return (
    <section className="space-y-4" aria-labelledby={`${base}-title`}>
      <h2 id={`${base}-title`} className="text-base font-semibold">
        {t('matching.results.title')}
      </h2>
      <SimilarityWarning />
      <BlockingStats run={run} />
      {run.stale && run.status === 'completed' && (
        <div
          role="alert"
          className="flex flex-wrap items-start justify-between gap-3 rounded-md border border-warning/50 bg-warning/10 p-3 text-sm"
        >
          <div className="flex items-start gap-2">
            <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
            <div className="space-y-1">
              <p className="font-medium">{t('matching.stale.title')}</p>
              {(run.staleReasons ?? []).map((r) => (
                <p key={r}>{t(`matching.stale.${r}`)}</p>
              ))}
              <p className="text-muted-foreground">{t('matching.stale.hint')}</p>
            </div>
          </div>
          {onRerun && (
            <Button size="sm" disabled={rerunBusy} onClick={onRerun}>
              <RotateCcw aria-hidden />
              {t('matching.stale.rerun')}
            </Button>
          )}
        </div>
      )}
      {run.status === 'superseded' && (
        <p className="text-sm text-muted-foreground">{t('matching.results.superseded')}</p>
      )}
      {c && (
        <div className="space-y-2">
          <CountsBar
            label={t('matching.counts.byClass')}
            items={CLASSES.map((k) => ({
              key: k,
              label: t(`matching.class.${k}`),
              count: c.byClassification[k] ?? 0,
              variant: CLASS_VARIANT[k],
              selected: filters.classification === k,
              onSelect: () => {
                toggle('classification', k);
              },
            }))}
          />
          <CountsBar
            label={t('matching.counts.byType')}
            items={GROUP_TYPES.filter((k) => (c.byGroupType[k] ?? 0) > 0).map((k) => ({
              key: k,
              label: t(`matching.groupType.${k}`),
              count: c.byGroupType[k] ?? 0,
              selected: filters.groupType === k,
              onSelect: () => {
                toggle('groupType', k);
              },
            }))}
          />
          <CountsBar
            label={t('matching.counts.byStatus')}
            items={STATUSES.map((k) => ({
              key: k,
              label: t(`matching.groupStatus.${k}`),
              count: c.byStatus[k] ?? 0,
              selected: filters.status === k,
              onSelect: () => {
                toggle('status', k);
              },
            }))}
          />
        </div>
      )}
      <ProblemMessage error={counts.error ?? groups.error} />
      {groups.isPending && <p role="status">{t('workspaces.loading')}</p>}
      {groups.data && items.length === 0 && (
        <p className="text-sm text-muted-foreground">{t('matching.results.none')}</p>
      )}
      {items.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <caption className="sr-only">{t('matching.results.title')}</caption>
            <thead>
              <tr className="border-b">
                {(['class', 'score', 'type', 'pair', 'status'] as const).map((h) => (
                  <th key={h} scope="col" className="py-2 text-start font-medium">
                    {t(`matching.results.col.${h}`)}
                  </th>
                ))}
                <th scope="col">
                  <span className="sr-only">{t('quality.actions')}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {items.map((g) => (
                <GroupRow
                  key={g.id}
                  g={g}
                  onShow={() => {
                    setGroupId(g.id);
                  }}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {groups.hasNextPage && (
        <Button
          variant="outline"
          disabled={groups.isFetchingNextPage}
          onClick={() => {
            void groups.fetchNextPage();
          }}
        >
          {t('quality.loadMore')}
        </Button>
      )}
      <GroupDialog
        workspaceId={workspaceId}
        groupId={groupId}
        profile={profile}
        readOnly={run.status !== 'completed'}
        onOpen={(target) => {
          setGroupId(null);
          onOpen(target);
        }}
        onClose={() => {
          setGroupId(null);
        }}
      />
    </section>
  );
}
