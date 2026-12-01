import { useTranslation } from 'react-i18next';

import { Button } from '@/components/ui/button';
import { SUPPORTED_LANGUAGES } from '@/i18n';

export function LanguageSwitcher() {
  const { t, i18n } = useTranslation();
  return (
    <div role="group" aria-label={t('language.label')} className="flex items-center gap-1">
      {SUPPORTED_LANGUAGES.map((lang) => (
        <Button
          key={lang}
          size="sm"
          variant={i18n.language === lang ? 'secondary' : 'ghost'}
          aria-pressed={i18n.language === lang}
          lang={lang}
          onClick={() => void i18n.changeLanguage(lang)}
        >
          {t(`language.${lang}`)}
        </Button>
      ))}
    </div>
  );
}
