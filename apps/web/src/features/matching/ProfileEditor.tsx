import { BookMarked, Plus, Save, Sparkles, Trash2, Wand2 } from 'lucide-react';
import { useId, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type {
  BlockingKeyDto,
  ColumnSuggestionDto,
  MatchFieldDto,
  MatchingProfileDto,
  MatchingProfileWrite,
  TemplateMatchDto,
} from '@/api/client';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { NativeSelect } from '@/components/ui/native-select';
import { useFileList, useWorksheetDetail } from '@/features/files/useFiles';
import { ColumnSelect, SheetSelect } from '@/features/quality/common';
import { ProblemMessage } from '@/features/workspaces/ProblemMessage';

import {
  useApplyTemplate,
  useDeleteTemplate,
  useMatchingProfileMutations,
  useMatchingTemplates,
  useSuggestColumns,
} from './useMatching';

export const COMPARATORS = [
  'exact',
  'normalized_exact',
  'identifier',
  'ratio',
  'token_sort',
  'token_set',
  'partial',
  'date_equal',
  'numeric_tolerance',
] as const satisfies readonly MatchFieldDto['comparator'][];
const ROLES = ['primary', 'secondary', 'excluded'] as const satisfies readonly NonNullable<
  MatchFieldDto['role']
>[];
const METHODS = ['exact', 'first_token', 'last_token', 'prefix'] as const satisfies readonly NonNullable<
  BlockingKeyDto['method']
>[];

export type Draft = Omit<MatchingProfileWrite, 'rules'> & { rules: MatchFieldDto[]; id?: string };

export const emptyDraft = (): Draft => ({
  name: '',
  description: null,
  sourceWorksheetId: '',
  targetWorksheetId: null,
  rules: [],
  thresholds: { high: 90, medium: 75, low: 60, minCoverage: 0.6 },
  blocking: { keys: [], maxBlockSize: 2000, window: null },
  missingValuePolicy: 'skip',
});

export const draftOf = (p: MatchingProfileDto): Draft => ({
  id: p.id,
  version: p.version,
  name: p.name,
  description: p.description,
  sourceWorksheetId: p.sourceWorksheetId,
  targetWorksheetId: p.targetWorksheetId,
  rules: p.rules,
  thresholds: p.thresholds,
  blocking: p.blocking,
  missingValuePolicy: p.missingValuePolicy,
});

const newRule = (col: number, target: number): MatchFieldDto => ({
  sourceCol: col,
  targetCol: target,
  comparator: 'token_sort',
  role: 'secondary',
  weight: 1,
  required: false,
  conflictPolicy: 'none',
});

const fromSuggestion = (s: ColumnSuggestionDto): MatchFieldDto => ({
  sourceCol: s.sourceCol,
  targetCol: s.targetCol,
  comparator: s.comparator,
  role: s.role,
  weight: s.role === 'primary' ? 2 : 1,
  required: false,
  conflictPolicy: s.conflictPolicy,
});

function NumberField({
  label,
  value,
  onChange,
  min,
  max,
  step = 1,
  className = 'w-24',
}: {
  label: string;
  value: number | null | undefined;
  onChange: (v: number | null) => void;
  min: number;
  max: number;
  step?: number;
  className?: string;
}) {
  const id = useId();
  return (
    <label className="grid gap-1 text-sm" htmlFor={id}>
      <span>{label}</span>
      <Input
        id={id}
        type="number"
        dir="ltr"
        className={className}
        min={min}
        max={max}
        step={step}
        value={value ?? ''}
        onChange={(e) => {
          onChange(e.target.value === '' ? null : Number(e.target.value));
        }}
      />
    </label>
  );
}

/** One field per source and per target column: the best-scored suggestions first. */
export function bestPairs(items: ColumnSuggestionDto[]): ColumnSuggestionDto[] {
  const usedSource = new Set<number>();
  const usedTarget = new Set<number>();
  const out: ColumnSuggestionDto[] = [];
  for (const s of [...items].sort((a, b) => b.score - a.score)) {
    if (usedSource.has(s.sourceCol) || usedTarget.has(s.targetCol)) continue;
    usedSource.add(s.sourceCol);
    usedTarget.add(s.targetCol);
    out.push(s);
  }
  return out.sort((a, b) => a.sourceCol - b.sourceCol).slice(0, 10);
}

type AutoNote =
  | { kind: 'template'; match: TemplateMatchDto }
  | { kind: 'suggested'; count: number }
  | { kind: 'noTemplate' };

function Suggestions({
  items,
  onAccept,
  labelOf,
}: {
  items: ColumnSuggestionDto[];
  onAccept: (s: ColumnSuggestionDto[]) => void;
  labelOf: (side: 'source' | 'target', col: number) => string;
}) {
  const { t } = useTranslation();
  const [chosen, setChosen] = useState<Set<number>>(() => new Set(items.map((s) => s.sourceCol)));
  if (items.length === 0)
    return <p className="text-sm text-muted-foreground">{t('matching.suggest.none')}</p>;
  return (
    <fieldset className="space-y-2 rounded-md border p-3">
      <legend className="px-1 text-sm font-medium">{t('matching.suggest.title')}</legend>
      <p className="text-sm text-muted-foreground">{t('matching.suggest.hint')}</p>
      <ul className="space-y-1">
        {items.map((s) => (
          <li key={`${String(s.sourceCol)}:${String(s.targetCol)}`}>
            <label className="flex flex-wrap items-center gap-2 text-sm">
              <input
                type="checkbox"
                className="size-4"
                checked={chosen.has(s.sourceCol)}
                onChange={(e) => {
                  const next = new Set(chosen);
                  if (e.target.checked) next.add(s.sourceCol);
                  else next.delete(s.sourceCol);
                  setChosen(next);
                }}
              />
              <bdi>{labelOf('source', s.sourceCol)}</bdi>
              <span aria-hidden>↔</span>
              <bdi>{labelOf('target', s.targetCol)}</bdi>
              <Badge variant="outline">{t(`matching.comparator.${s.comparator}`)}</Badge>
              <span className="text-muted-foreground">
                {s.reasons.map((r) => t(`matching.suggest.reason.${r.key}`, r.params ?? {})).join(' · ')}
              </span>
            </label>
          </li>
        ))}
      </ul>
      <Button
        type="button"
        size="sm"
        onClick={() => {
          onAccept(items.filter((s) => chosen.has(s.sourceCol)));
        }}
      >
        {t('matching.suggest.use')}
      </Button>
    </fieldset>
  );
}

export function ProfileEditor({
  workspaceId,
  initial,
  onSaved,
  onDeleted,
}: {
  workspaceId: string;
  initial: Draft;
  onSaved: (profile: MatchingProfileDto) => void;
  onDeleted: () => void;
}) {
  const { t } = useTranslation();
  const base = useId();
  const files = useFileList(workspaceId);
  const { create, update, remove } = useMatchingProfileMutations(workspaceId);
  const suggest = useSuggestColumns(workspaceId);
  const templates = useMatchingTemplates(workspaceId);
  const applyTemplate = useApplyTemplate(workspaceId);
  const deleteTemplate = useDeleteTemplate(workspaceId);
  const [d, setD] = useState<Draft>(initial);
  const [suggestions, setSuggestions] = useState<ColumnSuggestionDto[] | null>(null);
  const [note, setNote] = useState<AutoNote | null>(null);
  const [templateId, setTemplateId] = useState('');
  const autoSeq = useRef(0);

  /** New sheets chosen: the saved rules that fit their headers, otherwise automatic suggestions.
   *  Nothing is saved until the user presses Save; every field stays editable. */
  const autoFill = (next: Draft, chosenTemplate: string | null = null) => {
    const source = next.sourceWorksheetId;
    if (!source) return;
    const self = next.targetWorksheetId === null || next.targetWorksheetId === undefined;
    const tgt = self ? source : (next.targetWorksheetId ?? source);
    const seq = ++autoSeq.current;
    const fresh = () => seq === autoSeq.current;
    const suggestNow = () => {
      suggest.mutate(
        { sourceWorksheetId: source, targetWorksheetId: tgt },
        {
          onSuccess: (items) => {
            if (!fresh()) return;
            const best = bestPairs(items);
            setD((cur) => ({ ...cur, rules: best.map(fromSuggestion) }));
            setNote(best.length ? { kind: 'suggested', count: best.length } : null);
          },
        },
      );
    };
    applyTemplate.mutate(
      { sourceWorksheetId: source, targetWorksheetId: self ? null : tgt, templateId: chosenTemplate },
      {
        onSuccess: (match) => {
          if (!fresh()) return;
          if (!match || !Array.isArray(match.rules)) {
            if (chosenTemplate) setNote({ kind: 'noTemplate' });
            else suggestNow();
            return;
          }
          setD((cur) => ({
            ...cur,
            rules: match.rules,
            thresholds: match.thresholds,
            blocking: match.blocking,
            missingValuePolicy: match.missingValuePolicy,
          }));
          setNote({ kind: 'template', match });
        },
        onError: () => {
          if (fresh() && !chosenTemplate) suggestNow();
        },
      },
    );
  };
  const selfMatch = d.targetWorksheetId === null || d.targetWorksheetId === undefined;
  const target = selfMatch ? d.sourceWorksheetId : (d.targetWorksheetId ?? '');
  const usable = (files.data ?? [])
    .filter((f) => f.status !== 'removed' && f.status !== 'failed')
    .map((f) => ({ id: f.id, name: f.displayName }));
  const mutation = d.id ? update : create;
  const setRule = (i: number, patch: Partial<MatchFieldDto>) => {
    autoSeq.current += 1; // the user's own change wins over a pending automatic fill
    const rules = d.rules.map((r, k) => (k === i ? { ...r, ...patch } : r));
    setD({ ...d, rules });
  };
  const keys = d.blocking?.keys ?? [];
  const setKeys = (next: BlockingKeyDto[]) => {
    setD({ ...d, blocking: { ...d.blocking, keys: next } });
  };
  const compared = d.rules.filter((r) => r.role !== 'excluded');
  const sourceDetail = useWorksheetDetail(d.sourceWorksheetId);
  const targetDetail = useWorksheetDetail(target);
  const colText = (side: 'source' | 'target', col: number) => {
    const cols = (side === 'source' ? sourceDetail : targetDetail).data?.columns ?? [];
    const c = cols.find((x) => x.index === col);
    const name = c ? (c.header ? `${c.letter} · ${c.header}` : c.letter) : String(col);
    return t('matching.colRef', { side: t(`matching.side.${side}`), col: name });
  };

  return (
    <form
      className="space-y-5"
      aria-labelledby={`${base}-title`}
      onSubmit={(e) => {
        e.preventDefault();
        const body: MatchingProfileWrite = {
          name: d.name,
          description: d.description,
          sourceWorksheetId: d.sourceWorksheetId,
          targetWorksheetId: selfMatch ? null : d.targetWorksheetId,
          rules: selfMatch ? d.rules.map((r) => ({ ...r, targetCol: r.sourceCol })) : d.rules,
          thresholds: d.thresholds,
          blocking: {
            ...d.blocking,
            keys: keys.filter((k) => compared.some((r) => r.sourceCol === k.sourceCol)),
          },
          missingValuePolicy: d.missingValuePolicy,
          version: d.version,
        };
        const done = {
          onSuccess: (p: MatchingProfileDto) => {
            setD(draftOf(p));
            onSaved(p);
          },
        };
        if (d.id) update.mutate({ profileId: d.id, body }, done);
        else create.mutate(body, done);
      }}
    >
      <h2 id={`${base}-title`} className="text-base font-semibold">
        {t(d.id ? 'matching.profile.edit' : 'matching.profile.new')}
      </h2>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="grid gap-1 text-sm" htmlFor={`${base}-name`}>
          <span>{t('matching.profile.name')}</span>
          <Input
            id={`${base}-name`}
            required
            maxLength={120}
            value={d.name}
            onChange={(e) => {
              setD({ ...d, name: e.target.value });
            }}
          />
        </label>
        <label className="grid gap-1 text-sm" htmlFor={`${base}-missing`}>
          <span>{t('matching.profile.missing')}</span>
          <NativeSelect
            id={`${base}-missing`}
            value={d.missingValuePolicy ?? 'skip'}
            onChange={(e) => {
              setD({ ...d, missingValuePolicy: e.target.value as 'skip' | 'penalize' });
            }}
          >
            <option value="skip">{t('matching.missing.skip')}</option>
            <option value="penalize">{t('matching.missing.penalize')}</option>
          </NativeSelect>
        </label>
        <SheetSelect
          id={`${base}-source`}
          files={usable}
          label={t('matching.profile.source')}
          value={d.sourceWorksheetId || null}
          onChange={(v) => {
            const next = { ...d, sourceWorksheetId: v ?? '', rules: [] };
            setD(next);
            setSuggestions(null);
            setNote(null);
            autoFill(next);
          }}
        />
        <SheetSelect
          id={`${base}-target`}
          files={usable}
          label={t('matching.profile.target')}
          emptyLabel={t('matching.profile.sameSheet')}
          value={selfMatch ? null : (d.targetWorksheetId ?? null)}
          onChange={(v) => {
            const next = { ...d, targetWorksheetId: v === d.sourceWorksheetId ? null : v, rules: [] };
            setD(next);
            setSuggestions(null);
            setNote(null);
            autoFill(next);
          }}
        />
      </div>
      <p className="text-sm text-muted-foreground">
        {t(selfMatch ? 'matching.profile.duplicatesHint' : 'matching.profile.matchHint')}
      </p>

      {/* ---------------------------------------------------------------- fields */}
      <section className="space-y-2" aria-labelledby={`${base}-fields`}>
        <div className="flex flex-wrap items-center gap-2">
          <h3 id={`${base}-fields`} className="text-sm font-semibold">
            {t('matching.rules.title')}
          </h3>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={!d.sourceWorksheetId}
            onClick={() => {
              autoSeq.current += 1;
              setD({ ...d, rules: [...d.rules, newRule(1, 1)] });
            }}
          >
            <Plus aria-hidden />
            {t('matching.rules.add')}
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={!d.sourceWorksheetId || suggest.isPending}
            onClick={() => {
              autoSeq.current += 1;
              suggest.mutate(
                { sourceWorksheetId: d.sourceWorksheetId, targetWorksheetId: target },
                { onSuccess: setSuggestions },
              );
            }}
          >
            <Sparkles aria-hidden />
            {t('matching.suggest.button')}
          </Button>
          {(templates.data?.length ?? 0) > 0 && (
            <div className="flex items-center gap-1">
              <label className="sr-only" htmlFor={`${base}-template`}>
                {t('matching.templates.choose')}
              </label>
              <NativeSelect
                id={`${base}-template`}
                className="h-8 w-auto max-w-56"
                value={templateId}
                onChange={(e) => {
                  setTemplateId(e.target.value);
                }}
              >
                <option value="">{t('matching.templates.choose')}…</option>
                {(templates.data ?? []).map((tp) => (
                  <option key={tp.id} value={tp.id}>
                    {tp.name}
                  </option>
                ))}
              </NativeSelect>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={!templateId || !d.sourceWorksheetId || applyTemplate.isPending}
                onClick={() => {
                  autoFill(d, templateId);
                }}
              >
                <Wand2 aria-hidden />
                {t('matching.templates.apply')}
              </Button>
              <Button
                type="button"
                size="icon-sm"
                variant="ghost"
                disabled={!templateId || deleteTemplate.isPending}
                aria-label={t('matching.templates.delete')}
                title={t('matching.templates.delete')}
                onClick={() => {
                  deleteTemplate.mutate(templateId, {
                    onSuccess: () => {
                      setTemplateId('');
                    },
                  });
                }}
              >
                <Trash2 aria-hidden />
              </Button>
            </div>
          )}
        </div>
        {note && (
          <div
            role="status"
            className="flex items-start gap-2 rounded-md border border-primary/30 bg-primary/5 p-2 text-sm"
          >
            {note.kind === 'template' ? (
              <BookMarked className="mt-0.5 size-4 shrink-0 text-primary" aria-hidden />
            ) : (
              <Sparkles className="mt-0.5 size-4 shrink-0 text-primary" aria-hidden />
            )}
            <div className="space-y-1">
              {note.kind === 'template' && (
                <>
                  <p>
                    {t('matching.templates.applied', {
                      name: note.match.template.name,
                      found: note.match.rules.length,
                      total: note.match.rules.length + note.match.missing.length,
                    })}
                  </p>
                  {note.match.missing.length > 0 && (
                    <p className="text-muted-foreground">
                      {t('matching.templates.missing', { list: note.match.missing.join('، ') })}
                    </p>
                  )}
                </>
              )}
              {note.kind === 'suggested' && <p>{t('matching.suggest.auto')}</p>}
              {note.kind === 'noTemplate' && <p>{t('matching.templates.noMatch')}</p>}
            </div>
          </div>
        )}
        <p className="text-xs text-muted-foreground">{t('matching.templates.hint')}</p>
        <ProblemMessage error={suggest.error ?? applyTemplate.error ?? deleteTemplate.error} />
        {suggestions && (
          <Suggestions
            key={suggestions.map((s) => s.sourceCol).join(',')}
            items={suggestions}
            labelOf={colText}
            onAccept={(chosen) => {
              setD({ ...d, rules: chosen.map(fromSuggestion) });
              setSuggestions(null);
            }}
          />
        )}
        {d.rules.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t('matching.rules.none')}</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <caption className="sr-only">{t('matching.rules.title')}</caption>
              <thead>
                <tr className="border-b">
                  {(selfMatch
                    ? (['column', 'comparator', 'role', 'weight', 'options'] as const)
                    : (['source', 'target', 'comparator', 'role', 'weight', 'options'] as const)
                  ).map((h) => (
                    <th key={h} scope="col" className="py-2 text-start font-medium">
                      {t(`matching.rules.col.${h}`)}
                    </th>
                  ))}
                  <th scope="col">
                    <span className="sr-only">{t('quality.actions')}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {d.rules.map((r, i) => {
                  const rid = `${base}-r${String(i)}`;
                  return (
                    <tr key={rid} className="border-b align-top">
                      <td className="py-2 pe-2">
                        <label className="sr-only" htmlFor={`${rid}-s`}>
                          {t('matching.rules.col.source')}
                        </label>
                        <ColumnSelect
                          id={`${rid}-s`}
                          worksheetId={d.sourceWorksheetId || null}
                          value={r.sourceCol}
                          onChange={(c) => {
                            if (c) setRule(i, selfMatch ? { sourceCol: c, targetCol: c } : { sourceCol: c });
                          }}
                        />
                      </td>
                      {!selfMatch && (
                        <td className="py-2 pe-2">
                          <label className="sr-only" htmlFor={`${rid}-t`}>
                            {t('matching.rules.col.target')}
                          </label>
                          <ColumnSelect
                            id={`${rid}-t`}
                            worksheetId={target || null}
                            value={r.targetCol}
                            onChange={(c) => {
                              if (c) setRule(i, { targetCol: c });
                            }}
                          />
                        </td>
                      )}
                      <td className="py-2 pe-2">
                        <label className="sr-only" htmlFor={`${rid}-c`}>
                          {t('matching.rules.col.comparator')}
                        </label>
                        <NativeSelect
                          id={`${rid}-c`}
                          value={r.comparator}
                          onChange={(e) => {
                            setRule(i, { comparator: e.target.value as MatchFieldDto['comparator'] });
                          }}
                        >
                          {COMPARATORS.map((c) => (
                            <option key={c} value={c}>
                              {t(`matching.comparator.${c}`)}
                            </option>
                          ))}
                        </NativeSelect>
                        {r.comparator === 'numeric_tolerance' && (
                          <NumberField
                            label={t('matching.rules.tolerance')}
                            value={r.tolerance}
                            min={0}
                            max={1e12}
                            step={0.01}
                            onChange={(v) => {
                              setRule(i, { tolerance: v ?? 0 });
                            }}
                          />
                        )}
                      </td>
                      <td className="py-2 pe-2">
                        <label className="sr-only" htmlFor={`${rid}-role`}>
                          {t('matching.rules.col.role')}
                        </label>
                        <NativeSelect
                          id={`${rid}-role`}
                          value={r.role ?? 'secondary'}
                          onChange={(e) => {
                            setRule(i, { role: e.target.value as (typeof ROLES)[number] });
                          }}
                        >
                          {ROLES.map((x) => (
                            <option key={x} value={x}>
                              {t(`matching.role.${x}`)}
                            </option>
                          ))}
                        </NativeSelect>
                      </td>
                      <td className="py-2 pe-2">
                        <label className="sr-only" htmlFor={`${rid}-w`}>
                          {t('matching.rules.col.weight')}
                        </label>
                        <Input
                          id={`${rid}-w`}
                          type="number"
                          dir="ltr"
                          className="w-20"
                          min={0}
                          max={1000}
                          step={0.5}
                          value={r.weight ?? 1}
                          onChange={(e) => {
                            setRule(i, { weight: Number(e.target.value) });
                          }}
                        />
                      </td>
                      <td className="space-y-1 py-2 pe-2">
                        <label className="flex items-center gap-2">
                          <input
                            type="checkbox"
                            className="size-4"
                            checked={r.required ?? false}
                            onChange={(e) => {
                              setRule(i, { required: e.target.checked });
                            }}
                          />
                          {t('matching.rules.required')}
                        </label>
                        <label className="flex items-center gap-2">
                          <input
                            type="checkbox"
                            className="size-4"
                            checked={r.conflictPolicy === 'conflict_if_different'}
                            onChange={(e) => {
                              setRule(i, {
                                conflictPolicy: e.target.checked ? 'conflict_if_different' : 'none',
                              });
                            }}
                          />
                          {t('matching.rules.conflict')}
                        </label>
                        {['ratio', 'token_sort', 'token_set', 'partial', 'normalized_exact'].includes(
                          r.comparator,
                        ) && (
                          <label className="flex items-center gap-2">
                            <input
                              type="checkbox"
                              className="size-4"
                              checked={r.normalization?.taaMarbuta ?? false}
                              onChange={(e) => {
                                setRule(i, {
                                  normalization: { ...r.normalization, taaMarbuta: e.target.checked },
                                });
                              }}
                            />
                            {t('matching.rules.taaMarbuta')}
                          </label>
                        )}
                        {r.comparator === 'identifier' && (
                          <label className="flex items-center gap-2">
                            <input
                              type="checkbox"
                              className="size-4"
                              checked={r.normalization?.leadingZeros ?? false}
                              onChange={(e) => {
                                setRule(i, {
                                  normalization: { ...r.normalization, leadingZeros: e.target.checked },
                                });
                              }}
                            />
                            {t('matching.rules.leadingZeros')}
                          </label>
                        )}
                      </td>
                      <td className="py-2">
                        <Button
                          type="button"
                          size="icon"
                          variant="ghost"
                          aria-label={t('matching.rules.remove')}
                          onClick={() => {
                            setD({ ...d, rules: d.rules.filter((_, k) => k !== i) });
                          }}
                        >
                          <Trash2 aria-hidden />
                        </Button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* ---------------------------------------------------------------- thresholds */}
      <fieldset className="space-y-2">
        <legend className="text-sm font-semibold">{t('matching.thresholds.title')}</legend>
        <div className="flex flex-wrap gap-3">
          {(['high', 'medium', 'low'] as const).map((k) => (
            <NumberField
              key={k}
              label={t(`matching.class.${k}`)}
              value={d.thresholds?.[k]}
              min={0}
              max={100}
              onChange={(v) => {
                setD({ ...d, thresholds: { ...d.thresholds, [k]: v ?? 0 } });
              }}
            />
          ))}
          <NumberField
            label={t('matching.thresholds.minCoverage')}
            value={d.thresholds?.minCoverage}
            min={0}
            max={1}
            step={0.05}
            onChange={(v) => {
              setD({ ...d, thresholds: { ...d.thresholds, minCoverage: v ?? 0 } });
            }}
          />
        </div>
        <p className="text-sm text-muted-foreground">{t('matching.thresholds.hint')}</p>
      </fieldset>

      {/* ---------------------------------------------------------------- blocking */}
      <fieldset className="space-y-2">
        <legend className="text-sm font-semibold">{t('matching.blocking.title')}</legend>
        <p className="text-sm text-muted-foreground">{t('matching.blocking.hint')}</p>
        {keys.map((k, i) => {
          const kid = `${base}-k${String(i)}`;
          return (
            <div key={kid} className="flex flex-wrap items-end gap-2">
              <label className="grid gap-1 text-sm" htmlFor={`${kid}-f`}>
                <span>{t('matching.blocking.field')}</span>
                <NativeSelect
                  id={`${kid}-f`}
                  value={k.sourceCol}
                  onChange={(e) => {
                    setKeys(keys.map((x, j) => (j === i ? { ...x, sourceCol: Number(e.target.value) } : x)));
                  }}
                >
                  {compared.map((r) => (
                    <option key={r.sourceCol} value={r.sourceCol}>
                      {colText('source', r.sourceCol)}
                    </option>
                  ))}
                </NativeSelect>
              </label>
              <label className="grid gap-1 text-sm" htmlFor={`${kid}-m`}>
                <span>{t('matching.blocking.method')}</span>
                <NativeSelect
                  id={`${kid}-m`}
                  value={k.method ?? 'exact'}
                  onChange={(e) => {
                    const method = e.target.value as (typeof METHODS)[number];
                    setKeys(keys.map((x, j) => (j === i ? { ...x, method } : x)));
                  }}
                >
                  {METHODS.map((m) => (
                    <option key={m} value={m}>
                      {t(`matching.blocking.methods.${m}`)}
                    </option>
                  ))}
                </NativeSelect>
              </label>
              {k.method === 'prefix' && (
                <NumberField
                  label={t('matching.blocking.length')}
                  value={k.length ?? 3}
                  min={1}
                  max={20}
                  onChange={(v) => {
                    setKeys(keys.map((x, j) => (j === i ? { ...x, length: v ?? 3 } : x)));
                  }}
                />
              )}
              <Button
                type="button"
                size="icon"
                variant="ghost"
                aria-label={t('matching.blocking.remove')}
                onClick={() => {
                  setKeys(keys.filter((_, j) => j !== i));
                }}
              >
                <Trash2 aria-hidden />
              </Button>
            </div>
          );
        })}
        <div className="flex flex-wrap items-end gap-3">
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={compared.length === 0 || keys.length >= 5}
            onClick={() => {
              setKeys([...keys, { sourceCol: compared[0]?.sourceCol ?? 1, method: 'exact', length: 3 }]);
            }}
          >
            <Plus aria-hidden />
            {t('matching.blocking.add')}
          </Button>
          <NumberField
            label={t('matching.blocking.maxBlockSize')}
            value={d.blocking?.maxBlockSize}
            min={2}
            max={100000}
            className="w-28"
            onChange={(v) => {
              setD({ ...d, blocking: { ...d.blocking, maxBlockSize: v ?? 2000 } });
            }}
          />
          <NumberField
            label={t('matching.blocking.window')}
            value={d.blocking?.window}
            min={2}
            max={200}
            onChange={(v) => {
              setD({ ...d, blocking: { ...d.blocking, window: v } });
            }}
          />
        </div>
      </fieldset>

      <ProblemMessage error={mutation.error ?? remove.error} />
      <div className="flex flex-wrap gap-2">
        <Button type="submit" disabled={mutation.isPending || !d.sourceWorksheetId || compared.length === 0}>
          <Save aria-hidden />
          {t('matching.profile.save')}
        </Button>
        {d.id && (
          <Button
            type="button"
            variant="outline"
            disabled={remove.isPending}
            onClick={() => {
              if (d.id) remove.mutate(d.id, { onSuccess: onDeleted });
            }}
          >
            <Trash2 aria-hidden />
            {t('matching.profile.delete')}
          </Button>
        )}
      </div>
    </form>
  );
}
