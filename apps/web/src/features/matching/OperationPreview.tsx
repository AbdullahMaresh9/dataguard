import { Check, TriangleAlert } from 'lucide-react';
import { useTranslation } from 'react-i18next';

import type { CellValueDtoOutput, OperationDto } from '@/api/client';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { ValueText } from '@/features/quality/common';
import { cn } from '@/lib/utils';

export type CellState = 'equal' | 'different' | 'missing_left' | 'missing_right' | 'both_missing';

type Cell = CellValueDtoOutput | null | undefined;

const isEmpty = (c: Cell) => !c || c.t === 'z' || (c.t === 's' && (c.raw ?? '').trim() === '');
const content = (c: CellValueDtoOutput): CellValueDtoOutput =>
  c.t === 'f' ? (c.cached ?? { t: 'z', raw: '' }) : c;

/** Same rule as the server (domain/rules/reconcile.py): formulas by cached value, text trimmed. */
export function cellState(left: Cell, right: Cell): CellState {
  const le = isEmpty(left);
  const re = isEmpty(right);
  if (le && re) return 'both_missing';
  if (le) return 'missing_left';
  if (re || !left || !right) return 'missing_right';
  const a = content(left);
  const b = content(right);
  if (a.t === 's' && b.t === 's')
    return (a.raw ?? '').trim() === (b.raw ?? '').trim() ? 'equal' : 'different';
  return a.t === b.t && a.raw === b.raw ? 'equal' : 'different';
}

const SYMBOL: Record<CellState, string> = {
  equal: '=',
  different: '≠',
  missing_left: '∅',
  missing_right: '∅',
  both_missing: '—',
};
const TONE: Record<CellState, string> = {
  equal: 'text-emerald-700 dark:text-emerald-400',
  different: 'text-red-700 dark:text-red-400',
  missing_left: 'text-amber-700 dark:text-amber-400',
  missing_right: 'text-amber-700 dark:text-amber-400',
  both_missing: 'text-muted-foreground',
};
export const ROW_TONE: Record<CellState, string> = {
  equal: '',
  different: 'bg-destructive/5',
  missing_left: 'bg-amber-500/5',
  missing_right: 'bg-amber-500/5',
  both_missing: '',
};

/** Colour + symbol + text: never colour alone (FR-08.04, accessibility). */
export function StateMark({ state }: { state: CellState }) {
  const { t } = useTranslation();
  return (
    <span className={cn('inline-flex items-center gap-1 whitespace-nowrap font-medium', TONE[state])}>
      <span aria-hidden className="font-mono">
        {SYMBOL[state]}
      </span>
      {t(`merge.state.${state}`)}
    </span>
  );
}

/** What approving would change: cells (old -> new), preservation risks, and the approve step. */
export function PreviewPanel({
  op,
  busy,
  onApprove,
  onCancel,
}: {
  op: OperationDto;
  busy: boolean;
  onApprove: () => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const impact = op.impact;
  if (!impact) return null;
  return (
    <section className="space-y-3 rounded-md border p-3" aria-label={t('merge.previewTitle')}>
      <h3 className="text-sm font-semibold">{t('merge.previewTitle')}</h3>
      <p className="text-sm">{t('merge.cellsChanged', { count: impact.cellsChanged })}</p>
      {op.destructive && (
        <Alert variant="destructive">
          <TriangleAlert aria-hidden />
          <AlertTitle>{t('merge.destructive')}</AlertTitle>
        </Alert>
      )}
      {(op.risks ?? []).length > 0 && (
        <Alert>
          <TriangleAlert aria-hidden />
          <AlertTitle>{t('merge.risks')}</AlertTitle>
          <AlertDescription>
            <ul className="list-disc ps-5">
              {(op.risks ?? []).map((r) => (
                <li key={`${r.code}:${String(r.row)}:${String(r.col)}`}>
                  {t(r.reasonKey, { defaultValue: r.code })}
                </li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <caption className="sr-only">{t('merge.previewTitle')}</caption>
          <thead>
            <tr className="border-b">
              {(['cell', 'old', 'new'] as const).map((h) => (
                <th key={h} scope="col" className="py-1 text-start font-medium">
                  {t(`merge.col.${h}`)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {impact.sample.map((c) => (
              <tr key={`${c.location.recordUid}:${String(c.location.col)}`} className="border-b">
                <th scope="row" className="py-1 pe-2 text-start font-normal">
                  <bdi>
                    {c.location.sheet}!{c.location.ref}
                  </bdi>
                </th>
                <td className="py-1 pe-2 line-through decoration-destructive/60">
                  <ValueText cell={c.oldValue} />
                </td>
                <td className="py-1 pe-2 font-medium">
                  <ValueText cell={c.newValue} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {impact.sample.length < impact.cellsChanged && (
        <p className="text-xs text-muted-foreground">
          {t('merge.sampleMore', { shown: impact.sample.length, total: impact.cellsChanged })}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button disabled={busy} onClick={onApprove}>
          <Check aria-hidden />
          {t('merge.approve')}
        </Button>
        <Button variant="outline" disabled={busy} onClick={onCancel}>
          {t('merge.cancel')}
        </Button>
      </div>
    </section>
  );
}
