import { FileSpreadsheet, LoaderCircle, Search, Table2, Trash2, Upload } from 'lucide-react';
import { useRef, useState, type DragEvent, type SyntheticEvent } from 'react';
import { useTranslation } from 'react-i18next';

import type { RejectedUploadDto, SourceFileDto, UploadAccepted } from '@/api/client';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { WorkbookInspector } from '@/features/inspector/WorkbookInspector';
import { ProblemMessage } from '@/features/workspaces/ProblemMessage';
import { isTerminal, useJob } from '@/features/workspaces/useWorkspaces';

import { useActiveWorkspace } from './activeWorkspace';
import { useFileList, useRemoveFile, useUploadFiles } from './useFiles';

const ACCEPT = '.xlsx,.xlsm,.xls,.csv';
const MAX_FILES = 20;

function formatBytes(n: number, lang: string): string {
  const units = ['B', 'KB', 'MB', 'GB'];
  let v = n;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i += 1;
  }
  return `${new Intl.NumberFormat(lang, { maximumFractionDigits: i ? 1 : 0 }).format(v)} ${units[i] ?? 'B'}`;
}

function statusVariant(status: SourceFileDto['status']): 'default' | 'secondary' | 'destructive' | 'outline' {
  if (status === 'failed') return 'destructive';
  if (status === 'new' || status === 'analyzing') return 'outline';
  if (status === 'has_issues') return 'secondary';
  return 'default';
}

function reasonOf(params: Record<string, unknown> | undefined): string | null {
  const reason = params?.reason;
  return typeof reason === 'string' ? reason : null;
}

function RejectedLine({ item }: { item: RejectedUploadDto }) {
  const { t } = useTranslation();
  const reason = reasonOf(item.params);
  const message = t(item.messageKey, { ...item.params, defaultValue: t('errors.unknown') });
  const detail = reason ? t(`files.reasons.${reason}`, { defaultValue: '' }) : '';
  return (
    <li>
      {t('files.upload.rejected', { name: item.filename, message })}
      {detail && <span className="text-muted-foreground"> — {detail}</span>}
    </li>
  );
}

function UploadResult({ result }: { result: UploadAccepted }) {
  const { t } = useTranslation();
  const fresh = result.files.filter((f) => !f.duplicateOf);
  const dupes = result.files.filter((f) => f.duplicateOf);
  return (
    <div className="space-y-1 rounded-md border p-3 text-sm" aria-live="polite">
      <p>{t('files.upload.accepted', { count: fresh.length })}</p>
      {dupes.length > 0 && (
        <ul className="list-inside list-disc">
          {dupes.map((f) => (
            <li key={f.id}>{t('files.upload.duplicate', { name: f.displayName })}</li>
          ))}
        </ul>
      )}
      {result.rejected.length > 0 && (
        <ul className="list-inside list-disc text-destructive">
          {result.rejected.map((r) => (
            <RejectedLine key={r.filename} item={r} />
          ))}
        </ul>
      )}
    </div>
  );
}

function ImportJob({ jobId }: { jobId: string }) {
  const { t } = useTranslation();
  const job = useJob(jobId);
  const data = job.data;
  if (job.isError) return <ProblemMessage error={job.error} />;
  if (!data) return null;
  return (
    <div className="flex items-center gap-3 text-sm" aria-live="polite">
      {!isTerminal(data) && <LoaderCircle className="size-4 animate-spin" aria-hidden />}
      <span>
        {isTerminal(data)
          ? data.status === 'succeeded'
            ? t('files.job.done')
            : t('files.job.failed')
          : data.stageKey
            ? t(data.stageKey, { defaultValue: t('files.job.running') })
            : t('files.job.running')}
      </span>
      {!isTerminal(data) && <bdi dir="ltr">{Math.round(data.progress * 100)}%</bdi>}
    </div>
  );
}

function UploadCard({ workspaceId }: { workspaceId: string }) {
  const { t } = useTranslation();
  const input = useRef<HTMLInputElement>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [dragging, setDragging] = useState(false);
  const upload = useUploadFiles(workspaceId);

  const pick = (list: FileList | null) => {
    setFiles(list ? Array.from(list).slice(0, MAX_FILES) : []);
    upload.reset();
  };
  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragging(false);
    pick(e.dataTransfer.files);
  };
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (files.length === 0) return;
    upload.mutate(files, {
      onSuccess: () => {
        setFiles([]);
        if (input.current) input.current.value = '';
      },
    });
  };

  return (
    <form onSubmit={submit} className="space-y-3" aria-label={t('files.upload.title')}>
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => {
          setDragging(false);
        }}
        onDrop={onDrop}
        className={`rounded-md border-2 border-dashed p-6 text-center text-sm ${dragging ? 'border-primary bg-primary/5' : 'border-muted-foreground/30'}`}
      >
        <FileSpreadsheet className="mx-auto mb-2 size-8 text-muted-foreground" aria-hidden />
        <p>{t('files.upload.hint')}</p>
        <label htmlFor="file-input" className="mt-3 inline-block cursor-pointer text-primary underline">
          {t('files.upload.choose')}
        </label>
        <input
          id="file-input"
          ref={input}
          type="file"
          multiple
          accept={ACCEPT}
          className="sr-only"
          onChange={(e) => {
            pick(e.target.files);
          }}
        />
        {files.length > 0 && (
          <p className="mt-2 text-muted-foreground">{t('files.upload.selected', { count: files.length })}</p>
        )}
      </div>
      <p className="text-xs text-muted-foreground">{t('files.upload.noteCopy')}</p>
      <Button type="submit" disabled={files.length === 0 || upload.isPending}>
        <Upload aria-hidden />
        {t('files.upload.submit')}
      </Button>
      <ProblemMessage error={upload.error} />
      {upload.data && <UploadResult result={upload.data} />}
      {upload.data?.jobId && <ImportJob jobId={upload.data.jobId} />}
    </form>
  );
}

function FileRow({
  file,
  workspaceId,
  selected,
  onInspect,
  onOpenEditor,
}: {
  file: SourceFileDto;
  workspaceId: string;
  selected: boolean;
  onInspect: (id: string | null) => void;
  onOpenEditor?: (id: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const [confirming, setConfirming] = useState(false);
  const remove = useRemoveFile(workspaceId);
  const ready = file.status !== 'new' && file.status !== 'analyzing' && file.status !== 'failed';
  const reason = reasonOf(file.error?.params);
  return (
    <li className="space-y-2 py-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <p className="font-medium" dir="auto">
            {file.displayName}
          </p>
          <p className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <Badge variant={statusVariant(file.status)}>{t(`files.status.${file.status}`)}</Badge>
            <bdi dir="ltr">{file.format.toUpperCase()}</bdi>
            <bdi dir="ltr">{formatBytes(file.sizeBytes, i18n.language)}</bdi>
            {file.sheetCount != null && <span>{t('files.list.sheets', { count: file.sheetCount })}</span>}
            {file.recordCount != null && <span>{t('files.list.records', { count: file.recordCount })}</span>}
            {file.currentVersion && (
              <span>{t('files.list.version', { no: file.currentVersion.versionNo })}</span>
            )}
            {file.pendingChanges > 0 && (
              <span>{t('files.list.pending', { count: file.pendingChanges })}</span>
            )}
          </p>
          {file.warnings?.map((w) => (
            <p key={w} className="text-xs text-amber-700">
              {t(`files.warnings.${w}`, { defaultValue: w })}
            </p>
          ))}
          {file.error && (
            <p className="text-xs text-destructive">
              {t(file.error.messageKey ?? 'errors.unknown', {
                ...file.error.params,
                defaultValue: t('errors.unknown'),
              })}
              {reason && <> — {t(`files.reasons.${reason}`, { defaultValue: reason })}</>}
            </p>
          )}
        </div>
        <div className="flex flex-wrap gap-1">
          <Button
            size="sm"
            variant={selected ? 'secondary' : 'outline'}
            disabled={!ready}
            aria-pressed={selected}
            onClick={() => {
              onInspect(selected ? null : file.id);
            }}
          >
            <Search aria-hidden />
            {t('files.list.inspect')}
          </Button>
          {onOpenEditor && (
            <Button
              size="sm"
              variant="outline"
              disabled={!ready}
              onClick={() => {
                onOpenEditor(file.id);
              }}
            >
              <Table2 aria-hidden />
              {file.format === 'xls' ? t('files.list.view') : t('files.list.edit')}
            </Button>
          )}
          {!confirming ? (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                setConfirming(true);
              }}
            >
              <Trash2 aria-hidden />
              {t('files.list.remove')}
            </Button>
          ) : (
            <>
              <Button
                size="sm"
                variant="destructive"
                disabled={remove.isPending}
                onClick={() => {
                  remove.mutate(file.id, {
                    onSuccess: () => {
                      if (selected) onInspect(null);
                    },
                  });
                }}
              >
                {t('files.list.confirmRemove')}
              </Button>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  setConfirming(false);
                  remove.reset();
                }}
              >
                {t('files.list.cancel')}
              </Button>
            </>
          )}
        </div>
      </div>
      {confirming && <p className="text-xs text-muted-foreground">{t('files.list.removeHint')}</p>}
      <ProblemMessage error={remove.error} />
    </li>
  );
}

export function FilesPage({ onOpenEditor }: { onOpenEditor?: (fileId: string) => void } = {}) {
  const { t } = useTranslation();
  const workspace = useActiveWorkspace((s) => s.workspace);
  const [inspecting, setInspecting] = useState<string | null>(null);
  const list = useFileList(workspace?.id ?? '');

  if (!workspace) {
    return (
      <Card>
        <CardContent className="py-8 text-center text-sm text-muted-foreground">
          {t('files.noWorkspace')}
        </CardContent>
      </Card>
    );
  }
  const files = (list.data ?? []).filter((f) => f.status !== 'removed');
  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle>
            <h1>{t('files.title')}</h1>
          </CardTitle>
          <p className="text-sm text-muted-foreground" dir="auto">
            {t('files.workspaceLabel', { name: workspace.name })}
          </p>
        </CardHeader>
        <CardContent className="space-y-6">
          <UploadCard workspaceId={workspace.id} />
          {list.isPending && <p role="status">{t('workspaces.loading')}</p>}
          <ProblemMessage error={list.error} />
          {list.isSuccess && files.length === 0 && (
            <p className="text-sm text-muted-foreground">{t('files.list.empty')}</p>
          )}
          {files.length > 0 && (
            <ul className="divide-y" aria-label={t('files.list.title')}>
              {files.map((f) => (
                <FileRow
                  key={f.id}
                  file={f}
                  workspaceId={workspace.id}
                  selected={inspecting === f.id}
                  onInspect={setInspecting}
                  onOpenEditor={onOpenEditor}
                />
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
      {inspecting && (
        <WorkbookInspector
          key={inspecting}
          fileId={inspecting}
          workspaceId={workspace.id}
          onClose={() => {
            setInspecting(null);
          }}
        />
      )}
    </div>
  );
}
