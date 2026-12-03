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

// The grid editor (AG Grid) and the quality pages are loaded on first use so the app starts fast.
const WorkbookEditor = lazy(() =>
  import('@/features/grid/WorkbookEditor').then((m) => ({ default: m.WorkbookEditor })),
);
const CleaningPage = lazy(() =>
  import('@/features/quality/CleaningPage').then((m) => ({ default: m.CleaningPage })),
);
const ValidationPage = lazy(() =>
  import('@/features/quality/ValidationPage').then((m) => ({ default: m.ValidationPage })),
);
const MatchingPage = lazy(() =>
  import('@/features/matching/MatchingPage').then((m) => ({ default: m.MatchingPage })),
);
const ExportPage = lazy(() =>
  import('@/features/exports/ExportPage').then((m) => ({ default: m.ExportPage })),
);
const AuditPage = lazy(() => import('@/features/audit/AuditPage').then((m) => ({ default: m.AuditPage })));

/** The editor is opened from the files page or from an issue / proposal (with a target cell). */
interface Editing {
  fileId: string;
  target?: { worksheetId: string; ref: string };
}

export function App() {
  const { t } = useTranslation();
  const loadingText = t('workspaces.loading');
  const [queryClient] = useState(createQueryClient);
  const [page, setPage] = useState<Page>('workspaces');
  const [editing, setEditing] = useState<Editing | null>(null);
  const workspace = useActiveWorkspace((s) => s.workspace);
  const unauthorized = useSessionStore((s) => s.unauthorized);
  const showEditor = editing !== null && workspace !== null;
  const openCell = (target: { fileId: string; worksheetId: string; ref: string }) => {
    setEditing({ fileId: target.fileId, target: { worksheetId: target.worksheetId, ref: target.ref } });
  };
  return (
    <QueryClientProvider client={queryClient}>
      <AppShell
        page={page}
        wide={showEditor}
        workspaceName={workspace?.name ?? null}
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
              key={`${editing.fileId}:${editing.target?.worksheetId ?? ''}:${editing.target?.ref ?? ''}`}
              fileId={editing.fileId}
              target={editing.target}
              workspaceId={workspace.id}
              onClose={() => {
                setEditing(null);
              }}
            />
          </Suspense>
        ) : page === 'files' ? (
          <FilesPage
            onOpenEditor={(fileId) => {
              setEditing({ fileId });
            }}
          />
        ) : page === 'cleaning' || page === 'validation' || page === 'matching' ? (
          <Suspense fallback={<p role="status">{loadingText}</p>}>
            {page === 'cleaning' ? (
              <CleaningPage onOpenCell={openCell} />
            ) : page === 'validation' ? (
              <ValidationPage onOpenCell={openCell} />
            ) : (
              <MatchingPage onOpenCell={openCell} />
            )}
          </Suspense>
        ) : page === 'exports' || page === 'audit' ? (
          <Suspense fallback={<p role="status">{loadingText}</p>}>
            {page === 'exports' ? <ExportPage /> : <AuditPage />}
          </Suspense>
        ) : (
          <SystemStatusPage />
        )}
      </AppShell>
    </QueryClientProvider>
  );
}
