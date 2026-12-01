import { Crosshair, Play, TriangleAlert } from 'lucide-react';
import { useId } from 'react';
import { useTranslation } from 'react-i18next';

import {
  isProblem,
  type CellLocationDto,
  type CellValueDtoOutput,
  type RunDto,
  type TargetDto,
} from '@/api/client';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { NativeSelect } from '@/components/ui/native-select';
import { useFileList, useWorksheetDetail, useWorksheets } from '@/features/files/useFiles';
import { cellText, isLtrValue } from '@/features/inspector/cellText';
import { ProblemMessage } from '@/features/workspaces/ProblemMessage';
import { useJob } from '@/features/workspaces/useWorkspaces';

import { paramText, parseParam, type ParamSpec } from './ruleParams';
import { isRunDone, useFields, useRun, useRuns, useStartRun, type Kind } from './useQuality';

/** A cell to show in the grid editor (issue / proposal navigation). */
export interface CellTarget {
  fileId: string;
  worksheetId: string;
  ref: string;
}
export type OpenCell = (target: CellTarget) => void;

export function ValueText({ cell }: { cell: CellValueDtoOutput | null | undefined }) {
  const { t } = useTranslation();
  const text = cellText(cell, t);
  if (text === '') return <span className="text-muted-foreground">{t('quality.empty')}</span>;
  // Spaces are what cleaning is about: keep them visible instead of collapsing them.
  return (
    <bdi dir={isLtrValue(cell) ? 'ltr' : 'auto'} className="whitespace-pre-wrap break-all">
      {text}
    </bdi>
  );
}

export function LocationButton({
  location,
  fileName,
  onOpen,
}: {
  location: CellLocationDto;
  fileName: string | undefined;
  onOpen: OpenCell;
}) {
  const { t } = useTranslation();
  const ref = location.ref;
  const label = t('quality.location', { file: fileName ?? '', sheet: location.sheet, ref: ref ?? '' });
  if (!ref) return <span>{label}</span>;
  return (
    <Button
      size="sm"
      variant="link"
      className="h-auto p-0 text-start"
      aria-label={t('quality.goToCell', { location: label })}
      onClick={() => {
        onOpen({ fileId: location.fileId, worksheetId: location.worksheetId, ref });
      }}
    >
      <Crosshair aria-hidden />
      <bdi>{label}</bdi>
    </Button>
  );
}

export interface CountItem {
  key: string;
  label: string;
  count: number;
  variant?: 'default' | 'secondary' | 'destructive' | 'outline';
  /** Clicking a count filters the list below by it. */
  onSelect?: () => void;
  selected?: boolean;
}

/** Brief counts on the page (roadmap Phase 5): one badge per bucket, each a filter shortcut. */
export function CountsBar({ label, items }: { label: string; items: CountItem[] }) {
  return (
    <ul aria-label={label} className="flex flex-wrap gap-2">
      {items.map((i) => (
        <li key={i.key}>
          {i.onSelect ? (
            <button
              type="button"
              aria-pressed={i.selected ?? false}
              onClick={i.onSelect}
              className="rounded-md focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50"
            >
              <Badge variant={i.selected ? 'default' : (i.variant ?? 'outline')}>
                {i.label}: {i.count.toLocaleString()}
              </Badge>
            </button>
          ) : (
            <Badge variant={i.variant ?? 'outline'}>
              {i.label}: {i.count.toLocaleString()}
            </Badge>
          )}
        </li>
      ))}
    </ul>
  );
}

export function useFileNames(workspaceId: string): Map<string, string> {
  const files = useFileList(workspaceId);
  return new Map((files.data ?? []).map((f) => [f.id, f.displayName]));
}

// ------------------------------------------------------------------ run controls
function RunProgress({ run }: { run: RunDto }) {
  const { t } = useTranslation();
  const job = useJob(run.jobId && !isRunDone(run) ? run.jobId : null);
  const pct = job.data?.progress != null ? Math.round(job.data.progress * 100) : null;
  return (
    <p role="status" aria-live="polite" className="text-sm">
      {t(`quality.runStatus.${run.status}`)}
      {pct !== null && !isRunDone(run) && ` — ${String(pct)}%`}
      {run.status === 'failed' && typeof run.stats.error === 'string' && ` (${run.stats.error})`}
    </p>
  );
}

export function RunPanel({
  workspaceId,
  kind,
  profileId,
  runId,
  onRunChange,
}: {
  workspaceId: string;
  kind: Kind;
  profileId: string | null;
  runId: string | null;
  onRunChange: (runId: string | null) => void;
}) {
  const { t } = useTranslation();
  const scopeId = useId();
  const runSelId = useId();
  const files = useFileList(workspaceId);
  const runs = useRuns(workspaceId, kind);
  const run = useRun(workspaceId, kind, runId);
  const start = useStartRun(workspaceId, kind);
  const usable = (files.data ?? []).filter((f) => f.status !== 'removed' && f.status !== 'failed');
  const busy = start.isPending || (run.data !== undefined && !isRunDone(run.data));
  return (
    <form
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (!profileId) return;
        const scopeValue = new FormData(e.currentTarget).get('scope');
        const fileId = typeof scopeValue === 'string' ? scopeValue : '';
        start.mutate(
          { profileId, scope: { fileIds: fileId ? [fileId] : [], worksheetIds: [] } },
          {
            onSuccess: (r) => {
              onRunChange(r.runId);
            },
          },
        );
      }}
    >
      <div className="flex flex-wrap items-end gap-3">
        <label className="grid gap-1 text-sm" htmlFor={scopeId}>
          <span>{t('quality.scope.label')}</span>
          <NativeSelect id={scopeId} name="scope" className="w-64">
            <option value="">{t('quality.scope.all')}</option>
            {usable.map((f) => (
              <option key={f.id} value={f.id}>
                {f.displayName}
              </option>
            ))}
          </NativeSelect>
        </label>
        <Button type="submit" disabled={!profileId || busy || usable.length === 0}>
          <Play aria-hidden />
          {t(`quality.run.${kind}`)}
        </Button>
        {(runs.data?.length ?? 0) > 0 && (
          <label className="grid gap-1 text-sm" htmlFor={runSelId}>
            <span>{t('quality.run.shown')}</span>
            <NativeSelect
              id={runSelId}
              className="w-72"
              value={runId ?? ''}
              onChange={(e) => {
                onRunChange(e.target.value || null);
              }}
            >
              {(runs.data ?? []).map((r) => (
                <option key={r.id} value={r.id}>
                  {t('quality.run.option', {
                    profile: r.profileName,
                    at: new Date(r.startedAt).toLocaleString(),
                    status: t(`quality.runStatus.${r.status}`),
                  })}
                </option>
              ))}
            </NativeSelect>
          </label>
        )}
      </div>
      {usable.length === 0 && <p className="text-sm text-muted-foreground">{t('quality.noFiles')}</p>}
      <ProblemMessage error={start.error ?? run.error} />
      {run.data && <RunProgress run={run.data} />}
    </form>
  );
}

// ------------------------------------------------------------------ parameters
export function ParamFields({
  specs,
  params,
  onChange,
}: {
  specs: readonly ParamSpec[];
  params: Record<string, unknown>;
  onChange: (params: Record<string, unknown>) => void;
}) {
  const { t } = useTranslation();
  const base = useId();
  if (specs.length === 0) return null;
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      {specs.map((spec) => {
        const id = `${base}-${spec.key}`;
        const label = t(`quality.param.${spec.key}`);
        const value = params[spec.key] ?? spec.defaultValue;
        if (spec.kind === 'bool') {
          return (
            <label key={spec.key} htmlFor={id} className="flex items-center gap-2 text-sm">
              <input
                id={id}
                type="checkbox"
                className="size-4"
                checked={Boolean(value)}
                onChange={(e) => {
                  onChange({ ...params, [spec.key]: e.target.checked });
                }}
              />
              {label}
            </label>
          );
        }
        if (spec.kind === 'select') {
          return (
            <label key={spec.key} htmlFor={id} className="grid gap-1 text-sm">
              <span>{label}</span>
              <NativeSelect
                id={id}
                value={paramText(value)}
                onChange={(e) => {
                  onChange({ ...params, [spec.key]: e.target.value });
                }}
              >
                {spec.options.map((o) => (
                  <option key={o} value={o}>
                    {t(`quality.option.${o}`)}
                  </option>
                ))}
              </NativeSelect>
            </label>
          );
        }
        const ltr = spec.kind !== 'text' && spec.kind !== 'list';
        return (
          <label key={spec.key} htmlFor={id} className="grid gap-1 text-sm">
            <span>{label}</span>
            <Input
              id={id}
              dir={ltr ? 'ltr' : 'auto'}
              inputMode={spec.kind === 'int' || spec.kind === 'number' ? 'decimal' : undefined}
              placeholder={spec.kind === 'date' ? 'YYYY-MM-DD' : undefined}
              defaultValue={paramText(value)}
              onBlur={(e) => {
                onChange({ ...params, [spec.key]: parseParam(spec, e.target.value) });
              }}
            />
          </label>
        );
      })}
    </div>
  );
}

// ------------------------------------------------------------------ targets
/** Chooses one column (file → sheet → column) or a canonical field. */
export function TargetPicker({
  workspaceId,
  value,
  onChange,
}: {
  workspaceId: string;
  value: TargetDto;
  onChange: (target: TargetDto) => void;
}) {
  const { t } = useTranslation();
  const base = useId();
  const files = useFileList(workspaceId);
  const fields = useFields(workspaceId);
  const mode = value.canonicalFieldId ? 'field' : 'column';
  const usable = (files.data ?? []).filter((f) => f.status !== 'removed' && f.status !== 'failed');
  return (
    <fieldset className="grid gap-2 rounded-md border p-3">
      <legend className="px-1 text-sm font-medium">{t('quality.target.label')}</legend>
      <div className="flex gap-4 text-sm">
        {(['column', 'field'] as const).map((m) => (
          <label key={m} className="flex items-center gap-1">
            <input
              type="radio"
              name={`${base}-mode`}
              checked={mode === m}
              onChange={() => {
                onChange(m === 'field' ? { canonicalFieldId: fields.data?.[0]?.id ?? '' } : {});
              }}
            />
            {t(`quality.target.${m}`)}
          </label>
        ))}
      </div>
      {mode === 'field' ? (
        <label className="grid gap-1 text-sm" htmlFor={`${base}-field`}>
          <span>{t('quality.target.field')}</span>
          <NativeSelect
            id={`${base}-field`}
            value={value.canonicalFieldId ?? ''}
            onChange={(e) => {
              onChange({ canonicalFieldId: e.target.value });
            }}
          >
            {(fields.data ?? []).map((f) => (
              <option key={f.id} value={f.id}>
                {f.labelAr}
              </option>
            ))}
          </NativeSelect>
        </label>
      ) : (
        <ColumnChooser
          files={usable.map((f) => ({ id: f.id, name: f.displayName }))}
          worksheetId={value.worksheetId ?? null}
          col={value.col ?? null}
          onChange={(worksheetId, col) => {
            onChange({ worksheetId, col });
          }}
        />
      )}
    </fieldset>
  );
}

function ColumnChooser({
  files,
  worksheetId,
  col,
  onChange,
}: {
  files: { id: string; name: string }[];
  worksheetId: string | null;
  col: number | null;
  onChange: (worksheetId: string | null, col: number | null) => void;
}) {
  const { t } = useTranslation();
  const base = useId();
  return (
    <div className="grid gap-2 sm:grid-cols-2">
      <SheetSelect
        id={`${base}-sheet`}
        files={files}
        value={worksheetId}
        onChange={(id) => {
          onChange(id, null);
        }}
      />
      <label className="grid gap-1 text-sm" htmlFor={`${base}-col`}>
        <span>{t('quality.target.columnLabel')}</span>
        <ColumnSelect
          id={`${base}-col`}
          worksheetId={worksheetId}
          value={col}
          onChange={(c) => {
            onChange(worksheetId, c);
          }}
        />
      </label>
    </div>
  );
}

/** All sheets of all files, grouped by file. */
export function SheetSelect({
  id,
  files,
  value,
  onChange,
  label,
  emptyLabel,
}: {
  id: string;
  files: { id: string; name: string }[];
  value: string | null;
  onChange: (worksheetId: string | null) => void;
  label?: string;
  /** Text of the empty choice (default: "choose a sheet"). */
  emptyLabel?: string;
}) {
  const { t } = useTranslation();
  return (
    <label className="grid gap-1 text-sm" htmlFor={id}>
      <span>{label ?? t('quality.target.sheet')}</span>
      <NativeSelect
        id={id}
        value={value ?? ''}
        onChange={(e) => {
          onChange(e.target.value || null);
        }}
      >
        <option value="">{emptyLabel ?? t('quality.target.chooseSheet')}</option>
        {files.map((f) => (
          <FileSheets key={f.id} fileId={f.id} name={f.name} />
        ))}
      </NativeSelect>
    </label>
  );
}

function FileSheets({ fileId, name }: { fileId: string; name: string }) {
  const sheets = useWorksheets(fileId);
  return (
    <optgroup label={name}>
      {(sheets.data ?? [])
        .filter((s) => s.kind !== 'chartsheet')
        .map((s) => (
          <option key={s.id} value={s.id}>
            {s.name}
          </option>
        ))}
    </optgroup>
  );
}

export function ColumnSelect({
  id,
  worksheetId,
  value,
  onChange,
}: {
  id: string;
  worksheetId: string | null;
  value: number | null;
  onChange: (col: number | null) => void;
}) {
  const { t } = useTranslation();
  const detail = useWorksheetDetail(worksheetId ?? '');
  const columns = worksheetId ? (detail.data?.columns ?? []) : [];
  return (
    <NativeSelect
      id={id}
      disabled={!worksheetId}
      value={value ?? ''}
      onChange={(e) => {
        onChange(e.target.value ? Number(e.target.value) : null);
      }}
    >
      <option value="">{t('quality.target.chooseColumn')}</option>
      {columns.map((c) => (
        <option key={c.index} value={c.index}>
          {c.header ? `${c.letter} · ${c.header}` : c.letter}
        </option>
      ))}
    </NativeSelect>
  );
}

/** Human description of a rule target, for rule lists. */
export function TargetText({ target, workspaceId }: { target: TargetDto; workspaceId: string }) {
  const { t } = useTranslation();
  const fields = useFields(workspaceId);
  if (target.canonicalFieldId) {
    const f = fields.data?.find((x) => x.id === target.canonicalFieldId);
    return <span>{t('quality.target.fieldText', { name: f?.labelAr ?? target.canonicalFieldId })}</span>;
  }
  if (target.worksheetId && target.col)
    return <ColumnText worksheetId={target.worksheetId} col={target.col} />;
  return <span>{t('quality.target.everywhere')}</span>;
}

function ColumnText({ worksheetId, col }: { worksheetId: string; col: number }) {
  const { t } = useTranslation();
  const detail = useWorksheetDetail(worksheetId);
  const c = detail.data?.columns.find((x) => x.index === col);
  return (
    <bdi>
      {t('quality.target.columnText', {
        sheet: detail.data?.worksheet.name ?? '',
        column: c ? (c.header ? `${c.letter} · ${c.header}` : c.letter) : String(col),
      })}
    </bdi>
  );
}

// ------------------------------------------------------------------ risk confirmation
export interface Risk {
  code: string;
  level: string;
  reasonKey: string;
}

/** Risks in a 409 CONFIRMATION_REQUIRED problem, or null for any other error. */
export function risksOf(error: unknown): Risk[] | null {
  if (isProblem(error) && error.code === 'CONFIRMATION_REQUIRED') {
    const risks = (error.params?.risks ?? []) as Risk[];
    return [...new Map(risks.map((r) => [r.code, r])).values()];
  }
  return null;
}

/** WARN risks of an apply: sent again with the codes acknowledged only after explicit confirmation. */
export function RiskDialog({
  risks,
  busy,
  onConfirm,
  onCancel,
}: {
  risks: Risk[] | null;
  busy: boolean;
  onConfirm: (codes: string[]) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  return (
    <Dialog
      open={risks !== null}
      onOpenChange={(open) => {
        if (!open) onCancel();
      }}
    >
      <DialogContent>
        <DialogTitle className="flex items-center gap-2">
          <TriangleAlert className="size-5 text-warning" aria-hidden />
          {t('quality.risk.title')}
        </DialogTitle>
        <DialogDescription>{t('editor.risk.description')}</DialogDescription>
        <ul className="list-inside list-disc space-y-1 text-sm">
          {(risks ?? []).map((r) => (
            <li key={r.code}>{t(r.reasonKey, { defaultValue: r.code })}</li>
          ))}
        </ul>
        <DialogFooter>
          <Button variant="ghost" onClick={onCancel}>
            {t('editor.risk.cancel')}
          </Button>
          <Button
            disabled={busy}
            onClick={() => {
              onConfirm((risks ?? []).map((r) => r.code));
            }}
          >
            {t('editor.risk.confirm')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
