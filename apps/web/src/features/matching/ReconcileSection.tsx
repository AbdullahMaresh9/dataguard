import { ChevronDown, ChevronUp, Scale } from 'lucide-react';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { MatchingRunDto, OperationDto, ReconciliationSessionDto, ReconItemViewDto } from '@/api/client';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { NativeSelect } from '@/components/ui/native-select';
import { CountsBar, ValueText } from '@/features/quality/common';
import { ProblemMessage } from '@/features/workspaces/ProblemMessage';

import { PreviewPanel, ROW_TONE, StateMark, type CellState } from './OperationPreview';
import {
  useCreateReconciliation,
  useOperationFlow,
  useReconItems,
  useRunReconciliation,
  useSetItemStatus,
  type ItemFilters,
} from './useReconciliation';

const CATEGORIES = [
  'partial',
  'conflict',
  'missing_fields',
  'duplicate',
  'only_source',
  'only_target',
  'identical',
] as const;
const ITEM_STATUSES = ['open', 'applied', 'skipped', 'resolved'] as const;
type Variant = 'default' | 'secondary' | 'destructive' | 'outline';
const CATEGORY_VARIANT: Record<string, Variant> = {
  identical: 'default',
  partial: 'secondary',
  missing_fields: 'secondary',
  conflict: 'destructive',
  duplicate: 'outline',
  only_source: 'outline',
  only_target: 'outline',
};
const COPYABLE: ReadonlySet<CellState> = new Set(['different', 'missing_left', 'missing_right']);

/** Side-by-side cell diff of one item, with the per-field choice to copy from the reference record. */
function ItemDiff({
  workspaceId,
  session,
  view,
}: {
  workspaceId: string;
  session: ReconciliationSessionDto;
  view: ReconItemViewDto;
}) {
  const { t } = useTranslation();
  const base = useId();
  const [reference, setReference] = useState<'left' | 'right'>('left');
  const [picked, setPicked] = useState<ReadonlySet<number>>(new Set());
  const [op, setOp] = useState<OperationDto | null>(null);
  const flow = useOperationFlow(workspaceId);
  const status = useSetItemStatus(workspaceId);
  const item = view.item;
  const paired = view.left !== null && view.right !== null;
  const editable = paired && (item.status === 'open' || item.status === 'skipped');
  const busy = flow.preview.isPending || flow.approve.isPending || flow.reject.isPending;
  // Copying writes into the non-reference record: its column is the one sent to the server.
  const writtenCol = (i: number) => {
    const f = session.fields[i];
    return f ? (reference === 'left' ? f.rightCol : f.leftCol) : 0;
  };
  const preview = () => {
    flow.preview.mutate(
      {
        type: 'reconcile_apply',
        workspaceId,
        entries: [
          {
            itemId: item.id,
            referenceSide: reference,
            fields: [...picked].map((i) => ({ col: writtenCol(i), source: 'reference' as const })),
          },
        ],
        reason: null,
      },
      { onSuccess: setOp },
    );
  };
  return (
    <div className="space-y-3 border-t pt-3">
      <ProblemMessage error={flow.preview.error ?? flow.approve.error ?? status.error} />
      {paired ? (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <caption className="sr-only">{t('reconcile.diff')}</caption>
            <thead>
              <tr className="border-b">
                <th scope="col" className="py-1 pe-2 text-start font-medium">
                  {t('merge.col.field')}
                </th>
                <th scope="col" className="py-1 pe-2 text-start font-medium">
                  {t('reconcile.left', { row: String(item.leftRow) })}
                </th>
                <th scope="col" className="py-1 pe-2 text-start font-medium">
                  {t('reconcile.right', { row: String(item.rightRow) })}
                </th>
                <th scope="col" className="py-1 pe-2 text-start font-medium">
                  {t('merge.col.state')}
                </th>
                {editable && (
                  <th scope="col" className="py-1 text-start font-medium">
                    {t('reconcile.copy')}
                  </th>
                )}
              </tr>
            </thead>
            <tbody>
              {session.fields.map((f, i) => {
                const state: CellState = view.states[i] ?? 'both_missing';
                const name = f.header ?? String(f.leftCol);
                return (
                  <tr
                    key={`${String(f.leftCol)}:${String(f.rightCol)}`}
                    className={`border-b ${ROW_TONE[state]}`}
                  >
                    <th scope="row" className="py-1 pe-2 text-start font-medium">
                      <bdi>{name}</bdi>
                    </th>
                    <td className="py-1 pe-2">
                      <ValueText cell={view.left?.values[f.leftCol - 1]} />
                    </td>
                    <td className="py-1 pe-2">
                      <ValueText cell={view.right?.values[f.rightCol - 1]} />
                    </td>
                    <td className="py-1 pe-2">
                      <StateMark state={state} />
                    </td>
                    {editable && (
                      <td className="py-1">
                        {COPYABLE.has(state) && (
                          <input
                            type="checkbox"
                            aria-label={t('reconcile.copyField', { field: name })}
                            checked={picked.has(i)}
                            onChange={(e) => {
                              const next = new Set(picked);
                              if (e.target.checked) next.add(i);
                              else next.delete(i);
                              setPicked(next);
                              setOp(null);
                            }}
                          />
                        )}
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-sm text-muted-foreground">{t('reconcile.singleSide')}</p>
      )}
      {editable && !op && (
        <div className="flex flex-wrap items-end gap-3">
          <label className="space-y-1 text-sm" htmlFor={`${base}-ref`}>
            <span className="block font-medium">{t('reconcile.reference')}</span>
            <NativeSelect
              id={`${base}-ref`}
              value={reference}
              onChange={(e) => {
                setReference(e.target.value === 'right' ? 'right' : 'left');
                setOp(null);
              }}
            >
              <option value="left">{t('reconcile.referenceLeft')}</option>
              <option value="right">{t('reconcile.referenceRight')}</option>
            </NativeSelect>
          </label>
          <Button disabled={busy || picked.size === 0} onClick={preview}>
            {t('merge.preview')}
          </Button>
        </div>
      )}
      {op && (
        <PreviewPanel
          op={op}
          busy={busy}
          onApprove={() => {
            flow.approve.mutate(op, {
              onSettled: () => {
                setOp(null);
                setPicked(new Set());
              },
            });
          }}
          onCancel={() => {
            flow.reject.mutate(op, {
              onSettled: () => {
                setOp(null);
              },
            });
          }}
        />
      )}
      <div className="flex flex-wrap gap-2">
        {item.status === 'open' && (
          <Button
            size="sm"
            variant="outline"
            disabled={status.isPending}
            onClick={() => {
              status.mutate({ itemId: item.id, status: 'skipped' });
            }}
          >
            {t('reconcile.skip')}
          </Button>
        )}
        {item.status === 'skipped' && (
          <Button
            size="sm"
            variant="outline"
            disabled={status.isPending}
            onClick={() => {
              status.mutate({ itemId: item.id, status: 'open' });
            }}
          >
            {t('reconcile.reopen')}
          </Button>
        )}
        {item.status === 'applied' && <p className="text-sm">{t('reconcile.appliedNote')}</p>}
      </div>
    </div>
  );
}

function ItemRow({
  workspaceId,
  session,
  view,
}: {
  workspaceId: string;
  session: ReconciliationSessionDto;
  view: ReconItemViewDto;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const it = view.item;
  const rows = [
    it.leftRow !== null ? t('reconcile.leftRow', { row: String(it.leftRow) }) : null,
    it.rightRow !== null ? t('reconcile.rightRow', { row: String(it.rightRow) }) : null,
  ].filter(Boolean);
  const differing = view.states.filter((s) => s !== 'equal' && s !== 'both_missing').length;
  return (
    <li className="space-y-2 rounded-md border p-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Badge variant={CATEGORY_VARIANT[it.category]}>{t(`reconcile.category.${it.category}`)}</Badge>
        <bdi>{rows.join(' ↔ ')}</bdi>
        {it.score !== null && (
          <span dir="ltr" className="tabular-nums text-muted-foreground">
            {it.score.toFixed(1)}
          </span>
        )}
        {view.states.length > 0 && (
          <span className="text-muted-foreground">{t('reconcile.differing', { count: differing })}</span>
        )}
        <Badge variant="outline">{t(`reconcile.status.${it.status}`)}</Badge>
        <Button
          size="sm"
          variant="ghost"
          aria-expanded={open}
          onClick={() => {
            setOpen(!open);
          }}
        >
          {open ? <ChevronUp aria-hidden /> : <ChevronDown aria-hidden />}
          {t(open ? 'reconcile.hide' : 'reconcile.show')}
        </Button>
      </div>
      {open && <ItemDiff workspaceId={workspaceId} session={session} view={view} />}
    </li>
  );
}

/** FR-08: reconciliation of the two sheets of a completed run, by category, cell by cell. */
export function ReconcileSection({ workspaceId, run }: { workspaceId: string; run: MatchingRunDto }) {
  const { t } = useTranslation();
  const base = useId();
  const [filters, setFilters] = useState<ItemFilters>({ status: 'open' });
  const session = useRunReconciliation(workspaceId, run.id);
  const create = useCreateReconciliation(workspaceId);
  const s = session.data ?? null;
  const items = useReconItems(workspaceId, s?.id ?? null, filters);
  const list = items.data?.pages.flatMap((p) => p.items) ?? [];
  const toggle = <K extends keyof ItemFilters>(k: K, v: ItemFilters[K]) => {
    setFilters({ ...filters, [k]: filters[k] === v ? undefined : v });
  };
  return (
    <section className="space-y-4" aria-labelledby={`${base}-title`}>
      <h2 id={`${base}-title`} className="text-base font-semibold">
        {t('reconcile.title')}
      </h2>
      <p className="text-sm text-muted-foreground">{t('reconcile.intro')}</p>
      <ProblemMessage error={session.error ?? create.error ?? items.error} />
      {session.isPending && <p role="status">{t('workspaces.loading')}</p>}
      {session.data === null && (
        <Button
          disabled={create.isPending || run.status !== 'completed'}
          onClick={() => {
            create.mutate(run.id);
          }}
        >
          <Scale aria-hidden />
          {create.isPending ? t('reconcile.starting') : t('reconcile.start')}
        </Button>
      )}
      {s && (
        <>
          <CountsBar
            label={t('reconcile.byCategory')}
            items={CATEGORIES.filter((k) => (s.categories[k] ?? 0) > 0).map((k) => ({
              key: k,
              label: t(`reconcile.category.${k}`),
              count: s.categories[k] ?? 0,
              variant: CATEGORY_VARIANT[k],
              selected: filters.category === k,
              onSelect: () => {
                toggle('category', k);
              },
            }))}
          />
          <CountsBar
            label={t('reconcile.byStatus')}
            items={ITEM_STATUSES.map((k) => ({
              key: k,
              label: t(`reconcile.status.${k}`),
              count: s.statusCounts[k] ?? 0,
              selected: filters.status === k,
              onSelect: () => {
                toggle('status', k);
              },
            }))}
          />
          {items.data && list.length === 0 && (
            <p className="text-sm text-muted-foreground">{t('reconcile.none')}</p>
          )}
          <ul className="space-y-2" aria-label={t('reconcile.title')}>
            {list.map((v) => (
              <ItemRow key={v.item.id} workspaceId={workspaceId} session={s} view={v} />
            ))}
          </ul>
          {items.hasNextPage && (
            <Button
              variant="outline"
              disabled={items.isFetchingNextPage}
              onClick={() => {
                void items.fetchNextPage();
              }}
            >
              {t('quality.loadMore')}
            </Button>
          )}
        </>
      )}
    </section>
  );
}
