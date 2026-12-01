import { CircleCheck, CircleX, LoaderCircle } from 'lucide-react';
import { useTranslation } from 'react-i18next';

import { Button } from '@/components/ui/button';

import { ProblemMessage } from './ProblemMessage';
import { isTerminal, useCancelJob, useJob } from './useWorkspaces';

interface IntegrityResult {
  ok: boolean;
  sqliteIntegrityOk: boolean;
  foreignKeyViolations: number;
  auditChain: { valid: boolean; checked: number; firstBrokenSeq: number | null };
}

function asResult(value: unknown): IntegrityResult | null {
  if (typeof value !== 'object' || value === null || !('ok' in value)) return null;
  return value as IntegrityResult;
}

/** Live status of a workspace integrity-check job (polling GET /jobs/{id}). */
export function IntegrityCheckPanel({ jobId }: { jobId: string }) {
  const { t } = useTranslation();
  const job = useJob(jobId);
  const cancel = useCancelJob();
  const data = job.data;

  if (job.isError) return <ProblemMessage error={job.error} />;
  if (!data) return null;

  const result = asResult(data.result);
  return (
    <div className="space-y-2 rounded-md border p-3 text-sm" aria-live="polite">
      {!isTerminal(data) && (
        <div className="flex items-center gap-3">
          <LoaderCircle className="size-4 animate-spin" aria-hidden />
          <span>
            {t('workspaces.integrity.running')} <bdi dir="ltr">{Math.round(data.progress * 100)}%</bdi>
          </span>
          {data.cancellable && (
            <Button
              size="xs"
              variant="outline"
              disabled={data.status === 'cancelling' || cancel.isPending}
              onClick={() => {
                cancel.mutate(jobId);
              }}
            >
              {t('workspaces.integrity.cancel')}
            </Button>
          )}
        </div>
      )}
      {data.status === 'cancelled' && <p>{t('workspaces.integrity.cancelled')}</p>}
      {data.status === 'interrupted' && <p>{t('errors.job.interrupted')}</p>}
      {data.status === 'failed' && <ProblemMessage error={data.error} />}
      {data.status === 'succeeded' && result && (
        <div className="space-y-1">
          <p className="flex items-center gap-2 font-medium">
            {result.ok ? (
              <CircleCheck className="size-4 text-emerald-600" aria-hidden />
            ) : (
              <CircleX className="size-4 text-destructive" aria-hidden />
            )}
            {result.ok ? t('workspaces.integrity.ok') : t('workspaces.integrity.problems')}
          </p>
          <ul className="list-inside list-disc text-muted-foreground">
            <li>
              {result.sqliteIntegrityOk ? t('workspaces.integrity.dbOk') : t('workspaces.integrity.dbBad')}
            </li>
            <li>{t('workspaces.integrity.fk', { count: result.foreignKeyViolations })}</li>
            <li>
              {result.auditChain.valid
                ? t('workspaces.integrity.chainOk', { count: result.auditChain.checked })
                : t('workspaces.integrity.chainBad', { seq: result.auditChain.firstBrokenSeq })}
            </li>
          </ul>
        </div>
      )}
      <ProblemMessage error={cancel.error} />
    </div>
  );
}
