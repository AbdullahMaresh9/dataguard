import { QueryClientProvider } from '@tanstack/react-query';
import { lazy, Suspense, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { useSessionStore } from '@/api/session';
import { AppShell, type Page } from '@/components/layout/AppShell';
import { SignInRequired } from '@/features/auth/SignInRequired';
import { FilesPage } from '@/features/files/FilesPage';
import { useActiveWorkspace } from '@/features/files/activeWorkspace';
import { SystemStatusPage } from '@/features/system/SystemStatusPage';
import { WorkspaceManagerPage } from '@/features/workspaces/WorkspaceManagerPage';

import { createQueryClient } from './queryClient';

// The grid editor (AG Grid) is loaded on first use so the rest of the app starts fast.
const WorkbookEditor = lazy(() =>
  import('@/features/grid/WorkbookEditor').then((m) => ({ default: m.WorkbookEditor })),
);

export function App() {
  const { t } = useTranslation();
  const loadingText = t('workspaces.loading');
  const [queryClient] = useState(createQueryClient);
  const [page, setPage] = useState<Page>('workspaces');
  const [editing, setEditing] = useState<string | null>(null);
  const workspace = useActiveWorkspace((s) => s.workspace);
  const unauthorized = useSessionStore((s) => s.unauthorized);
  const showEditor = page === 'files' && editing !== null && workspace !== null;
  return (
    <QueryClientProvider client={queryClient}>
      <AppShell
        page={page}
        wide={showEditor}
        onNavigate={(p) => {
          setEditing(null);
          setPage(p);
        }}
      >
        {unauthorized ? (
          <SignInRequired />
        ) : page === 'workspaces' ? (
          <WorkspaceManagerPage
            onOpenFiles={() => {
              setPage('files');
            }}
          />
        ) : showEditor ? (
          <Suspense fallback={<p role="status">{loadingText}</p>}>
            <WorkbookEditor
              key={editing}
              fileId={editing}
              workspaceId={workspace.id}
              onClose={() => {
                setEditing(null);
              }}
            />
          </Suspense>
        ) : page === 'files' ? (
          <FilesPage onOpenEditor={setEditing} />
        ) : (
          <SystemStatusPage />
        )}
      </AppShell>
    </QueryClientProvider>
  );
}
