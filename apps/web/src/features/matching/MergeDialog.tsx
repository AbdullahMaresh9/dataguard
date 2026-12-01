import { useId, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { GroupDetailDto, MergeFieldSourceDto, OperationDto } from '@/api/client';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { NativeSelect } from '@/components/ui/native-select';
import { ValueText } from '@/features/quality/common';
import { ProblemMessage } from '@/features/workspaces/ProblemMessage';

import { cellState, PreviewPanel, ROW_TONE, StateMark, type CellState } from './OperationPreview';
import { useOperationFlow } from './useReconciliation';

type Source = 'primary' | 'secondary' | 'custom';
const NEEDS_CHOICE: ReadonlySet<CellState> = new Set(['different', 'missing_left']);

/** Field-by-field merge into the primary record (FR-07.04, BR-06). Only the primary record's chosen
 *  cells are written; the other record and every other row stay as they are; no row is deleted. */
export function MergeDialog({
  workspaceId,
  detail,
  open,
  onClose,
}: {
  workspaceId: string;
  detail: GroupDetailDto;
  open: boolean;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const base = useId();
  const records = detail.records;
  const sourceSheet = detail.candidates[0]?.left.worksheetId ?? records[0]?.worksheetId ?? '';
  const sheetNames = useMemo(() => {
    const m = new Map<string, string>();
    for (const c of detail.candidates) {
      m.set(c.left.worksheetId, c.left.sheet);
      m.set(c.right.worksheetId, c.right.sheet);
    }
    return m;
  }, [detail.candidates]);
  const [primaryUid, setPrimaryUid] = useState(detail.group.primaryRecordUid ?? records[0]?.recordUid ?? '');
  const [secondaryUid, setSecondaryUid] = useState(
    records.find((r) => r.recordUid !== primaryUid)?.recordUid ?? '',
  );
  const [choice, setChoice] = useState<Record<number, Source>>({});
  const [custom, setCustom] = useState<Record<number, string>>({});
  const [reason, setReason] = useState('');
  const [op, setOp] = useState<OperationDto | null>(null);
  const flow = useOperationFlow(workspaceId);

  const primary = records.find((r) => r.recordUid === primaryUid);
  const secondary = records.find((r) => r.recordUid === secondaryUid);
  const label = (uid: string) => {
    const r = records.find((x) => x.recordUid === uid);
    return r ? t('matching.rowRef', { sheet: sheetNames.get(r.worksheetId) ?? '', row: String(r.row) }) : '';
  };
  const rows = useMemo(() => {
    if (!primary || !secondary) return [];
    const flip = primary.worksheetId !== sourceSheet;
    return detail.fields.map((f) => {
      const pcol = flip ? f.rightCol : f.leftCol;
      const scol = flip ? f.leftCol : f.rightCol;
      const pv = primary.values[pcol - 1];
      const sv = secondary.values[scol - 1];
      return { header: f.header, pcol, scol, pv, sv, state: cellState(pv, sv) };
    });
  }, [detail.fields, primary, secondary, sourceSheet]);
  const unresolved = rows.filter((r) => NEEDS_CHOICE.has(r.state) && !choice[r.pcol]).length;
  // Only a field taken from the secondary record or typed in changes the primary record.
  const changes = rows.filter((r) => choice[r.pcol] === 'secondary' || choice[r.pcol] === 'custom').length;
  const reset = () => {
    setChoice({});
    setCustom({});
    setOp(null);
  };
  const close = () => {
    reset();
    onClose();
  };
  const submit = () => {
    const fieldSources: MergeFieldSourceDto[] = rows
      .filter((r) => choice[r.pcol])
      .map((r) => {
        const source = choice[r.pcol] ?? 'primary';
        return {
          col: r.pcol,
          source,
          secondaryCol: r.scol,
          value: source === 'custom' ? { t: 's', raw: custom[r.pcol] ?? '' } : null,
        };
      });
    flow.preview.mutate(
      {
        type: 'merge_fields',
        workspaceId,
        primaryRecordUid: primaryUid,
        secondaryRecordUid: secondaryUid,
        matchGroupId: detail.group.id,
        fieldSources,
        reason: reason.trim() || null,
      },
      { onSuccess: setOp },
    );
  };
  const busy = flow.preview.isPending || flow.approve.isPending || flow.reject.isPending;
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        if (!o) close();
      }}
    >
      <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-5xl">
        <DialogTitle>{t('merge.title')}</DialogTitle>
        <DialogDescription>{t('merge.hint')}</DialogDescription>
        <ProblemMessage error={flow.preview.error ?? flow.approve.error ?? flow.reject.error} />
        {op ? (
          <PreviewPanel
            op={op}
            busy={busy}
            onApprove={() => {
              flow.approve.mutate(op, {
                onSuccess: close,
                onError: () => {
                  setOp(null); // stale preview: back to the choices to preview again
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
        ) : (
          <div className="space-y-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="space-y-1 text-sm">
                <span className="font-medium">{t('merge.primary')}</span>
                <NativeSelect
                  value={primaryUid}
                  onChange={(e) => {
                    const uid = e.target.value;
                    setPrimaryUid(uid);
                    if (uid === secondaryUid)
                      setSecondaryUid(records.find((r) => r.recordUid !== uid)?.recordUid ?? '');
                    reset();
                  }}
                >
                  {records.map((r) => (
                    <option key={r.recordUid} value={r.recordUid}>
                      {label(r.recordUid)}
                    </option>
                  ))}
                </NativeSelect>
              </label>
              <label className="space-y-1 text-sm">
                <span className="font-medium">{t('merge.secondary')}</span>
                <NativeSelect
                  value={secondaryUid}
                  onChange={(e) => {
                    setSecondaryUid(e.target.value);
                    reset();
                  }}
                >
                  {records
                    .filter((r) => r.recordUid !== primaryUid)
                    .map((r) => (
                      <option key={r.recordUid} value={r.recordUid}>
                        {label(r.recordUid)}
                      </option>
                    ))}
                </NativeSelect>
              </label>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <caption className="sr-only">{t('merge.title')}</caption>
                <thead>
                  <tr className="border-b">
                    {(['field', 'primary', 'secondary', 'state', 'source'] as const).map((h) => (
                      <th key={h} scope="col" className="py-2 pe-2 text-start font-medium">
                        {t(`merge.col.${h}`)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => {
                    const name = r.header ?? String(r.pcol);
                    const chosen = choice[r.pcol];
                    const needs = NEEDS_CHOICE.has(r.state);
                    return (
                      <tr key={r.pcol} className={`border-b ${ROW_TONE[r.state]}`}>
                        <th scope="row" className="py-2 pe-2 text-start font-medium">
                          <bdi>{name}</bdi>
                        </th>
                        <td className="py-2 pe-2">
                          <ValueText cell={r.pv} />
                        </td>
                        <td className="py-2 pe-2">
                          <ValueText cell={r.sv} />
                        </td>
                        <td className="py-2 pe-2">
                          <StateMark state={r.state} />
                        </td>
                        <td className="py-2">
                          {r.state === 'equal' || r.state === 'both_missing' ? (
                            <span className="text-muted-foreground">{t('merge.noChoice')}</span>
                          ) : (
                            <fieldset className="space-y-1">
                              <legend className="sr-only">{t('merge.sourceFor', { field: name })}</legend>
                              <div className="flex flex-wrap gap-x-3 gap-y-1">
                                {(['primary', 'secondary', 'custom'] as const).map((s) => (
                                  <label key={s} className="inline-flex items-center gap-1">
                                    <input
                                      type="radio"
                                      name={`${base}-src-${String(r.pcol)}`}
                                      checked={chosen === s}
                                      onChange={() => {
                                        setChoice({ ...choice, [r.pcol]: s });
                                      }}
                                    />
                                    {t(`merge.source.${s}`)}
                                  </label>
                                ))}
                              </div>
                              {chosen === 'custom' && (
                                <Input
                                  aria-label={t('merge.customLabel', { field: name })}
                                  value={custom[r.pcol] ?? ''}
                                  onChange={(e) => {
                                    setCustom({ ...custom, [r.pcol]: e.target.value });
                                  }}
                                />
                              )}
                              {needs && !chosen && (
                                <p className="text-xs font-medium text-red-700 dark:text-red-400">
                                  {t('merge.choose')}
                                </p>
                              )}
                            </fieldset>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <p role="status" className={unresolved > 0 ? 'text-sm text-destructive' : 'text-sm'}>
              {t('merge.unresolved', { count: unresolved })}
              {unresolved === 0 && changes === 0 && ` ${t('merge.nothing')}`}
            </p>
            <label className="block space-y-1 text-sm">
              <span className="font-medium">{t('merge.reason')}</span>
              <Input
                value={reason}
                maxLength={1000}
                onChange={(e) => {
                  setReason(e.target.value);
                }}
              />
            </label>
            <div className="flex flex-wrap gap-2">
              <Button
                variant="outline"
                disabled={unresolved === 0}
                onClick={() => {
                  const next = { ...choice };
                  for (const r of rows)
                    if (NEEDS_CHOICE.has(r.state) && !next[r.pcol]) next[r.pcol] = 'primary';
                  setChoice(next);
                }}
              >
                {t('merge.keepAll')}
              </Button>
              <Button
                disabled={busy || unresolved > 0 || changes === 0 || !primary || !secondary}
                onClick={submit}
              >
                {t('merge.preview')}
              </Button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
