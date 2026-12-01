import { ChevronLeft, ChevronRight, ShieldAlert, ShieldCheck, ShieldX, X } from 'lucide-react';
import { useState, type SyntheticEvent } from 'react';
import { useTranslation } from 'react-i18next';

import type { RiskFeatureDto, WorksheetDto } from '@/api/client';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import {
  ROW_BLOCK,
  useCell,
  useRisk,
  useRows,
  useSetHeader,
  useWorksheetDetail,
  useWorksheets,
} from '@/features/files/useFiles';
import { ProblemMessage } from '@/features/workspaces/ProblemMessage';
import { isTerminal, useJob } from '@/features/workspaces/useWorkspaces';

import { cellText, columnLetter, isLtrValue } from './cellText';

const LEVEL_VARIANT = { OK: 'secondary', WARN: 'outline', BLOCK: 'destructive' } as const;

function RiskPanel({ fileId }: { fileId: string }) {
  const { t } = useTranslation();
  const risk = useRisk(fileId);
  if (risk.isError) return <ProblemMessage error={risk.error} />;
  if (!risk.data) return null;
  const { overall, compatibility, features } = risk.data;
  const Icon = overall === 'OK' ? ShieldCheck : overall === 'WARN' ? ShieldAlert : ShieldX;
  return (
    <section aria-labelledby="risk-title" className="space-y-2">
      <h2 id="risk-title" className="flex items-center gap-2 font-medium">
        <Icon className="size-4" aria-hidden />
        {t('inspector.risk.title')}
      </h2>
      <p className="flex flex-wrap gap-2 text-sm">
        <Badge variant={overall === 'OK' ? 'default' : overall === 'WARN' ? 'secondary' : 'destructive'}>
          {t(`inspector.risk.overall.${overall}`)}
        </Badge>
        <span className="text-muted-foreground">{t(`inspector.risk.compatibility.${compatibility}`)}</span>
      </p>
      {features.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t('inspector.risk.none')}</p>
      ) : (
        <ul className="space-y-1 text-sm">
          {features.map((f: RiskFeatureDto, i) => (
            <li
              key={`${f.feature}-${f.sheet ?? ''}-${String(i)}`}
              className="flex flex-wrap items-center gap-2"
            >
              <Badge variant={LEVEL_VARIANT[f.cellEdit]}>{t(`inspector.risk.level.${f.cellEdit}`)}</Badge>
              <span>
                {t(f.reasonKey, {
                  ...f.params,
                  ...(f.count != null ? { count: f.count } : {}),
                  defaultValue: f.feature,
                })}
              </span>
              {f.sheet && (
                <span className="text-xs text-muted-foreground" dir="auto">
                  {t('inspector.risk.sheet', { name: f.sheet })}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function HeaderControl({ sheet, workspaceId }: { sheet: WorksheetDto; workspaceId: string }) {
  const { t } = useTranslation();
  const [value, setValue] = useState(sheet.headerRow ? String(sheet.headerRow) : '');
  const setHeader = useSetHeader(workspaceId);
  const job = useJob(setHeader.data?.jobId ?? null);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const n = Number(value);
    setHeader.mutate({ worksheetId: sheet.id, headerRow: value.trim() === '' ? null : n });
  };
  const valid = value.trim() === '' || (Number.isInteger(Number(value)) && Number(value) >= 1);
  return (
    <form onSubmit={submit} className="space-y-2" aria-label={t('inspector.header.title')}>
      <p className="text-sm">
        {sheet.headerRow
          ? t('inspector.header.detected', { row: sheet.headerRow })
          : t('inspector.header.none')}
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor={`header-${sheet.id}`} className="text-sm">
          {t('inspector.header.label')}
        </label>
        <Input
          id={`header-${sheet.id}`}
          className="w-24"
          inputMode="numeric"
          dir="ltr"
          value={value}
          aria-invalid={!valid || undefined}
          onChange={(e) => {
            setValue(e.target.value);
          }}
        />
        <Button type="submit" size="sm" disabled={!valid || setHeader.isPending}>
          {t('inspector.header.confirm')}
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">{t('inspector.header.hint')}</p>
      <ProblemMessage error={setHeader.error} />
      {job.data && !isTerminal(job.data) && (
        <p role="status" className="text-sm">
          {t('inspector.header.running')}
        </p>
      )}
      {job.data?.status === 'succeeded' && (
        <p role="status" className="text-sm">
          {t('inspector.header.done')}
        </p>
      )}
    </form>
  );
}

export function CellDetail({
  worksheetId,
  cellRef,
  headingLevel = 3,
}: {
  worksheetId: string;
  cellRef: string;
  /** Keeps the document outline valid where the panel is used (axe heading-order). */
  headingLevel?: 2 | 3;
}) {
  const Heading = headingLevel === 2 ? 'h2' : 'h3';
  const { t } = useTranslation();
  const cell = useCell(worksheetId, cellRef);
  if (cell.isError) return <ProblemMessage error={cell.error} />;
  if (!cell.data) return null;
  const { original, current, edited } = cell.data;
  const line = (label: string, v: typeof current) => (
    <div className="grid grid-cols-[8rem_1fr] gap-2">
      <dt className="text-muted-foreground">{label}</dt>
      <dd>
        <Badge variant="outline">{t(`inspector.types.${v.t}`)}</Badge>{' '}
        {v.t === 'f' ? (
          <bdi dir="ltr">={v.formula}</bdi>
        ) : (
          <bdi dir={isLtrValue(v) ? 'ltr' : 'auto'}>{cellText(v, t) || t('inspector.cell.empty')}</bdi>
        )}
        {v.t === 'f' && v.cached && (
          <span className="block text-xs text-muted-foreground">
            {t('inspector.cell.cached')}: <bdi dir="ltr">{cellText(v.cached, t)}</bdi>
            {v.stale && <> — {t('inspector.cell.stale')}</>}
          </span>
        )}
      </dd>
    </div>
  );
  return (
    <section aria-labelledby="cell-title" className="space-y-2 rounded-md border p-3 text-sm">
      <Heading id="cell-title" className="font-medium">
        {t('inspector.cell.title')} <bdi dir="ltr">{cellRef}</bdi>
      </Heading>
      <dl className="space-y-1">
        {line(t('inspector.cell.original'), original)}
        {edited && line(t('inspector.cell.current'), current)}
      </dl>
    </section>
  );
}

function SheetPreview({ sheet }: { sheet: WorksheetDto }) {
  const { t } = useTranslation();
  const [start, setStart] = useState(1);
  const [selected, setSelected] = useState<string | null>(null);
  const rows = useRows(sheet.id, start);
  const width = Math.max(1, Math.min(sheet.maxCol, 50));
  const cols = Array.from({ length: width }, (_, i) => i + 1);
  const end = start + ROW_BLOCK - 1;
  return (
    <section aria-labelledby={`preview-${sheet.id}`} className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id={`preview-${sheet.id}`} className="font-medium">
          {t('inspector.preview.title')}
        </h3>
        <div className="flex items-center gap-2 text-sm">
          <Button
            size="sm"
            variant="outline"
            disabled={start <= 1}
            onClick={() => {
              setStart(Math.max(1, start - ROW_BLOCK));
            }}
          >
            <ChevronRight className="rtl:rotate-0 ltr:rotate-180" aria-hidden />
            {t('inspector.preview.prev')}
          </Button>
          <span>{t('inspector.preview.rows', { start, end: Math.min(end, Math.max(sheet.maxRow, 1)) })}</span>
          <Button
            size="sm"
            variant="outline"
            disabled={end >= sheet.maxRow}
            onClick={() => {
              setStart(start + ROW_BLOCK);
            }}
          >
            {t('inspector.preview.next')}
            <ChevronLeft className="rtl:rotate-0 ltr:rotate-180" aria-hidden />
          </Button>
        </div>
      </div>
      <ProblemMessage error={rows.error} />
      {rows.data && rows.data.rows.length === 0 && (
        <p className="text-sm text-muted-foreground">{t('inspector.preview.empty')}</p>
      )}
      {rows.data && rows.data.rows.length > 0 && (
        <div className="max-h-[28rem] overflow-auto rounded-md border" dir={sheet.isRtl ? 'rtl' : 'ltr'}>
          <table className="w-max min-w-full border-collapse text-xs">
            <thead className="sticky top-0 bg-muted">
              <tr>
                <th scope="col" className="border px-2 py-1">
                  {t('inspector.preview.row')}
                </th>
                {cols.map((c) => (
                  <th key={c} scope="col" className="border px-2 py-1 font-mono">
                    {columnLetter(c)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.data.rows.map((r) => (
                <tr
                  key={r.recordUid}
                  className={r.row === sheet.headerRow ? 'bg-primary/5 font-semibold' : ''}
                >
                  <th scope="row" className="border px-2 py-1 font-mono text-muted-foreground">
                    {r.row}
                  </th>
                  {cols.map((c) => {
                    const cell = r.cells[c - 1];
                    const ref = `${columnLetter(c)}${String(r.row)}`;
                    const edited = r.edited?.includes(c) ?? false;
                    return (
                      <td
                        key={c}
                        className={`max-w-64 truncate border px-2 py-1 ${edited ? 'bg-amber-100' : ''} ${selected === ref ? 'outline outline-2 outline-primary' : ''}`}
                      >
                        <button
                          type="button"
                          className="w-full text-start"
                          aria-label={ref}
                          onClick={() => {
                            setSelected(ref);
                          }}
                        >
                          <bdi dir={isLtrValue(cell) ? 'ltr' : 'auto'}>{cellText(cell, t)}</bdi>
                        </button>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {selected && <CellDetail worksheetId={sheet.id} cellRef={selected} />}
    </section>
  );
}

function SheetPanel({ sheet, workspaceId }: { sheet: WorksheetDto; workspaceId: string }) {
  const { t } = useTranslation();
  const detail = useWorksheetDetail(sheet.id);
  return (
    <div className="space-y-4">
      <p className="flex flex-wrap gap-2 text-xs text-muted-foreground">
        <Badge variant={sheet.editable ? 'default' : 'secondary'}>
          {sheet.editable ? t('inspector.sheets.editable') : t('inspector.sheets.readOnly')}
        </Badge>
        {!sheet.editable && sheet.notEditableReason && (
          <span>
            {t(`inspector.notEditable.${sheet.notEditableReason}`, { defaultValue: sheet.notEditableReason })}
          </span>
        )}
        <span>{t('inspector.sheets.records', { count: sheet.recordCount })}</span>
        {sheet.dimension && <bdi dir="ltr">{sheet.dimension}</bdi>}
        {sheet.isRtl && <span>{t('inspector.sheets.rtl')}</span>}
        {sheet.isProtected && <span>{t('inspector.sheets.protected')}</span>}
      </p>
      {sheet.kind !== 'chartsheet' && <HeaderControl sheet={sheet} workspaceId={workspaceId} />}
      <ProblemMessage error={detail.error} />
      {detail.data && detail.data.columns.length > 0 && (
        <section aria-labelledby={`cols-${sheet.id}`} className="space-y-2">
          <h3 id={`cols-${sheet.id}`} className="font-medium">
            {t('inspector.columns.title')}
          </h3>
          <div className="overflow-auto rounded-md border">
            <table className="w-full text-xs">
              <thead className="bg-muted">
                <tr>
                  <th scope="col" className="px-2 py-1 text-start">
                    {t('inspector.columns.letter')}
                  </th>
                  <th scope="col" className="px-2 py-1 text-start">
                    {t('inspector.columns.header')}
                  </th>
                  <th scope="col" className="px-2 py-1 text-start">
                    {t('inspector.columns.type')}
                  </th>
                  <th scope="col" className="px-2 py-1 text-start">
                    {t('inspector.columns.nonEmpty')}
                  </th>
                </tr>
              </thead>
              <tbody>
                {detail.data.columns.map((c) => (
                  <tr key={c.index} className="border-t">
                    <td className="px-2 py-1 font-mono">{c.letter}</td>
                    <td className="px-2 py-1" dir="auto">
                      {c.header ?? '—'}
                      {c.hidden && (
                        <span className="ms-2 text-muted-foreground">({t('inspector.columns.hidden')})</span>
                      )}
                    </td>
                    <td className="px-2 py-1">
                      {c.inferredType
                        ? t(`inspector.inferred.${c.inferredType}`, { defaultValue: c.inferredType })
                        : '—'}
                    </td>
                    <td className="px-2 py-1">{c.nonEmpty}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      <SheetPreview key={sheet.id} sheet={sheet} />
    </div>
  );
}

export function WorkbookInspector({
  fileId,
  workspaceId,
  onClose,
}: {
  fileId: string;
  workspaceId: string;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const sheets = useWorksheets(fileId);
  const [active, setActive] = useState(0);
  const list = sheets.data ?? [];
  const sheet = list[Math.min(active, Math.max(list.length - 1, 0))];
  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-2">
        <CardTitle>
          <h2>{t('inspector.title')}</h2>
        </CardTitle>
        <Button size="sm" variant="ghost" onClick={onClose} aria-label={t('inspector.close')}>
          <X aria-hidden />
        </Button>
      </CardHeader>
      <CardContent className="space-y-6">
        <RiskPanel fileId={fileId} />
        <ProblemMessage error={sheets.error} />
        {list.length > 0 && (
          <div role="tablist" aria-label={t('inspector.sheets.title')} className="flex flex-wrap gap-1">
            {list.map((s, i) => (
              <Button
                key={s.id}
                role="tab"
                size="sm"
                variant={sheet?.id === s.id ? 'secondary' : 'ghost'}
                aria-selected={sheet?.id === s.id}
                onClick={() => {
                  setActive(i);
                }}
              >
                <bdi>{s.name}</bdi>
                {s.state !== 'visible' && (
                  <span className="text-xs text-muted-foreground">({t('inspector.sheets.hidden')})</span>
                )}
              </Button>
            ))}
          </div>
        )}
        {sheet && (
          <div role="tabpanel" aria-label={sheet.name}>
            <SheetPanel key={sheet.id} sheet={sheet} workspaceId={workspaceId} />
          </div>
        )}
      </CardContent>
    </Card>
  );
}
