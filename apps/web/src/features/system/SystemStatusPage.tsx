import { CircleAlert, CircleCheck, LoaderCircle } from 'lucide-react';
import { useTranslation } from 'react-i18next';

import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';

import { ShutdownServer } from './ShutdownServer';
import { useHealth, useSystemInfo } from './useSystemStatus';

function errorText(error: unknown): string {
  if (error instanceof Error) return error.message;
  if (typeof error === 'string') return error;
  return JSON.stringify(error);
}

export function SystemStatusPage() {
  const { t } = useTranslation();
  const health = useHealth();
  const info = useSystemInfo(health.isSuccess);

  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <h1>{t('system.title')}</h1>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        {health.isPending && (
          <p role="status" className="flex items-center gap-2 text-muted-foreground">
            <LoaderCircle className="size-4 animate-spin" aria-hidden />
            {t('system.checking')}
          </p>
        )}

        {health.isError && (
          <Alert variant="destructive">
            <CircleAlert aria-hidden />
            <AlertTitle>{t('system.unreachable')}</AlertTitle>
            <AlertDescription>
              <p>{t('system.unreachableHint')}</p>
              <p>
                {t('system.error')}: <span dir="auto">{errorText(health.error)}</span>
              </p>
              <Button size="sm" variant="outline" className="mt-2" onClick={() => void health.refetch()}>
                {t('system.retry')}
              </Button>
            </AlertDescription>
          </Alert>
        )}

        {health.isSuccess && (
          <>
            <p role="status" className="flex items-center gap-2 font-medium text-success">
              <CircleCheck className="size-4" aria-hidden />
              {t('system.connected')}
            </p>
            <dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-2 text-sm">
              <dt className="text-muted-foreground">{t('system.status')}</dt>
              <dd>{t(`system.statusValue.${health.data.status}`)}</dd>
              <dt className="text-muted-foreground">{t('system.version')}</dt>
              <dd>
                <bdi dir="ltr">{health.data.version}</bdi>
              </dd>
              {info.isSuccess && (
                <>
                  <dt className="text-muted-foreground">{t('system.mode')}</dt>
                  <dd>
                    <bdi dir="ltr">{info.data.mode}</bdi>
                  </dd>
                  <dt className="text-muted-foreground">{t('system.bindHost')}</dt>
                  <dd>
                    <bdi dir="ltr">{info.data.bindHost}</bdi>
                  </dd>
                  <dt className="text-muted-foreground">{t('system.python')}</dt>
                  <dd>
                    <bdi dir="ltr">{info.data.pythonVersion}</bdi>
                  </dd>
                  <dt className="text-muted-foreground">{t('system.sqlite')}</dt>
                  <dd>
                    <bdi dir="ltr">{info.data.sqlite.version}</bdi>
                  </dd>
                  <dt className="text-muted-foreground">{t('system.fts5')}</dt>
                  <dd>
                    <Badge variant={info.data.sqlite.fts5 ? 'secondary' : 'destructive'}>
                      {t(info.data.sqlite.fts5 ? 'system.available' : 'system.missing')}
                    </Badge>
                  </dd>
                  <dt className="text-muted-foreground">{t('system.json')}</dt>
                  <dd>
                    <Badge variant={info.data.sqlite.jsonFunctions ? 'secondary' : 'destructive'}>
                      {t(info.data.sqlite.jsonFunctions ? 'system.available' : 'system.missing')}
                    </Badge>
                  </dd>
                </>
              )}
            </dl>
            {info.isError && (
              <Alert variant="destructive">
                <CircleAlert aria-hidden />
                <AlertDescription dir="auto">{errorText(info.error)}</AlertDescription>
              </Alert>
            )}
            <ShutdownServer />
          </>
        )}
      </CardContent>
    </Card>
  );
}
