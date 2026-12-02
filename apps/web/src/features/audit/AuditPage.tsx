import { CircleAlert, CircleCheck, ShieldCheck } from 'lucide-react';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { AuditEntryDto } from '@/api/client';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { NativeSelect } from '@/components/ui/native-select';
import { useActiveWorkspace } from '@/features/files/activeWorkspace';
import { useFileList } from '@/features/files/useFiles';
import { ProblemMessage } from '@/features/workspaces/ProblemMessage';

import {
  EMPTY_FILTERS,
  eventTypeOptions,
  useAuditEventTypes,
  useAuditPages,
  useVerifyAudit,
  type AuditFilters,
} from './useAudit';

function formatDate(iso: string, lang: string): string {
  return new Intl.DateTimeFormat(lang, { dateStyle: 'short', timeStyle: 'medium' }).format(new Date(iso));
}

function VerifyChain({ workspaceId }: { workspaceId: string }) {
  const { t } = useTranslation();
  const verify = useVerifyAudit(workspaceId);
  const r = verify.data;
  return (
    <div className="space-y-2">
      <Button
        variant="outline"
        disabled={verify.isPending}
        onClick={() => {
          verify.mutate();
        }}
      >
        <ShieldCheck aria-hidden />
        {t('audit.verify')}
      </Button>
      {verify.error && <ProblemMessage error={verify.error} />}
      {r &&
        (r.valid ? (
          <Alert role="status">
            <CircleCheck aria-hidden />
            <AlertDescription>{t('audit.chainValid', { count: r.checked })}</AlertDescription>
          </Alert>
        ) : (
          <Alert variant="destructive" role="alert">
            <CircleAlert aria-hidden />
            <AlertDescription>
              {t('audit.chainBroken', { seq: r.firstBrokenSeq ?? '?', count: r.checked })}
            </AlertDescription>
          </Alert>
        ))}
    </div>
  );
}

function FiltersForm({
  workspaceId,
  value,
  onApply,
}: {
  workspaceId: string;
  value: AuditFilters;
  onApply: (f: AuditFilters) => void;
}) {
  const { t } = useTranslation();
  const id = useId();
  const [draft, setDraft] = useState<AuditFilters>(value);
  const files = useFileList(workspaceId);
  const types = useAuditEventTypes(workspaceId);
  const set = (patch: Partial<AuditFilters>) => {
    setDraft((d) => ({ ...d, ...patch }));
  };
  const badRange = draft.fromDay !== '' && draft.toDay !== '' && draft.fromDay > draft.toDay;
  return (
    <form
      aria-label={t('audit.filters')}
      className="grid gap-3 sm:grid-cols-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (!badRange) onApply(draft);
      }}
    >
      <div className="space-y-1">
        <label htmlFor={`${id}-from`} className="text-sm">
          {t('audit.from')}
        </label>
        <Input
          id={`${id}-from`}
          type="date"
          value={draft.fromDay}
          onChange={(e) => {
            set({ fromDay: e.target.value });
          }}
        />
      </div>
      <div className="space-y-1">
        <label htmlFor={`${id}-to`} className="text-sm">
          {t('audit.to')}
        </label>
        <Input
          id={`${id}-to`}
          type="date"
          value={draft.toDay}
          aria-invalid={badRange || undefined}
          aria-describedby={badRange ? `${id}-range` : undefined}
          onChange={(e) => {
            set({ toDay: e.target.value });
          }}
        />
      </div>
      <div className="space-y-1">
        <label htmlFor={`${id}-file`} className="text-sm">
          {t('audit.file')}
        </label>
        <NativeSelect
          id={`${id}-file`}
          value={draft.fileId}
          onChange={(e) => {
            set({ fileId: e.target.value });
          }}
        >
          <option value="">{t('audit.all')}</option>
          {(files.data ?? []).map((f) => (
            <option key={f.id} value={f.id}>
              {f.displayName}
            </option>
          ))}
        </NativeSelect>
      </div>
      <div className="space-y-1">
        <label htmlFor={`${id}-type`} className="text-sm">
          {t('audit.eventType')}
        </label>
        <NativeSelect
          id={`${id}-type`}
          value={draft.eventType}
          onChange={(e) => {
            set({ eventType: e.target.value });
          }}
        >
          <option value="">{t('audit.all')}</option>
          {eventTypeOptions(types.data ?? []).map((type) => (
            <option key={type} value={type}>
              {type.endsWith('.*') ? t('audit.group', { name: type.slice(0, -2) }) : type}
            </option>
          ))}
        </NativeSelect>
      </div>
      <div className="space-y-1">
        <label htmlFor={`${id}-op`} className="text-sm">
          {t('audit.operation')}
        </label>
        <Input
          id={`${id}-op`}
          dir="ltr"
          value={draft.operationId}
          onChange={(e) => {
            set({ operationId: e.target.value });
          }}
        />
      </div>
      <div className="flex items-end gap-2">
        <Button type="submit" disabled={badRange}>
          {t('audit.apply')}
        </Button>
        <Button
          type="button"
          variant="outline"
          onClick={() => {
            setDraft(EMPTY_FILTERS);
            onApply(EMPTY_FILTERS);
          }}
        >
          {t('audit.clear')}
        </Button>
      </div>
      {badRange && (
        <p id={`${id}-range`} role="alert" className="text-sm text-red-700 sm:col-span-3 dark:text-red-400">
          {t('audit.badRange')}
        </p>
      )}
    </form>
  );
}

function Value({ v }: { v: AuditEntryDto['oldValue'] }) {
  if (!v) return <span className="text-muted-foreground">—</span>;
  return <bdi className="break-all">{v.raw === '' ? '∅' : v.raw}</bdi>;
}

function EntriesTable({
  entries,
  names,
  onOperation,
}: {
  entries: AuditEntryDto[];
  names: Map<string, string>;
  onOperation: (operationId: string) => void;
}) {
  const { t, i18n } = useTranslation();
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <caption className="sr-only">{t('audit.tableCaption')}</caption>
        <thead>
          <tr className="border-b text-muted-foreground">
            <th className="p-2 text-start font-medium">#</th>
            <th className="p-2 text-start font-medium">{t('audit.col.at')}</th>
            <th className="p-2 text-start font-medium">{t('audit.col.event')}</th>
            <th className="p-2 text-start font-medium">{t('audit.col.file')}</th>
            <th className="p-2 text-start font-medium">{t('audit.col.location')}</th>
            <th className="p-2 text-start font-medium">{t('audit.col.change')}</th>
            <th className="p-2 text-start font-medium">{t('audit.col.result')}</th>
          </tr>
        </thead>
        <tbody>
          {entries.map((e) => (
            <tr key={e.id} className="border-b align-top last:border-0">
              <td className="p-2 tabular-nums">{e.seq}</td>
              <td className="p-2 whitespace-nowrap">
                <bdi>{formatDate(e.at, i18n.language)}</bdi>
              </td>
              <td className="p-2">
                <code dir="ltr" className="text-xs">
                  {e.eventType}
                </code>
                {e.reason && <div className="text-xs text-muted-foreground">{e.reason}</div>}
                {e.operationId && (
                  <Button
                    size="sm"
                    variant="link"
                    className="h-auto p-0 text-xs"
                    onClick={() => {
                      onOperation(e.operationId ?? '');
                    }}
                  >
                    {t('audit.sameOperation')}
                  </Button>
                )}
              </td>
              <td className="p-2">{e.fileId ? (names.get(e.fileId) ?? e.fileId) : '—'}</td>
              <td className="p-2">
                {e.sheetName && <bdi>{e.sheetName}</bdi>}
                {e.location && (
                  <code dir="ltr" className="ms-1 text-xs">
                    {e.location}
                  </code>
                )}
                {!e.sheetName && !e.location && '—'}
              </td>
              <td className="p-2">
                {e.oldValue || e.newValue ? (
                  <span>
                    <Value v={e.oldValue} /> <span aria-hidden>{i18n.dir() === 'rtl' ? '←' : '→'}</span>
                    <span className="sr-only">{t('audit.becomes')}</span> <Value v={e.newValue} />
                  </span>
                ) : (
                  '—'
                )}
              </td>
              <td className="p-2">
                <Badge variant={e.result === 'success' ? 'secondary' : 'destructive'}>
                  {t(`audit.result.${e.result}`)}
                </Badge>
                {e.rollbackStatus !== 'none' && (
                  <div className="text-xs text-muted-foreground">
                    {t(`audit.rollback.${e.rollbackStatus}`)}
                  </div>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function AuditPage() {
  const { t } = useTranslation();
  const workspace = useActiveWorkspace((s) => s.workspace);
  const wsId = workspace?.id ?? '';
  const [filters, setFilters] = useState<AuditFilters>(EMPTY_FILTERS);
  const [formKey, setFormKey] = useState(0);
  const pages = useAuditPages(wsId, filters);
  const files = useFileList(wsId);
  if (!workspace) {
    return (
      <Card>
        <CardContent className="py-8 text-center text-sm text-muted-foreground">
          {t('files.noWorkspace')}
        </CardContent>
      </Card>
    );
  }
  const entries = pages.data?.pages.flatMap((p) => p.items) ?? [];
  const names = new Map((files.data ?? []).map((f) => [f.id, f.displayName]));
  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle>
            <h1>{t('audit.title')}</h1>
          </CardTitle>
          <p className="text-sm text-muted-foreground">{t('audit.intro')}</p>
        </CardHeader>
        <CardContent className="space-y-6">
          <VerifyChain workspaceId={wsId} />
          <FiltersForm key={formKey} workspaceId={wsId} value={filters} onApply={setFilters} />
        </CardContent>
      </Card>
      <Card>
        <CardContent className="space-y-4 pt-6">
          <ProblemMessage error={pages.error} />
          {pages.isPending ? (
            <p role="status">{t('workspaces.loading')}</p>
          ) : entries.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t('audit.empty')}</p>
          ) : (
            <>
              <p className="text-sm text-muted-foreground" aria-live="polite">
                {t('audit.shown', { count: entries.length })}
              </p>
              <EntriesTable
                entries={entries}
                names={names}
                onOperation={(operationId) => {
                  setFilters({ ...EMPTY_FILTERS, operationId });
                  setFormKey((k) => k + 1);
                }}
              />
            </>
          )}
          {pages.hasNextPage && (
            <Button
              variant="outline"
              disabled={pages.isFetchingNextPage}
              onClick={() => {
                void pages.fetchNextPage();
              }}
            >
              {t('audit.more')}
            </Button>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
