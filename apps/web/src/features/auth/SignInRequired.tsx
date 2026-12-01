import { KeyRound } from 'lucide-react';
import { useTranslation } from 'react-i18next';

import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';

/** Shown when the backend answers 401: the page was opened without the one-time link (ADR-035). */
export function SignInRequired() {
  const { t } = useTranslation();
  return (
    <Alert>
      <KeyRound aria-hidden />
      <AlertTitle>
        <h1>{t('auth.required')}</h1>
      </AlertTitle>
      <AlertDescription>
        <p>{t('auth.howTo')}</p>
      </AlertDescription>
    </Alert>
  );
}
