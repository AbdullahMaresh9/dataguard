import { useMutation } from '@tanstack/react-query';
import { Power } from 'lucide-react';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { shutdownServer } from '@/api/client';
import { Button } from '@/components/ui/button';
import { ProblemMessage } from '@/features/workspaces/ProblemMessage';

/** "Stop server" (ADR-035). Two-step confirmation; afterwards the tab can be closed. */
export function ShutdownServer() {
  const { t } = useTranslation();
  const [confirming, setConfirming] = useState(false);
  const stop = useMutation({ mutationFn: async () => shutdownServer({ throwOnError: true }) });

  if (stop.isSuccess) return <p role="status">{t('system.shutdown.done')}</p>;
  return (
    <div className="space-y-2 border-t pt-4">
      {confirming ? (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm">{t('system.shutdown.confirm')}</span>
          <Button
            size="sm"
            variant="destructive"
            disabled={stop.isPending}
            onClick={() => {
              stop.mutate();
            }}
          >
            {t('system.shutdown.yes')}
          </Button>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => {
              setConfirming(false);
            }}
          >
            {t('system.shutdown.no')}
          </Button>
        </div>
      ) : (
        <Button
          size="sm"
          variant="outline"
          onClick={() => {
            setConfirming(true);
          }}
        >
          <Power aria-hidden />
          {t('system.shutdown.button')}
        </Button>
      )}
      <ProblemMessage error={stop.error} />
    </div>
  );
}
