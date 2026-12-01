import { Check, Eye, Plus, RotateCcw, Save, Trash2, TriangleAlert, Wand2, X } from 'lucide-react';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { CleaningProfileDto, CleaningRuleWrite, ProposalDto, TargetDto } from '@/api/client';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { NativeSelect } from '@/components/ui/native-select';
import { useActiveWorkspace } from '@/features/files/activeWorkspace';
import { cellText } from '@/features/inspector/cellText';
import { problemText, ProblemMessage } from '@/features/workspaces/ProblemMessage';

import {
  CountsBar,
  LocationButton,
  ParamFields,
  RiskDialog,
  risksOf,
  RunPanel,
  TargetPicker,
  TargetText,
  useFileNames,
  type OpenCell,
  type Risk,
} from './common';
import {
  CLEANING_GROUPS,
  CLEANING_PARAMS,
  compact,
  defaultsOf,
  SPELLING_RULES,
  type CleaningRuleType,
} from './ruleParams';
import {
  isRunDone,
  useCleaningProfiles,
  usePreview,
  useProfileMutations,
  useProposalCounts,
  useProposalMutations,
  useProposals,
  useRun,
  useRuns,
  type ProposalFilters,
} from './useQuality';

const PROPOSAL_STATUSES = ['proposed', 'approved', 'rejected', 'applied', 'reverted', 'stale'] as const;
const STATUS_VARIANT: Record<string, 'default' | 'secondary' | 'destructive' | 'outline'> = {
  approved: 'default',
  rejected: 'outline',
  applied: 'secondary',
  stale: 'destructive',
};

/** Makes the characters cleaning is about visible: space ·, no-break space ⍽, invisible/bidi ◌. */
export function visibleText(text: string): string {
  return text
    .replace(/ /g, '·')
    .replace(/\u00A0/g, '⍽')
    .replace(/[\u200B-\u200F\u202A-\u202E\u2060-\u2069\uFEFF\u00AD]/g, '◌')
    .replace(/\t/g, '→')
    .replace(/\n/g, '↵\n');
}

function Shown({ text, marks }: { text: string; marks: boolean }) {
  const { t } = useTranslation();
  if (text === '') return <span className="text-muted-foreground">{t('quality.empty')}</span>;
  return (
    <bdi dir="auto" className="whitespace-pre-wrap break-all font-mono text-[0.8rem]">
      {marks ? visibleText(text) : text}
    </bdi>
  );
}

// ------------------------------------------------------------------ rules editor
interface RuleState {
  enabled: boolean;
  params: Record<string, unknown>;
  targets: TargetDto[];
}
type Draft = Record<CleaningRuleType, RuleState>;

function draftOf(profile: CleaningProfileDto): Draft {
  const out = {} as Draft;
  for (const g of CLEANING_GROUPS)
    for (const type of g.types)
      out[type] = { enabled: false, params: defaultsOf(CLEANING_PARAMS[type]), targets: [] };
  for (const r of profile.rules)
    out[r.ruleType] = {
      enabled: r.enabled,
      params: { ...out[r.ruleType].params, ...r.params },
      targets: r.targets,
    };
  return out;
}

export function rulesOf(draft: Draft): CleaningRuleWrite[] {
  return (Object.entries(draft) as [CleaningRuleType, RuleState][])
    .filter(([, r]) => r.enabled)
    .map(([ruleType, r]) => ({ ruleType, params: compact(r.params), targets: r.targets, enabled: true }));
}

function TargetsEditor({
  workspaceId,
  targets,
  onChange,
}: {
  workspaceId: string;
  targets: TargetDto[];
  onChange: (targets: TargetDto[]) => void;
}) {
  const { t } = useTranslation();
  const [adding, setAdding] = useState<TargetDto | null>(null);
  return (
    <div className="space-y-2 ps-6 text-sm">
      <p>{targets.length === 0 ? t('quality.cleaning.allColumns') : t('quality.cleaning.onlyColumns')}</p>
      <ul className="space-y-1">
        {targets.map((tg, i) => (
          <li
            key={`${tg.canonicalFieldId ?? ''}${tg.worksheetId ?? ''}${String(tg.col ?? '')}`}
            className="flex items-center gap-2"
          >
            <TargetText target={tg} workspaceId={workspaceId} />
            <Button
              size="icon-sm"
              variant="ghost"
              aria-label={t('quality.cleaning.removeTarget')}
              onClick={() => {
                onChange(targets.filter((_, j) => j !== i));
              }}
            >
              <X aria-hidden />
            </Button>
          </li>
        ))}
      </ul>
      {adding ? (
        <div className="space-y-2">
          <TargetPicker workspaceId={workspaceId} value={adding} onChange={setAdding} />
          <div className="flex gap-2">
            <Button
              size="sm"
              disabled={!adding.canonicalFieldId && !(adding.worksheetId && adding.col)}
              onClick={() => {
                onChange([...targets, adding]);
                setAdding(null);
              }}
            >
              {t('quality.cleaning.addTarget')}
            </Button>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                setAdding(null);
              }}
            >
              {t('quality.cancel')}
            </Button>
          </div>
        </div>
      ) : (
        <Button
          size="sm"
          variant="outline"
          onClick={() => {
            setAdding({});
          }}
        >
          <Plus aria-hidden />
          {t('quality.cleaning.limitColumns')}
        </Button>
      )}
    </div>
  );
}

function PreviewBox({ rules }: { rules: CleaningRuleWrite[] }) {
  const { t } = useTranslation();
  const base = useId();
  const [value, setValue] = useState('');
  const preview = usePreview();
  const r = preview.data;
  return (
    <section aria-labelledby={`${base}-title`} className="space-y-3 rounded-md border p-3">
      <h3 id={`${base}-title`} className="text-sm font-semibold">
        {t('quality.preview.title')}
      </h3>
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          preview.mutate({ value, rules });
        }}
      >
        <label className="grid flex-1 gap-1 text-sm" htmlFor={`${base}-value`}>
          <span>{t('quality.preview.value')}</span>
          <Input
            id={`${base}-value`}
            dir="auto"
            value={value}
            maxLength={2000}
            onChange={(e) => {
              setValue(e.target.value);
            }}
          />
        </label>
        <Button type="submit" variant="outline" disabled={preview.isPending}>
          <Eye aria-hidden />
          {t('quality.preview.run')}
        </Button>
      </form>
      <ProblemMessage error={preview.error} />
      {r && (
        <dl className="grid gap-1 text-sm sm:grid-cols-[auto_1fr] sm:gap-x-4" aria-live="polite">
          <dt className="text-muted-foreground">{t('quality.preview.before')}</dt>
          <dd>
            <Shown text={value} marks />
          </dd>
          <dt className="text-muted-foreground">{t('quality.preview.after')}</dt>
          <dd>
            {r.changed ? <Shown text={cellText(r.proposed, t)} marks /> : t('quality.preview.unchanged')}
          </dd>
          {r.appliedRules.length > 0 && (
            <>
              <dt className="text-muted-foreground">{t('quality.preview.rules')}</dt>
              <dd>{r.appliedRules.map((a) => t(`quality.cleaningType.${a.ruleType}.label`)).join('، ')}</dd>
            </>
          )}
          {r.invisibleChars.length > 0 && (
            <>
              <dt className="text-muted-foreground">{t('quality.preview.invisible')}</dt>
              <dd>
                <bdi dir="ltr">
                  {r.invisibleChars.map((c) => `${c.codepoint} ${c.name} @${String(c.index)}`).join(', ')}
                </bdi>
              </dd>
            </>
          )}
        </dl>
      )}
    </section>
  );
}

function RulesEditor({ workspaceId, profile }: { workspaceId: string; profile: CleaningProfileDto }) {
  const { t } = useTranslation();
  const base = useId();
  const { updateC } = useProfileMutations(workspaceId);
  const [draft, setDraft] = useState<Draft>(() => draftOf(profile));
  const [dirty, setDirty] = useState(false);
  const update = (type: CleaningRuleType, next: Partial<RuleState>) => {
    setDraft({ ...draft, [type]: { ...draft[type], ...next } });
    setDirty(true);
  };
  const spelling = [...SPELLING_RULES].filter((r) => draft[r].enabled);
  const rules = rulesOf(draft);
  return (
    <div className="space-y-4">
      {CLEANING_GROUPS.map((g) => (
        <fieldset key={g.id} className="space-y-2 rounded-md border p-3">
          <legend className="px-1 text-sm font-medium">{t(`quality.cleaningGroup.${g.id}`)}</legend>
          {g.types.map((type) => {
            const r = draft[type];
            const id = `${base}-${type}`;
            return (
              <div key={type} className="space-y-2">
                <label htmlFor={id} className="flex items-start gap-2 text-sm">
                  <input
                    id={id}
                    type="checkbox"
                    className="mt-0.5 size-4"
                    checked={r.enabled}
                    onChange={(e) => {
                      update(type, { enabled: e.target.checked });
                    }}
                  />
                  <span>
                    {t(`quality.cleaningType.${type}.label`)}
                    <span className="block text-xs text-muted-foreground">
                      {t(`quality.cleaningType.${type}.hint`)}
                    </span>
                  </span>
                </label>
                {r.enabled && (
                  <div className="space-y-2 ps-6">
                    <ParamFields
                      specs={CLEANING_PARAMS[type]}
                      params={r.params}
                      onChange={(params) => {
                        update(type, { params });
                      }}
                    />
                    <TargetsEditor
                      workspaceId={workspaceId}
                      targets={r.targets}
                      onChange={(targets) => {
                        update(type, { targets });
                      }}
                    />
                  </div>
                )}
              </div>
            );
          })}
        </fieldset>
      ))}
      {spelling.length > 0 && (
        <Alert>
          <TriangleAlert aria-hidden />
          <AlertDescription>
            <p>{t('quality.cleaning.spellingWarning')}</p>
          </AlertDescription>
        </Alert>
      )}
      <ProblemMessage error={updateC.error} />
      <div className="flex items-center gap-3">
        <Button
          disabled={!dirty || updateC.isPending}
          onClick={() => {
            updateC.mutate(
              { id: profile.id, name: profile.name, rules },
              {
                onSuccess: () => {
                  setDirty(false);
                },
              },
            );
          }}
        >
          <Save aria-hidden />
          {t('quality.cleaning.saveRules')}
        </Button>
        <p role="status" className="text-sm text-muted-foreground">
          {dirty ? t('quality.cleaning.unsaved') : ''}
        </p>
      </div>
      <PreviewBox rules={rules} />
    </div>
  );
}

function ProfileSection({
  workspaceId,
  profiles,
  profile,
  onSelect,
}: {
  workspaceId: string;
  profiles: CleaningProfileDto[];
  profile: CleaningProfileDto | undefined;
  onSelect: (id: string) => void;
}) {
  const { t } = useTranslation();
  const base = useId();
  const { createC, removeC } = useProfileMutations(workspaceId);
  const [newName, setNewName] = useState('');
  return (
    <section aria-labelledby={`${base}-title`} className="space-y-4">
      <h2 id={`${base}-title`} className="text-base font-semibold">
        {t('quality.profile.cleaningTitle')}
      </h2>
      <div className="flex flex-wrap items-end gap-3">
        <label className="grid gap-1 text-sm" htmlFor={`${base}-profile`}>
          <span>{t('quality.profile.label')}</span>
          <NativeSelect
            id={`${base}-profile`}
            className="w-64"
            value={profile?.id ?? ''}
            onChange={(e) => {
              onSelect(e.target.value);
            }}
          >
            {profiles.map((p) => (
              <option key={p.id} value={p.id}>
                {p.isDefault ? t('quality.profile.defaultName', { name: p.name }) : p.name}
              </option>
            ))}
          </NativeSelect>
        </label>
        <form
          className="flex items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            // A new profile starts from the current one's rules, so it is a copy to adjust.
            const rules = (profile?.rules ?? []).map((r) => ({
              ruleType: r.ruleType,
              params: r.params,
              targets: r.targets,
              enabled: r.enabled,
            }));
            createC.mutate(
              { name: newName.trim(), rules },
              {
                onSuccess: (p) => {
                  setNewName('');
                  onSelect(p.id);
                },
              },
            );
          }}
        >
          <label className="grid gap-1 text-sm" htmlFor={`${base}-new`}>
            <span>{t('quality.profile.newName')}</span>
            <Input
              id={`${base}-new`}
              dir="auto"
              className="w-56"
              value={newName}
              maxLength={120}
              onChange={(e) => {
                setNewName(e.target.value);
              }}
            />
          </label>
          <Button type="submit" variant="outline" disabled={!newName.trim() || createC.isPending}>
            <Plus aria-hidden />
            {t('quality.profile.create')}
          </Button>
        </form>
        {profile && !profile.isDefault && (
          <Button
            variant="ghost"
            disabled={removeC.isPending}
            onClick={() => {
              removeC.mutate(profile.id, {
                onSuccess: () => {
                  const other = profiles.find((p) => p.id !== profile.id);
                  if (other) onSelect(other.id);
                },
              });
            }}
          >
            <Trash2 aria-hidden />
            {t('quality.profile.delete')}
          </Button>
        )}
      </div>
      <ProblemMessage error={createC.error ?? removeC.error} />
      {profile && (
        <RulesEditor
          key={`${profile.id}:${String(profile.version)}`}
          workspaceId={workspaceId}
          profile={profile}
        />
      )}
    </section>
  );
}

// ------------------------------------------------------------------ proposals
function ProposalRow({
  p,
  fileName,
  selected,
  marks,
  onToggle,
  onOpen,
}: {
  p: ProposalDto;
  fileName: string | undefined;
  selected: boolean;
  marks: boolean;
  onToggle: (checked: boolean) => void;
  onOpen: OpenCell;
}) {
  const { t } = useTranslation();
  const decidable = ['proposed', 'approved', 'rejected'].includes(p.status);
  return (
    <tr className="border-b align-top">
      <td className="py-2">
        <input
          type="checkbox"
          className="size-4"
          disabled={!decidable}
          checked={selected}
          aria-label={t('quality.proposal.select', { ref: p.location.ref ?? '' })}
          onChange={(e) => {
            onToggle(e.target.checked);
          }}
        />
      </td>
      <td className="py-2">
        <LocationButton location={p.location} fileName={fileName} onOpen={onOpen} />
      </td>
      <td className="py-2">
        <Shown text={cellText(p.originalValue, t)} marks={marks} />
      </td>
      <td className="py-2">
        <Shown text={cellText(p.proposedValue, t)} marks={marks} />
      </td>
      <td className="py-2 text-xs">
        {p.appliedRules.map((a) => t(`quality.cleaningType.${a.ruleType}.label`)).join('، ')}
        {p.invisibleChars.length > 0 && (
          <div className="text-muted-foreground">
            <bdi dir="ltr">{p.invisibleChars.map((c) => c.name).join(', ')}</bdi>
          </div>
        )}
      </td>
      <td className="py-2">
        <Badge variant={STATUS_VARIANT[p.status] ?? 'outline'}>
          {t(`quality.proposalStatus.${p.status}`)}
        </Badge>
      </td>
    </tr>
  );
}

function ProposalsSection({
  workspaceId,
  runId,
  onOpen,
}: {
  workspaceId: string;
  runId: string;
  onOpen: OpenCell;
}) {
  const { t } = useTranslation();
  const base = useId();
  const [filters, setFilters] = useState<ProposalFilters>({});
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [marks, setMarks] = useState(true);
  const [status, setStatus] = useState('');
  const [risks, setRisks] = useState<Risk[] | null>(null);
  const counts = useProposalCounts(workspaceId, runId);
  const proposals = useProposals(workspaceId, runId, filters);
  const { decide, apply } = useProposalMutations(workspaceId, runId);
  const names = useFileNames(workspaceId);
  const items = proposals.data?.pages.flatMap((p) => p.items) ?? [];
  const c = counts.data;
  const approved = c?.byStatus.approved ?? 0;
  const bulkFilter = {
    ruleType: (filters.ruleType ?? null) as CleaningRuleWrite['ruleType'] | null,
    worksheetId: filters.worksheetId ?? null,
    fileId: filters.fileId ?? null,
    status: (['proposed', 'approved', 'rejected'].includes(filters.status ?? '') ? filters.status : null) as
      'proposed' | 'approved' | 'rejected' | null,
  };
  const toggle = (key: keyof ProposalFilters, value: string) => {
    setFilters({ ...filters, [key]: filters[key] === value ? undefined : value });
    setSelected(new Set());
  };
  const runDecision = (body: Parameters<typeof decide.mutate>[0]) => {
    decide.mutate(body, {
      onSuccess: (r) => {
        setSelected(new Set());
        setStatus(t('quality.proposal.decided', { count: r.changed, stale: r.stale }));
      },
      onError: (error) => {
        setStatus(problemText(error, t));
      },
    });
  };
  const runApply = (acknowledged?: string[]) => {
    apply.mutate(
      { acknowledged },
      {
        onSuccess: (r) => {
          setRisks(null);
          setStatus(
            r.remaining > 0
              ? t('quality.proposal.appliedMore', { count: r.applied, remaining: r.remaining })
              : t('quality.proposal.applied', { count: r.applied }),
          );
        },
        onError: (error) => {
          const found = acknowledged ? null : risksOf(error);
          setRisks(found);
          if (!found) setStatus(problemText(error, t));
        },
      },
    );
  };
  const ids = [...selected];
  const busy = decide.isPending || apply.isPending;
  return (
    <section aria-labelledby={`${base}-title`} className="space-y-4">
      <h2 id={`${base}-title`} className="text-base font-semibold">
        {t('quality.proposal.title')}
      </h2>
      <p className="text-sm text-muted-foreground">{t('quality.proposal.intro')}</p>
      {c && (
        <div className="space-y-2">
          <CountsBar
            label={t('quality.counts.byStatus')}
            items={PROPOSAL_STATUSES.map((s) => ({
              key: s,
              label: t(`quality.proposalStatus.${s}`),
              count: c.byStatus[s] ?? 0,
              variant: STATUS_VARIANT[s],
              selected: filters.status === s,
              onSelect: () => {
                toggle('status', s);
              },
            }))}
          />
          {Object.keys(c.byRule).length > 0 && (
            <CountsBar
              label={t('quality.counts.byRule')}
              items={Object.entries(c.byRule).map(([rule, n]) => ({
                key: rule,
                label: t(`quality.cleaningType.${rule}.label`, { defaultValue: rule }),
                count: n,
                selected: filters.ruleType === rule,
                onSelect: () => {
                  toggle('ruleType', rule);
                },
              }))}
            />
          )}
        </div>
      )}
      <div
        className="flex flex-wrap items-center gap-2"
        role="toolbar"
        aria-label={t('quality.proposal.toolbar')}
      >
        <Button
          size="sm"
          variant="outline"
          disabled={ids.length === 0 || busy}
          onClick={() => {
            runDecision({ approve: ids });
          }}
        >
          <Check aria-hidden />
          {t('quality.proposal.approveSelected', { count: ids.length })}
        </Button>
        <Button
          size="sm"
          variant="outline"
          disabled={ids.length === 0 || busy}
          onClick={() => {
            runDecision({ reject: ids });
          }}
        >
          <X aria-hidden />
          {t('quality.proposal.rejectSelected', { count: ids.length })}
        </Button>
        <Button
          size="sm"
          variant="ghost"
          disabled={ids.length === 0 || busy}
          onClick={() => {
            runDecision({ reset: ids });
          }}
        >
          <RotateCcw aria-hidden />
          {t('quality.proposal.resetSelected')}
        </Button>
        <span className="mx-1 h-6 w-px bg-border" aria-hidden />
        <Button
          size="sm"
          variant="outline"
          disabled={busy || items.length === 0}
          onClick={() => {
            runDecision({ approveAll: bulkFilter });
          }}
        >
          {t('quality.proposal.approveAll')}
        </Button>
        <Button
          size="sm"
          variant="outline"
          disabled={busy || items.length === 0}
          onClick={() => {
            runDecision({ rejectAll: bulkFilter });
          }}
        >
          {t('quality.proposal.rejectAll')}
        </Button>
        <span className="mx-1 h-6 w-px bg-border" aria-hidden />
        <Button
          size="sm"
          disabled={approved === 0 || busy}
          onClick={() => {
            runApply();
          }}
        >
          <Wand2 aria-hidden />
          {t('quality.proposal.apply', { count: approved })}
        </Button>
        <label className="ms-auto flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            className="size-4"
            checked={marks}
            onChange={(e) => {
              setMarks(e.target.checked);
            }}
          />
          {t('quality.proposal.showMarks')}
        </label>
      </div>
      {(filters.status ?? filters.ruleType) && (
        <p className="text-xs text-muted-foreground">{t('quality.proposal.filterNote')}</p>
      )}
      <p role="status" aria-live="polite" className="min-h-5 text-sm">
        {status}
      </p>
      <ProblemMessage error={counts.error ?? proposals.error} />
      {proposals.isPending && <p role="status">{t('workspaces.loading')}</p>}
      {proposals.data && items.length === 0 && (
        <p className="text-sm text-muted-foreground">{t('quality.proposal.none')}</p>
      )}
      {items.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <caption className="sr-only">{t('quality.proposal.title')}</caption>
            <thead>
              <tr className="border-b">
                <th scope="col" className="py-2">
                  <span className="sr-only">{t('quality.proposal.selectCol')}</span>
                </th>
                {(['location', 'original', 'proposed', 'rules', 'status'] as const).map((h) => (
                  <th key={h} scope="col" className="py-2 text-start font-medium">
                    {t(`quality.proposal.col.${h}`)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {items.map((p) => (
                <ProposalRow
                  key={p.id}
                  p={p}
                  fileName={names.get(p.location.fileId)}
                  selected={selected.has(p.id)}
                  marks={marks}
                  onOpen={onOpen}
                  onToggle={(checked) => {
                    const next = new Set(selected);
                    if (checked) next.add(p.id);
                    else next.delete(p.id);
                    setSelected(next);
                  }}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {proposals.hasNextPage && (
        <Button
          variant="outline"
          disabled={proposals.isFetchingNextPage}
          onClick={() => {
            void proposals.fetchNextPage();
          }}
        >
          {t('quality.loadMore')}
        </Button>
      )}
      <RiskDialog
        risks={risks}
        busy={apply.isPending}
        onConfirm={runApply}
        onCancel={() => {
          setRisks(null);
        }}
      />
    </section>
  );
}

// ------------------------------------------------------------------ page
export function CleaningPage({ onOpenCell }: { onOpenCell: OpenCell }) {
  const { t } = useTranslation();
  const workspace = useActiveWorkspace((s) => s.workspace);
  const wsId = workspace?.id ?? '';
  const profiles = useCleaningProfiles(wsId);
  const runs = useRuns(wsId, 'cleaning');
  const [profileId, setProfileId] = useState<string | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const shownRun = runId ?? runs.data?.[0]?.id ?? null;
  const run = useRun(wsId, 'cleaning', shownRun);
  if (!workspace) {
    return (
      <Card>
        <CardContent className="py-8 text-center text-sm text-muted-foreground">
          {t('files.noWorkspace')}
        </CardContent>
      </Card>
    );
  }
  const list = profiles.data ?? [];
  const profile = list.find((p) => p.id === profileId) ?? list.find((p) => p.isDefault) ?? list[0];
  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle>
            <h1>{t('quality.cleaningTitle')}</h1>
          </CardTitle>
          <p className="text-sm text-muted-foreground">{t('quality.cleaningIntro')}</p>
        </CardHeader>
        <CardContent className="space-y-6">
          <ProblemMessage error={profiles.error} />
          {profiles.isPending && <p role="status">{t('workspaces.loading')}</p>}
          {list.length > 0 && (
            <ProfileSection workspaceId={wsId} profiles={list} profile={profile} onSelect={setProfileId} />
          )}
        </CardContent>
      </Card>
      <Card>
        <CardContent className="space-y-6 pt-6">
          <RunPanel
            workspaceId={wsId}
            kind="cleaning"
            profileId={profile?.id ?? null}
            runId={shownRun}
            onRunChange={setRunId}
          />
          {shownRun && isRunDone(run.data) && (
            <ProposalsSection
              key={`${shownRun}:${run.data?.status ?? ''}`}
              workspaceId={wsId}
              runId={shownRun}
              onOpen={onOpenCell}
            />
          )}
        </CardContent>
      </Card>
    </div>
  );
}
