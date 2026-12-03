import { Ban, Info, Trash2, TriangleAlert } from 'lucide-react';
import { useTranslation } from 'react-i18next';

import type { StructureFindingDto, StructureRequestDto } from '@/api/client';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogTitle } from '@/components/ui/dialog';
import { columnLetter } from '@/features/inspector/cellText';
import { ProblemMessage } from '@/features/workspaces/ProblemMessage';

import { useApplyStructure, useStructurePreview } from './useStructure';

export interface StructureTarget extends StructureRequestDto {
  /** Header of the column, for the title ("C · رقم الهوية"). */
  header?: string | null;
}

function finding(f: StructureFindingDto, t: ReturnType<typeof useTranslation>['t']): string {
  return t(f.messageKey, {
    ...f.params,
    defaultValue: t('risk.structure.writer.generic', { code: f.code }),
  });
}

/** Delete whole rows / columns: preview first (what is removed, what moves, what blocks), then an
 *  explicit confirmation. Blocked deletions explain why and cannot be confirmed (ADR-036 amended). */
export function StructureDeleteDialog({
  fileId,
  workspaceId,
  target,
  onClose,
  onStarted,
}: {
  fileId: string;
  workspaceId: string;
  target: StructureTarget | null;
  onClose: () => void;
  onStarted: (jobId: string) => void;
}) {
  const { t } = useTranslation();
  const request = target
    ? { worksheetId: target.worksheetId, axis: target.axis, indexes: target.indexes }
    : null;
  const preview = useStructurePreview(fileId, request);
  const apply = useApplyStructure(workspaceId, fileId);
  const p = preview.data;
  const isRow = target?.axis === 'row';
  const what = target
    ? isRow
      ? t('editor.structure.rowLabel', { row: target.indexes.join('، ') })
      : t(target.header ? 'editor.structure.colLabelHeader' : 'editor.structure.colLabel', {
          col: target.indexes.map(columnLetter).join('، '),
          header: target.header ?? '',
        })
    : '';
  const adjustments = Object.entries(p?.adjustments ?? {}).filter(([, n]) => n > 0);

  return (
    <Dialog
      open={target !== null}
      onOpenChange={(open) => {
        if (!open) {
          apply.reset();
          onClose();
        }
      }}
    >
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl">
        <DialogTitle className="flex items-center gap-2">
          <Trash2 className="size-5 text-destructive" aria-hidden />
          {isRow ? t('editor.structure.titleRow') : t('editor.structure.titleCol')}
        </DialogTitle>
        <DialogDescription>
          <bdi>{what}</bdi> — {t('editor.structure.description')}
        </DialogDescription>

        {preview.isPending && (
          <p className="text-sm text-muted-foreground">{t('editor.structure.checking')}</p>
        )}
        <ProblemMessage error={preview.error} />

        {p && (
          <div className="space-y-3 text-sm">
            {p.blockers.length > 0 && (
              <Alert variant="destructive">
                <Ban aria-hidden />
                <AlertTitle>{t('editor.structure.blockedTitle')}</AlertTitle>
                <AlertDescription>
                  <ul className="list-inside list-disc space-y-1">
                    {p.blockers.map((b) => (
                      <li key={b.code}>{finding(b, t)}</li>
                    ))}
                  </ul>
                </AlertDescription>
              </Alert>
            )}
            <section aria-labelledby="structure-removed" className="rounded-md border p-3">
              <h3 id="structure-removed" className="mb-1 font-medium">
                {t('editor.structure.removedTitle')}
              </h3>
              <p>
                {t('editor.structure.removedCells', { count: p.removed.nonEmptyCells })}
                {isRow && p.removed.records > 0 && (
                  <> · {t('editor.structure.removedRecords', { count: p.removed.records })}</>
                )}
              </p>
              {p.removed.samples.length > 0 && (
                <ul className="mt-2 space-y-1 text-xs text-muted-foreground">
                  {p.removed.samples.map((s) => (
                    <li key={s.index} className="truncate">
                      <span className="font-mono">{isRow ? s.index : columnLetter(s.index)}</span>:{' '}
                      <bdi>{s.values.filter(Boolean).join(' | ') || t('editor.structure.empty')}</bdi>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            {p.warnings.length > 0 && (
              <ul className="space-y-1" aria-label={t('editor.structure.warningsTitle')}>
                {p.warnings.map((w) => (
                  <li key={w.code} className="flex items-start gap-2">
                    <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
                    <span>{finding(w, t)}</span>
                  </li>
                ))}
              </ul>
            )}
            {adjustments.length > 0 && (
              <details className="rounded-md border p-3">
                <summary className="cursor-pointer font-medium">{t('editor.structure.adjustTitle')}</summary>
                <ul className="mt-2 list-inside list-disc text-xs">
                  {adjustments.map(([k, n]) => (
                    <li key={k}>
                      {t(`editor.structure.adjust.${k}`, { count: n, defaultValue: `${k}: ${String(n)}` })}
                    </li>
                  ))}
                </ul>
              </details>
            )}
            {p.canApply && (
              <p className="flex items-start gap-2 text-muted-foreground">
                <Info className="mt-0.5 size-4 shrink-0" aria-hidden />
                {t('editor.structure.undoHint')}
              </p>
            )}
          </div>
        )}
        <ProblemMessage error={apply.error} />
        <DialogFooter>
          <Button variant="ghost" onClick={onClose}>
            {t('editor.structure.cancel')}
          </Button>
          <Button
            variant="destructive"
            disabled={!p?.canApply || apply.isPending || !request}
            onClick={() => {
              if (!request) return;
              apply.mutate(request, {
                onSuccess: (r) => {
                  onStarted(r.jobId);
                  onClose();
                },
              });
            }}
          >
            <Trash2 aria-hidden />
            {isRow ? t('editor.structure.confirmRow') : t('editor.structure.confirmCol')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
