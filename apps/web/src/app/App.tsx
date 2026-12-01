import { QueryClientProvider } from '@tanstack/react-query';
import { useState } from 'react';

import { useSessionStore } from '@/api/session';
import { AppShell, type Page } from '@/components/layout/AppShell';
import { SignInRequired } from '@/features/auth/SignInRequired';
import { FilesPage } from '@/features/files/FilesPage';
import { SystemStatusPage } from '@/features/system/SystemStatusPage';
import { WorkspaceManagerPage } from '@/features/workspaces/WorkspaceManagerPage';

import { createQueryClient } from './queryClient';

export function App() {
  const [queryClient] = useState(createQueryClient);
  const [page, setPage] = useState<Page>('workspaces');
  const unauthorized = useSessionStore((s) => s.unauthorized);
  return (
    <QueryClientProvider client={queryClient}>
      <AppShell page={page} onNavigate={setPage}>
        {unauthorized ? (
          <SignInRequired />
        ) : page === 'workspaces' ? (
          <WorkspaceManagerPage
            onOpenFiles={() => {
              setPage('files');
            }}
          />
        ) : page === 'files' ? (
          <FilesPage />
        ) : (
          <SystemStatusPage />
        )}
      </AppShell>
    </QueryClientProvider>
  );
}
