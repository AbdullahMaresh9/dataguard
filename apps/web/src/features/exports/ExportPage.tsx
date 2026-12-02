import { CircleAlert, CircleCheck, Download, FolderOpen, Info } from 'lucide-react';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { isProblem, type ExportDto, type SourceFileDto } from '@/api/client';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { NativeSelect } from '@/components/ui/native-select';
import { useActiveWorkspace } from '@/features/files/activeWorkspace';
import { useFileList } from '@/features/files/useFiles';
import { problemText, ProblemMessage } from '@/features/workspaces/ProblemMessage';

import {
  downloadUrl,
  isExportDone,
  useExport,
  useExportFolder,
  useExportList,
  useSetExportFolder,
  useStartExport,
} from './useExports';

type Mode = 'download' | 'export_folder';
const EXPORTABLE: ReadonlySet<SourceFileDto['status']> = new Set(['analyzed', 'has_issues', 'processed']);
const STATUS_VARIANT = {
  completed: 'secondary',
  failed: 'destructive',
  cancelled: 'outline',
  queued: 'outline',
  running: 'outline',
  verifying: 'outline',
} as const;

/** XLS leaves as a values-only XLSX (EXCEL_PRESERVATION §7.4); every other format keeps its own. */
const exportFormat = (f: SourceFileDto): 'xlsx' | 'xlsm' | 'csv' => (f.format === 'xls' ? 'xlsx' : f.format);

function formatDate(iso: string | null, lang: string): string {
  if (!iso) return '—';
  return new Intl.DateTimeFormat(lang, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(iso));
}

// ------------------------------------------------------------------ export folder setting
function FolderSetting() {
  const { t } = useTranslation();
  const id = useId();
  const folder = useExportFolder();
  const save = useSetExportFolder();
  const [draft, setDraft] = useState<string | null>(null);
  if (folder.isPending) return <p role="status">{t('workspaces.loading')}</p>;
  if (folder.error) return <ProblemMessage error={folder.error} />;
  const editing = draft !== null;
  return (
    <section aria-labelledby={`${id}-h`} className="space-y-2">
      <h2 id={`${id}-h`} className="text-sm font-semibold">
        {t('export.folder.title')}
      </h2>
      {!editing ? (
        <div className="flex flex-wrap items-center gap-2">
          <FolderOpen aria-hidden className="size-4 text-muted-foreground" />
          <bdi dir="ltr" className="break-all font-mono text-sm" data-testid="export-folder-path">
            {folder.data.path}
          </bdi>
          {folder.data.isDefault && <Badge variant="outline">{t('export.folder.default')}</Badge>}
          <Button
            size="sm"
            variant="outline"
            onClick={() => {
              save.reset();
              setDraft(folder.data.path);
            }}
          >
            {t('export.folder.change')}
          </Button>
        </div>
      ) : (
        <form
          className="space-y-2"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate(draft.trim() === '' ? null : draft.trim(), {
              onSuccess: () => {
                setDraft(null);
              },
            });
          }}
        >
          <label htmlFor={`${id}-in`} className="text-sm">
            {t('export.folder.label')}
          </label>
          <Input
            id={`${id}-in`}
            dir="ltr"
            value={draft}
            onChange={(e) => {
              setDraft(e.target.value);
            }}
          />
          <p className="text-xs text-muted-foreground">{t('export.folder.hint')}</p>
          {save.error && <ProblemMessage error={save.error} />}
          <div className="flex flex-wrap gap-2">
            <Button size="sm" type="submit" disabled={save.isPending}>
              {t('export.folder.save')}
            </Button>
            <Button
              size="sm"
              type="button"
              variant="outline"
              disabled={save.isPending}
              onClick={() => {
                save.mutate(null, {
                  onSuccess: () => {
                    setDraft(null);
                  },
                });
              }}
            >
              {t('export.folder.reset')}
            </Button>
            <Button
              size="sm"
              type="button"
              variant="ghost"
              onClick={() => {
                setDraft(null);
              }}
            >
              {t('export.cancel')}
            </Button>
          </div>
        </form>
      )}
    </section>
  );
}

// ------------------------------------------------------------------ result of one export
function ExportResult({ exportId, workspaceId }: { exportId: string; workspaceId: string }) {
  const { t } = useTranslation();
  const exp = useExport(exportId, workspaceId);
  if (exp.error) return <ProblemMessage error={exp.error} />;
  const e = exp.data;
  if (!e || !isExportDone(e)) {
    return (
      <p role="status" aria-live="polite" className="text-sm">
        {t(`export.status.${e?.status ?? 'queued'}`)}
      </p>
    );
  }
  if (e.status !== 'completed') {
    return (
      <Alert variant="destructive" role="alert">
        <CircleAlert aria-hidden />
        <AlertDescription>
          <p>{problemText(e.error, t)}</p>
          <p className="text-xs">{t('export.nothingWritten')}</p>
        </AlertDescription>
      </Alert>
    );
  }
  const checks = Array.isArray(e.verification?.checks) ? (e.verification.checks as string[]) : [];
  return (
    <Alert role="status">
      <CircleCheck aria-hidden />
      <AlertDescription className="space-y-2">
        <p className="font-medium">{t('export.done', { name: e.fileName })}</p>
        {e.target === 'export_folder' ? (
          <p className="text-sm">
            {t('export.savedTo')}{' '}
            <bdi dir="ltr" className="break-all font-mono">
              {e.targetPath}
            </bdi>
            {e.overwritten && ` — ${t('export.overwritten')}`}
          </p>
        ) : (
          <a
            href={downloadUrl(e.id)}
            download={e.fileName}
            className="inline-flex items-center gap-1 text-sm font-medium underline"
          >
            <Download aria-hidden className="size-4" />
            {t('export.download')}
          </a>
        )}
        {checks.length > 0 && (
          <div>
            <p className="text-sm">{t('export.verified')}</p>
            <ul className="list-inside list-disc text-xs text-muted-foreground">
              {checks.map((c) => (
                <li key={c}>{t(`export.checks.${c}`, { defaultValue: c })}</li>
              ))}
            </ul>
          </div>
        )}
        {e.verification?.valuesOnly === true && <p className="text-xs">{t('export.valuesOnlyDone')}</p>}
      </AlertDescription>
    </Alert>
  );
}

// ------------------------------------------------------------------ the export form
function ExportForm({ workspaceId, files }: { workspaceId: string; files: SourceFileDto[] }) {
  const { t } = useTranslation();
  const id = useId();
  const [fileId, setFileId] = useState<string>(files[0]?.id ?? '');
  const [mode, setMode] = useState<Mode>('download');
  const [name, setName] = useState('');
  const [confirmName, setConfirmName] = useState<string | null>(null);
  const [exportId, setExportId] = useState<string | null>(null);
  const start = useStartExport(workspaceId);
  const file = files.find((f) => f.id === fileId) ?? files[0];
  if (!file) return <p className="text-sm text-muted-foreground">{t('export.noFiles')}</p>;
  const fmt = exportFormat(file);
  const unsaved = file.pendingChanges > 0;
  const run = (overwrite: boolean) => {
    setExportId(null);
    start.mutate(
      {
        fileId: file.id,
        format: fmt,
        target: { mode },
        fileName: name.trim() === '' ? null : name.trim(),
        overwrite,
      },
      {
        onSuccess: (accepted) => {
          setConfirmName(null);
          setExportId(accepted.exportId);
        },
        onError: (err) => {
          if (
            isProblem(err) &&
            err.code === 'CONFIRMATION_REQUIRED' &&
            err.params?.reason === 'target_exists'
          ) {
            setConfirmName(typeof err.params.fileName === 'string' ? err.params.fileName : name);
          }
        },
      },
    );
  };
  const needsConfirm =
    isProblem(start.error) &&
    start.error.code === 'CONFIRMATION_REQUIRED' &&
    start.error.params?.reason === 'target_exists';
  return (
    // A <div>, not a <form>: the export-folder setting below is a form of its own (no nested forms).
    <div className="space-y-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-1">
          <label htmlFor={`${id}-file`} className="text-sm font-medium">
            {t('export.file')}
          </label>
          <NativeSelect
            id={`${id}-file`}
            value={file.id}
            onChange={(e) => {
              setFileId(e.target.value);
              setExportId(null);
              start.reset();
            }}
          >
            {files.map((f) => (
              <option key={f.id} value={f.id}>
                {f.displayName}
                {f.currentVersion ? ` — v${String(f.currentVersion.versionNo)}` : ''}
              </option>
            ))}
          </NativeSelect>
        </div>
        <div className="space-y-1">
          <label htmlFor={`${id}-name`} className="text-sm font-medium">
            {t('export.fileName')}
          </label>
          <Input
            id={`${id}-name`}
            value={name}
            placeholder={t('export.fileNamePlaceholder')}
            aria-describedby={`${id}-fmt`}
            onChange={(e) => {
              setName(e.target.value);
            }}
          />
          <p id={`${id}-fmt`} className="text-xs text-muted-foreground">
            {t('export.format', { format: fmt.toUpperCase() })}
          </p>
        </div>
      </div>
      <fieldset className="space-y-2">
        <legend className="text-sm font-medium">{t('export.target')}</legend>
        {(['download', 'export_folder'] as const).map((m) => (
          <label key={m} className="flex items-center gap-2 text-sm">
            <input
              type="radio"
              name={`${id}-mode`}
              value={m}
              checked={mode === m}
              onChange={() => {
                setMode(m);
              }}
            />
            {t(`export.mode.${m}`)}
          </label>
        ))}
      </fieldset>
      {mode === 'export_folder' && <FolderSetting />}
      {file.format === 'xls' && (
        <Alert>
          <Info aria-hidden />
          <AlertDescription>{t('export.xlsValuesOnly')}</AlertDescription>
        </Alert>
      )}
      {file.format === 'xlsm' && (
        <Alert>
          <Info aria-hidden />
          <AlertDescription>{t('export.xlsmKept')}</AlertDescription>
        </Alert>
      )}
      {unsaved && (
        <Alert variant="destructive" role="alert">
          <CircleAlert aria-hidden />
          <AlertDescription>{t('export.unsaved', { count: file.pendingChanges })}</AlertDescription>
        </Alert>
      )}
      <p className="text-xs text-muted-foreground">{t('export.originalUntouched')}</p>
      {start.error && !needsConfirm && <ProblemMessage error={start.error} />}
      <Button
        type="button"
        disabled={unsaved || start.isPending}
        onClick={() => {
          run(false);
        }}
      >
        <Download aria-hidden />
        {t('export.start')}
      </Button>
      {exportId && <ExportResult key={exportId} exportId={exportId} workspaceId={workspaceId} />}
      <Dialog
        open={confirmName !== null}
        onOpenChange={(open) => {
          if (!open) {
            setConfirmName(null);
            start.reset();
          }
        }}
      >
        <DialogContent>
          <DialogTitle>{t('export.overwriteTitle')}</DialogTitle>
          <DialogDescription>{t('export.overwriteBody', { name: confirmName ?? '' })}</DialogDescription>
          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => {
                setConfirmName(null);
                start.reset();
              }}
            >
              {t('export.cancel')}
            </Button>
            <Button
              variant="destructive"
              disabled={start.isPending}
              onClick={() => {
                run(true);
              }}
            >
              {t('export.overwriteConfirm')}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

// ------------------------------------------------------------------ recent exports
function RecentExports({ workspaceId, names }: { workspaceId: string; names: Map<string, string> }) {
  const { t, i18n } = useTranslation();
  const list = useExportList(workspaceId);
  if (list.error) return <ProblemMessage error={list.error} />;
  const items: ExportDto[] = list.data ?? [];
  if (items.length === 0) return <p className="text-sm text-muted-foreground">{t('export.recentEmpty')}</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b text-start text-muted-foreground">
            <th className="p-2 text-start font-medium">{t('export.col.file')}</th>
            <th className="p-2 text-start font-medium">{t('export.col.output')}</th>
            <th className="p-2 text-start font-medium">{t('export.col.target')}</th>
            <th className="p-2 text-start font-medium">{t('export.col.status')}</th>
            <th className="p-2 text-start font-medium">{t('export.col.at')}</th>
          </tr>
        </thead>
        <tbody>
          {items.map((e) => (
            <tr key={e.id} className="border-b last:border-0">
              <td className="p-2">
                {names.get(e.fileId) ?? '—'}{' '}
                <span className="text-muted-foreground">v{e.sourceVersionNo}</span>
              </td>
              <td className="p-2">
                {e.downloadable ? (
                  <a href={downloadUrl(e.id)} download={e.fileName} className="underline">
                    <bdi>{e.fileName}</bdi>
                  </a>
                ) : (
                  <bdi>{e.fileName}</bdi>
                )}
              </td>
              <td className="p-2">{t(`export.mode.${e.target}`)}</td>
              <td className="p-2">
                <Badge variant={STATUS_VARIANT[e.status]}>{t(`export.status.${e.status}`)}</Badge>
              </td>
              <td className="p-2">
                <bdi>{formatDate(e.finishedAt ?? e.createdAt, i18n.language)}</bdi>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ExportPage() {
  const { t } = useTranslation();
  const workspace = useActiveWorkspace((s) => s.workspace);
  const wsId = workspace?.id ?? '';
  const files = useFileList(wsId, { fresh: true });
  if (!workspace) {
    return (
      <Card>
        <CardContent className="py-8 text-center text-sm text-muted-foreground">
          {t('files.noWorkspace')}
        </CardContent>
      </Card>
    );
  }
  const all = files.data ?? [];
  const exportable = all.filter((f) => EXPORTABLE.has(f.status));
  const names = new Map(all.map((f) => [f.id, f.displayName]));
  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle>
            <h1>{t('export.title')}</h1>
          </CardTitle>
          <p className="text-sm text-muted-foreground">{t('export.intro')}</p>
        </CardHeader>
        <CardContent>
          <ProblemMessage error={files.error} />
          {files.isPending ? (
            <p role="status">{t('workspaces.loading')}</p>
          ) : (
            <ExportForm workspaceId={wsId} files={exportable} />
          )}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>
            <h2>{t('export.recent')}</h2>
          </CardTitle>
        </CardHeader>
        <CardContent>
          <RecentExports workspaceId={wsId} names={names} />
        </CardContent>
      </Card>
    </div>
  );
}
