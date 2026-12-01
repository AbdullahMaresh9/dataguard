import { TriangleAlert } from 'lucide-react';
import { useTranslation } from 'react-i18next';

import type { CellValueDtoInput } from '@/api/client';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogTitle } from '@/components/ui/dialog';

export interface EditRisk {
  code: string;
  level: string;
  reasonKey: string;
  sheet?: string | null;
}

export interface PendingEdit {
  recordUid: string;
  col: number;
  ref: string;
  value: CellValueDtoInput;
  risks: EditRisk[];
  acknowledged?: string[];
}

/** WARN risks reported by the server for an edit (409 CONFIRMATION_REQUIRED): the edit is only
 *  sent again, with the risks acknowledged, after an explicit confirmation. */
export function RiskConfirmDialog({
  pending,
  busy,
  onConfirm,
  onCancel,
}: {
  pending: PendingEdit | null;
  busy: boolean;
  onConfirm: (p: PendingEdit) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const unique = pending ? [...new Map(pending.risks.map((r) => [r.code, r])).values()] : [];
  return (
    <Dialog
      open={pending !== null}
      onOpenChange={(open) => {
        if (!open) onCancel();
      }}
    >
      <DialogContent>
        <DialogTitle className="flex items-center gap-2">
          <TriangleAlert className="size-5 text-warning" aria-hidden />
          {t('editor.risk.title', { ref: pending?.ref ?? '' })}
        </DialogTitle>
        <DialogDescription>{t('editor.risk.description')}</DialogDescription>
        <ul className="list-inside list-disc space-y-1 text-sm">
          {unique.map((r) => (
            <li key={r.code}>{t(r.reasonKey, { defaultValue: r.code })}</li>
          ))}
        </ul>
        <DialogFooter>
          <Button variant="ghost" onClick={onCancel}>
            {t('editor.risk.cancel')}
          </Button>
          <Button
            disabled={busy}
            onClick={() => {
              if (pending) onConfirm(pending);
            }}
          >
            {t('editor.risk.confirm')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
