import {
  Activity,
  Download,
  FileSpreadsheet,
  FolderOpen,
  GitCompareArrows,
  ScrollText,
  ShieldCheck,
  Sparkles,
  SpellCheck,
  type LucideIcon,
} from 'lucide-react';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { cn } from '@/lib/utils';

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

const ICONS: Record<Page, LucideIcon> = {
  workspaces: FolderOpen,
  files: FileSpreadsheet,
  cleaning: Sparkles,
  validation: SpellCheck,
  matching: GitCompareArrows,
  exports: Download,
  audit: ScrollText,
  system: Activity,
};

export function AppShell({
  children,
  page,
  onNavigate,
  wide = false,
  workspaceName,
}: {
  children: ReactNode;
  page: Page;
  onNavigate: (page: Page) => void;
  /** Full-width content (the grid editor). */
  wide?: boolean;
  /** The open workspace, shown in the header so the context is always visible. */
  workspaceName?: string | null;
}) {
  const { t } = useTranslation();
  const width = wide ? 'max-w-[1600px]' : 'max-w-6xl';
  return (
    <div className="min-h-screen bg-muted/40">
      <header className="sticky top-0 z-30 border-b bg-background/95 shadow-xs backdrop-blur supports-[backdrop-filter]:bg-background/80">
        <div className={cn('mx-auto flex items-center justify-between gap-3 px-4 pt-3 sm:px-6', width)}>
          <div className="flex min-w-0 items-center gap-3">
            <span
              className="grid size-9 shrink-0 place-items-center rounded-lg bg-primary text-primary-foreground"
              aria-hidden
            >
              <ShieldCheck className="size-5" />
            </span>
            <div className="min-w-0">
              <p className="text-base leading-tight font-semibold" dir="ltr">
                {t('app.name')}
              </p>
              <p className="hidden truncate text-xs text-muted-foreground sm:block">{t('app.tagline')}</p>
            </div>
          </div>
          <div className="flex min-w-0 items-center gap-2">
            {workspaceName && (
              <span
                className="hidden max-w-56 truncate rounded-full border bg-background px-3 py-1 text-xs md:inline-block"
                title={workspaceName}
              >
                <span className="text-muted-foreground">{t('nav.workspace')}: </span>
                <bdi className="font-medium">{workspaceName}</bdi>
              </span>
            )}
            <LanguageSwitcher />
          </div>
        </div>
        <nav aria-label={t('nav.label')} className={cn('mx-auto px-2 sm:px-4', width)}>
          <ul className="-mb-px flex gap-1 overflow-x-auto px-2 pt-2 [scrollbar-width:none]">
            {PAGES.map((p) => {
              const Icon = ICONS[p];
              const current = page === p;
              return (
                <li key={p} className="shrink-0">
                  <button
                    type="button"
                    aria-current={current ? 'page' : undefined}
                    className={cn(
                      'inline-flex h-9 items-center gap-1.5 rounded-t-md border-b-2 px-3 text-sm whitespace-nowrap transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring',
                      current
                        ? 'border-primary font-medium text-foreground'
                        : 'border-transparent text-muted-foreground hover:bg-muted hover:text-foreground',
                    )}
                    onClick={() => {
                      onNavigate(p);
                    }}
                  >
                    <Icon className="size-4" aria-hidden />
                    {t(`nav.${p}`)}
                  </button>
                </li>
              );
            })}
          </ul>
        </nav>
      </header>
      <main className={cn('mx-auto px-3 py-5 sm:px-6 sm:py-8', width)}>{children}</main>
    </div>
  );
}
