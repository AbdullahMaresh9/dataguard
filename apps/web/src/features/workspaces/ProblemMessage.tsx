import { CircleAlert } from 'lucide-react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';

import { isProblem } from '@/api/client';
import { Alert, AlertDescription } from '@/components/ui/alert';

export function problemText(error: unknown, t: TFunction): string {
  if (isProblem(error)) return t(error.messageKey, { ...error.params, defaultValue: t('errors.unknown') });
  if (error instanceof TypeError) return t('errors.network');
  return t('errors.unknown');
}

export function ProblemMessage({ error }: { error: unknown }) {
  const { t } = useTranslation();
  if (!error) return null;
  return (
    <Alert variant="destructive">
      <CircleAlert aria-hidden />
      <AlertDescription>
        <p>{problemText(error, t)}</p>
      </AlertDescription>
    </Alert>
  );
}
