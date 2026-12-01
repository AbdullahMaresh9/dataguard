import {
  Archive,
  ArchiveRestore,
  FileSpreadsheet,
  FolderOpen,
  Pencil,
  Plus,
  ShieldCheck,
} from 'lucide-react';
import { useState, type SyntheticEvent } from 'react';
import { useTranslation } from 'react-i18next';

import type { OpenWorkspaceResponse, WorkspaceDto } from '@/api/client';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { useActiveWorkspace } from '@/features/files/activeWorkspace';

import { IntegrityCheckPanel } from './IntegrityCheckPanel';
import { ProblemMessage } from './ProblemMessage';
import {
  useCreateWorkspace,
  useOpenWorkspace,
  useStartIntegrityCheck,
  useUpdateWorkspace,
  useWorkspaceList,
  type StatusFilter,
} from './useWorkspaces';

const FILTERS: StatusFilter[] = ['all', 'active', 'archived', 'missing'];

function formatDate(iso: string | null, lang: string): string {
  if (!iso) return '—';
  return new Intl.DateTimeFormat(lang, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(iso));
}

function statusVariant(status: WorkspaceDto['status']): 'default' | 'secondary' | 'destructive' {
  if (status === 'active') return 'default';
  if (status === 'missing') return 'destructive';
  return 'secondary';
}

function CreateWorkspaceForm() {
  const { t } = useTranslation();
  const [name, setName] = useState('');
  const create = useCreateWorkspace();

  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!name.trim()) return;
    create.mutate(name, {
      onSuccess: () => {
        setName('');
      },
    });
  };

  return (
    <form onSubmit={submit} className="space-y-2" aria-label={t('workspaces.create.title')}>
      <label htmlFor="new-workspace" className="text-sm font-medium">
        {t('workspaces.create.label')}
      </label>
      <div className="flex gap-2">
        <Input
          id="new-workspace"
          dir="auto"
          value={name}
          maxLength={100}
          onChange={(e) => {
            setName(e.target.value);
          }}
          aria-invalid={create.isError || undefined}
        />
        <Button type="submit" disabled={!name.trim() || create.isPending}>
          <Plus aria-hidden />
          {t('workspaces.create.submit')}
        </Button>
      </div>
      <ProblemMessage error={create.error} />
    </form>
  );
}

function WorkspaceRow({ ws, onOpenFiles }: { ws: WorkspaceDto; onOpenFiles?: () => void }) {
  const { t, i18n } = useTranslation();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(ws.name);
  const [opened, setOpened] = useState<OpenWorkspaceResponse | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const update = useUpdateWorkspace();
  const open = useOpenWorkspace();
  const integrity = useStartIntegrityCheck();
  const setActive = useActiveWorkspace((s) => s.setWorkspace);
  const missing = ws.status === 'missing';

  const saveName = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    update.mutate(
      { id: ws.id, body: { name: draft } },
      {
        onSuccess: () => {
          setEditing(false);
        },
      },
    );
  };

  return (
    <li className="space-y-3 py-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          {editing ? (
            <form onSubmit={saveName} className="flex gap-2" aria-label={t('workspaces.rename.title')}>
              <Input
                dir="auto"
                value={draft}
                maxLength={100}
                aria-label={t('workspaces.rename.label')}
                onChange={(e) => {
                  setDraft(e.target.value);
                }}
                autoFocus
              />
              <Button type="submit" size="sm" disabled={!draft.trim() || update.isPending}>
                {t('workspaces.rename.save')}
              </Button>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => {
                  setEditing(false);
                  setDraft(ws.name);
                  update.reset();
                }}
              >
                {t('workspaces.rename.cancel')}
              </Button>
            </form>
          ) : (
            <p className="font-medium" dir="auto">
              {ws.name}
            </p>
          )}
          <p className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <Badge variant={statusVariant(ws.status)}>{t(`workspaces.status.${ws.status}`)}</Badge>
            <span>
              {t('workspaces.createdAt')}: {formatDate(ws.createdAt, i18n.language)}
            </span>
            <span>
              {t('workspaces.lastOpenedAt')}: {formatDate(ws.lastOpenedAt, i18n.language)}
            </span>
          </p>
        </div>
        {!missing && (
          <div className="flex flex-wrap gap-1">
            <Button
              size="sm"
              variant="outline"
              disabled={open.isPending}
              onClick={() => {
                open.mutate(ws.id, {
                  onSuccess: (result) => {
                    setOpened(result);
                    setActive({ id: ws.id, name: ws.name });
                  },
                });
              }}
            >
              <FolderOpen aria-hidden />
              {t('workspaces.actions.open')}
            </Button>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                setEditing(true);
              }}
              disabled={editing}
            >
              <Pencil aria-hidden />
              {t('workspaces.actions.rename')}
            </Button>
            <Button
              size="sm"
              variant="ghost"
              disabled={update.isPending}
              onClick={() => {
                update.mutate({ id: ws.id, body: { archived: ws.status !== 'archived' } });
              }}
            >
              {ws.status === 'archived' ? <ArchiveRestore aria-hidden /> : <Archive aria-hidden />}
              {ws.status === 'archived' ? t('workspaces.actions.unarchive') : t('workspaces.actions.archive')}
            </Button>
            <Button
              size="sm"
              variant="ghost"
              disabled={integrity.isPending}
              onClick={() => {
                integrity.mutate(ws.id, { onSuccess: setJobId });
              }}
            >
              <ShieldCheck aria-hidden />
              {t('workspaces.actions.integrity')}
            </Button>
          </div>
        )}
      </div>
      {missing && <p className="text-sm text-destructive">{t('workspaces.missingHint')}</p>}
      <ProblemMessage error={update.error ?? open.error ?? integrity.error} />
      {opened && (
        <div className="rounded-md border p-3 text-sm" aria-live="polite">
          <p className="font-medium">{t('workspaces.recovery.title')}</p>
          <ul className="list-inside list-disc text-muted-foreground">
            <li>
              {opened.recovery.quickCheckOk
                ? t('workspaces.recovery.quickOk')
                : t('workspaces.recovery.quickBad')}
            </li>
            <li>
              {opened.recovery.migratedFrom && opened.recovery.migratedFrom !== opened.recovery.migratedTo
                ? t('workspaces.recovery.migrated', {
                    from: opened.recovery.migratedFrom,
                    to: opened.recovery.migratedTo,
                  })
                : t('workspaces.recovery.schemaCurrent', { rev: opened.recovery.migratedTo })}
            </li>
            <li>{t('workspaces.recovery.interrupted', { count: opened.recovery.interruptedJobs.length })}</li>
            {opened.recovery.abortedSaves.length > 0 && (
              <li>{t('workspaces.recovery.abortedSaves', { count: opened.recovery.abortedSaves.length })}</li>
            )}
            {opened.recovery.interruptedImports.length > 0 && (
              <li>
                {t('workspaces.recovery.interruptedImports', {
                  count: opened.recovery.interruptedImports.length,
                })}
              </li>
            )}
          </ul>
          {onOpenFiles && (
            <Button size="sm" className="mt-2" onClick={onOpenFiles}>
              <FileSpreadsheet aria-hidden />
              {t('workspaces.recovery.goToFiles')}
            </Button>
          )}
        </div>
      )}
      {jobId && <IntegrityCheckPanel jobId={jobId} />}
    </li>
  );
}

export function WorkspaceManagerPage({ onOpenFiles }: { onOpenFiles?: () => void } = {}) {
  const { t } = useTranslation();
  const [filter, setFilter] = useState<StatusFilter>('all');
  const list = useWorkspaceList(filter);
  const items = list.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <h1>{t('workspaces.title')}</h1>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-6">
        <CreateWorkspaceForm />
        <div role="group" aria-label={t('workspaces.filter.label')} className="flex flex-wrap gap-1">
          {FILTERS.map((f) => (
            <Button
              key={f}
              size="sm"
              variant={filter === f ? 'secondary' : 'ghost'}
              aria-pressed={filter === f}
              onClick={() => {
                setFilter(f);
              }}
            >
              {t(`workspaces.filter.${f}`)}
            </Button>
          ))}
        </div>
        {list.isPending && <p role="status">{t('workspaces.loading')}</p>}
        <ProblemMessage error={list.error} />
        {list.isSuccess && items.length === 0 && (
          <p className="text-sm text-muted-foreground">{t('workspaces.empty')}</p>
        )}
        {items.length > 0 && (
          <>
            <p className="text-sm text-muted-foreground">{t('workspaces.count', { count: items.length })}</p>
            <ul className="divide-y">
              {items.map((ws) => (
                <WorkspaceRow key={ws.id} ws={ws} onOpenFiles={onOpenFiles} />
              ))}
            </ul>
          </>
        )}
        {list.hasNextPage && (
          <Button
            variant="outline"
            disabled={list.isFetchingNextPage}
            onClick={() => void list.fetchNextPage()}
          >
            {t('workspaces.more')}
          </Button>
        )}
      </CardContent>
    </Card>
  );
}
