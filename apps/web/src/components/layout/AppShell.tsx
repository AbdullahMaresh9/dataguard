import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { Button } from '@/components/ui/button';

import { LanguageSwitcher } from './LanguageSwitcher';

/** Pages that exist so far. Navigation entries are added only when the module is implemented. */
export const PAGES = [
  'workspaces',
  'files',
  'cleaning',
  'validation',
  'matching',
  'exports',
  'audit',
  'system',
] as const;
export type Page = (typeof PAGES)[number];

export function AppShell({
  children,
  page,
  onNavigate,
  wide = false,
}: {
  children: ReactNode;
  page: Page;
  onNavigate: (page: Page) => void;
  /** Full-width content (the grid editor). */
  wide?: boolean;
}) {
  const { t } = useTranslation();
  return (
    <div className="min-h-screen bg-muted/40">
      <header className="border-b bg-background">
        <div className="mx-auto flex max-w-5xl items-center justify-between gap-4 px-6 py-3">
          <div>
            <p className="text-base font-semibold" dir="ltr">
              {t('app.name')}
            </p>
            <p className="text-sm text-muted-foreground">{t('app.tagline')}</p>
          </div>
          <LanguageSwitcher />
        </div>
        <nav aria-label={t('nav.label')} className="mx-auto flex max-w-5xl flex-wrap gap-1 px-6 pb-2">
          {PAGES.map((p) => (
            <Button
              key={p}
              size="sm"
              variant={page === p ? 'secondary' : 'ghost'}
              aria-current={page === p ? 'page' : undefined}
              onClick={() => {
                onNavigate(p);
              }}
            >
              {t(`nav.${p}`)}
            </Button>
          ))}
        </nav>
      </header>
      <main className={wide ? 'mx-auto max-w-[1600px] px-4 py-6' : 'mx-auto max-w-5xl px-6 py-8'}>
        {children}
      </main>
    </div>
  );
}
