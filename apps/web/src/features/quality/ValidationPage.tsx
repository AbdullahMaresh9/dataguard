import { Check, EyeOff, Pencil, Plus, RotateCcw, Trash2 } from 'lucide-react';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { IssueDto, TargetDto, ValidationProfileDto, ValidationRuleDto } from '@/api/client';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { NativeSelect } from '@/components/ui/native-select';
import { useActiveWorkspace } from '@/features/files/activeWorkspace';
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
  ValueText,
  type OpenCell,
  type Risk,
} from './common';
import { MappingPanel } from './MappingPanel';
import {
  compact,
  defaultsOf,
  VALIDATION_PARAMS,
  VALIDATION_TYPES,
  type ValidationRuleType,
} from './ruleParams';
import {
  useIssueCounts,
  useIssueMutations,
  isRunDone,
  useIssues,
  useProfileMutations,
  useRun,
  useRuns,
  useValidationProfiles,
  type IssueFilters,
} from './useQuality';

const SEVERITIES = ['critical', 'warning', 'info'] as const;
const ISSUE_STATUSES = ['open', 'resolved', 'ignored', 'superseded'] as const;
const SEVERITY_VARIANT = { critical: 'destructive', warning: 'secondary', info: 'outline' } as const;
type Scope = ValidationRuleDto['scope'];

// ------------------------------------------------------------------ rule editor
interface RuleDraft {
  id?: string;
  ruleType: ValidationRuleType;
  scope: Scope;
  target: TargetDto;
  params: Record<string, unknown>;
  severity: (typeof SEVERITIES)[number];
  enabled: boolean;
}

const newDraft = (): RuleDraft => ({
  ruleType: 'required',
  scope: 'column',
  target: {},
  params: {},
  severity: 'warning',
  enabled: true,
});

function RuleDialog({
  workspaceId,
  profileId,
  draft,
  onClose,
}: {
  workspaceId: string;
  profileId: string;
  draft: RuleDraft | null;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const base = useId();
  const { addRule, updateRule } = useProfileMutations(workspaceId);
  const [rule, setRule] = useState<RuleDraft>(draft ?? newDraft());
  const mutation = rule.id ? updateRule : addRule;
  const needsTarget = rule.scope === 'column' || rule.ruleType === 'cross_field';
  return (
    <Dialog
      open={draft !== null}
      onOpenChange={(o) => {
        if (!o) onClose();
      }}
    >
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogTitle>{t(rule.id ? 'quality.rule.edit' : 'quality.rule.add')}</DialogTitle>
        <DialogDescription>{t(`quality.validationType.${rule.ruleType}.hint`)}</DialogDescription>
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            const body = {
              ruleType: rule.ruleType,
              scope: rule.scope,
              target: needsTarget ? rule.target : {},
              params: compact(rule.params),
              severity: rule.severity,
              enabled: rule.enabled,
            };
            const done = { onSuccess: onClose };
            if (rule.id) updateRule.mutate({ ruleId: rule.id, rule: body }, done);
            else addRule.mutate({ profileId, rule: body }, done);
          }}
        >
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="grid gap-1 text-sm" htmlFor={`${base}-type`}>
              <span>{t('quality.rule.type')}</span>
              <NativeSelect
                id={`${base}-type`}
                value={rule.ruleType}
                onChange={(e) => {
                  const ruleType = e.target.value as ValidationRuleType;
                  setRule({ ...rule, ruleType, params: defaultsOf(VALIDATION_PARAMS[ruleType]) });
                }}
              >
                {VALIDATION_TYPES.map((v) => (
                  <option key={v} value={v}>
                    {t(`quality.validationType.${v}.label`)}
                  </option>
                ))}
              </NativeSelect>
            </label>
            <label className="grid gap-1 text-sm" htmlFor={`${base}-scope`}>
              <span>{t('quality.rule.scope')}</span>
              <NativeSelect
                id={`${base}-scope`}
                value={rule.scope === 'column' ? 'column' : 'sheet'}
                onChange={(e) => {
                  setRule({ ...rule, scope: e.target.value as Scope });
                }}
              >
                <option value="column">{t('quality.scopeKind.column')}</option>
                <option value="sheet">{t('quality.scopeKind.sheet')}</option>
              </NativeSelect>
            </label>
            <label className="grid gap-1 text-sm" htmlFor={`${base}-sev`}>
              <span>{t('quality.rule.severity')}</span>
              <NativeSelect
                id={`${base}-sev`}
                value={rule.severity}
                onChange={(e) => {
                  setRule({ ...rule, severity: e.target.value as RuleDraft['severity'] });
                }}
              >
                {SEVERITIES.map((s) => (
                  <option key={s} value={s}>
                    {t(`quality.severity.${s}`)}
                  </option>
                ))}
              </NativeSelect>
            </label>
          </div>
          {needsTarget && (
            <TargetPicker
              workspaceId={workspaceId}
              value={rule.target}
              onChange={(target) => {
                setRule({ ...rule, target });
              }}
            />
          )}
          <ParamFields
            key={rule.ruleType}
            specs={VALIDATION_PARAMS[rule.ruleType]}
            params={rule.params}
            onChange={(params) => {
              setRule({ ...rule, params });
            }}
          />
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              className="size-4"
              checked={rule.enabled}
              onChange={(e) => {
                setRule({ ...rule, enabled: e.target.checked });
              }}
            />
            {t('quality.rule.enabled')}
          </label>
          <ProblemMessage error={mutation.error} />
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={onClose}>
              {t('quality.cancel')}
            </Button>
            <Button type="submit" disabled={mutation.isPending}>
              {t('quality.rule.save')}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function paramSummary(rule: ValidationRuleDto): string {
  return Object.entries(rule.params)
    .filter(([k, v]) => v !== null && v !== '' && !['compoundPrefixes', 'compoundSuffixes'].includes(k))
    .map(([k, v]) => `${k}=${Array.isArray(v) ? v.join('|') : String(v)}`)
    .join(' · ');
}

function ProfileSection({
  workspaceId,
  profiles,
  profile,
  onSelect,
}: {
  workspaceId: string;
  profiles: ValidationProfileDto[];
  profile: ValidationProfileDto | undefined;
  onSelect: (id: string) => void;
}) {
  const { t } = useTranslation();
  const base = useId();
  const { createV, removeV, removeRule } = useProfileMutations(workspaceId);
  const [editing, setEditing] = useState<RuleDraft | null>(null);
  const [newName, setNewName] = useState('');
  return (
    <section aria-labelledby={`${base}-title`} className="space-y-4">
      <h2 id={`${base}-title`} className="text-base font-semibold">
        {t('quality.profile.validationTitle')}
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
            createV.mutate(newName.trim(), {
              onSuccess: (p) => {
                setNewName('');
                onSelect(p.id);
              },
            });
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
          <Button type="submit" variant="outline" disabled={!newName.trim() || createV.isPending}>
            <Plus aria-hidden />
            {t('quality.profile.create')}
          </Button>
        </form>
        {profile && !profile.isDefault && (
          <Button
            variant="ghost"
            disabled={removeV.isPending}
            onClick={() => {
              removeV.mutate(profile.id, {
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
      <ProblemMessage error={createV.error ?? removeV.error ?? removeRule.error} />
      {profile && (
        <>
          <table className="w-full text-sm">
            <caption className="sr-only">{t('quality.rule.listCaption', { name: profile.name })}</caption>
            <thead>
              <tr className="border-b">
                <th scope="col" className="py-2 text-start font-medium">
                  {t('quality.rule.type')}
                </th>
                <th scope="col" className="py-2 text-start font-medium">
                  {t('quality.target.label')}
                </th>
                <th scope="col" className="py-2 text-start font-medium">
                  {t('quality.rule.severity')}
                </th>
                <th scope="col" className="py-2 text-start font-medium">
                  {t('quality.rule.params')}
                </th>
                <th scope="col" className="py-2 text-start font-medium">
                  <span className="sr-only">{t('quality.actions')}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {profile.rules.map((r) => (
                <tr key={r.id} className={r.enabled ? 'border-b' : 'border-b text-muted-foreground'}>
                  <td className="py-1">
                    {t(`quality.validationType.${r.ruleType}.label`)}
                    {!r.enabled && ` (${t('quality.rule.disabled')})`}
                  </td>
                  <td className="py-1">
                    {r.scope === 'column' || r.ruleType === 'cross_field' ? (
                      <TargetText target={r.target} workspaceId={workspaceId} />
                    ) : (
                      t('quality.target.everywhere')
                    )}
                  </td>
                  <td className="py-1">
                    <Badge variant={SEVERITY_VARIANT[r.severity]}>
                      {t(`quality.severity.${r.severity}`)}
                    </Badge>
                  </td>
                  <td className="py-1">
                    <bdi dir="ltr" className="text-xs">
                      {paramSummary(r)}
                    </bdi>
                  </td>
                  <td className="py-1 text-end whitespace-nowrap">
                    <Button
                      size="icon-sm"
                      variant="ghost"
                      aria-label={t('quality.rule.editNamed', {
                        name: t(`quality.validationType.${r.ruleType}.label`),
                      })}
                      onClick={() => {
                        setEditing({
                          id: r.id,
                          ruleType: r.ruleType,
                          scope: r.scope,
                          target: r.target,
                          params: r.params,
                          severity: r.severity,
                          enabled: r.enabled,
                        });
                      }}
                    >
                      <Pencil aria-hidden />
                    </Button>
                    <Button
                      size="icon-sm"
                      variant="ghost"
                      aria-label={t('quality.rule.deleteNamed', {
                        name: t(`quality.validationType.${r.ruleType}.label`),
                      })}
                      disabled={removeRule.isPending}
                      onClick={() => {
                        removeRule.mutate(r.id);
                      }}
                    >
                      <Trash2 aria-hidden />
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {profile.rules.length === 0 && (
            <p className="text-sm text-muted-foreground">{t('quality.rule.none')}</p>
          )}
          <Button
            variant="outline"
            onClick={() => {
              setEditing(newDraft());
            }}
          >
            <Plus aria-hidden />
            {t('quality.rule.add')}
          </Button>
          {editing && (
            <RuleDialog
              key={editing.id ?? 'new'}
              workspaceId={workspaceId}
              profileId={profile.id}
              draft={editing}
              onClose={() => {
                setEditing(null);
              }}
            />
          )}
        </>
      )}
    </section>
  );
}

// ------------------------------------------------------------------ issues
function IssueRow({
  issue,
  fileName,
  workspaceId,
  onOpen,
  onStatus,
}: {
  issue: IssueDto;
  fileName: string | undefined;
  workspaceId: string;
  onOpen: OpenCell;
  onStatus: (text: string) => void;
}) {
  const { t } = useTranslation();
  const { setStatus, applySuggestion } = useIssueMutations(workspaceId);
  const [risks, setRisks] = useState<Risk[] | null>(null);
  const apply = (acknowledged?: string[]) => {
    applySuggestion.mutate(
      { id: issue.id, acknowledged },
      {
        onSuccess: () => {
          setRisks(null);
          onStatus(t('quality.issue.applied', { ref: issue.location.ref ?? '' }));
        },
        onError: (error) => {
          const found = acknowledged ? null : risksOf(error);
          setRisks(found);
          if (!found) onStatus(problemText(error, t));
        },
      },
    );
  };
  const open = issue.status === 'open';
  return (
    <tr className="border-b align-top">
      <td className="py-2">
        <LocationButton location={issue.location} fileName={fileName} onOpen={onOpen} />
      </td>
      <td className="py-2">
        <Badge variant={SEVERITY_VARIANT[issue.severity]}>{t(`quality.severity.${issue.severity}`)}</Badge>
        <div className="mt-1 text-xs text-muted-foreground">
          {t(`quality.validationType.${issue.ruleType}.label`, { defaultValue: issue.ruleType })}
        </div>
      </td>
      <td className="py-2">
        {t(issue.explanationKey, { ...issue.explanationParams, defaultValue: issue.explanationKey })}
        {issue.changedSinceRun && (
          <div className="text-xs text-muted-foreground">{t('quality.issue.changedSinceRun')}</div>
        )}
      </td>
      <td className="py-2">
        <ValueText cell={issue.originalValue} />
      </td>
      <td className="py-2">{issue.suggestedValue ? <ValueText cell={issue.suggestedValue} /> : '—'}</td>
      <td className="py-2">
        {t(`quality.issueStatus.${issue.status}`)}
        {issue.statusReason && <div className="text-xs text-muted-foreground">{issue.statusReason}</div>}
      </td>
      <td className="py-2 text-end whitespace-nowrap">
        {open && issue.suggestedValue && !issue.changedSinceRun && (
          <Button
            size="sm"
            variant="outline"
            disabled={applySuggestion.isPending}
            onClick={() => {
              apply();
            }}
          >
            <Check aria-hidden />
            {t('quality.issue.applySuggestion')}
          </Button>
        )}
        {open && (
          <Button
            size="sm"
            variant="ghost"
            disabled={setStatus.isPending}
            onClick={() => {
              setStatus.mutate({ id: issue.id, status: 'ignored', reason: t('quality.issue.ignoredReason') });
            }}
          >
            <EyeOff aria-hidden />
            {t('quality.issue.ignore')}
          </Button>
        )}
        {issue.status === 'ignored' && (
          <Button
            size="sm"
            variant="ghost"
            disabled={setStatus.isPending}
            onClick={() => {
              setStatus.mutate({ id: issue.id, status: 'open' });
            }}
          >
            <RotateCcw aria-hidden />
            {t('quality.issue.reopen')}
          </Button>
        )}
        <RiskDialog
          risks={risks}
          busy={applySuggestion.isPending}
          onConfirm={apply}
          onCancel={() => {
            setRisks(null);
          }}
        />
      </td>
    </tr>
  );
}

function IssuesSection({
  workspaceId,
  runId,
  profile,
  onOpen,
}: {
  workspaceId: string;
  runId: string;
  profile: ValidationProfileDto | undefined;
  onOpen: OpenCell;
}) {
  const { t } = useTranslation();
  const base = useId();
  const [filters, setFilters] = useState<IssueFilters>({ status: 'open' });
  const [status, setStatus] = useState('');
  const counts = useIssueCounts(workspaceId, runId);
  const issues = useIssues(workspaceId, runId, filters);
  const names = useFileNames(workspaceId);
  const toggle = (key: keyof IssueFilters, value: string) => {
    setFilters({ ...filters, [key]: filters[key] === value ? undefined : value });
  };
  const ruleLabel = (ruleId: string) => {
    const r = profile?.rules.find((x) => x.id === ruleId);
    return r ? t(`quality.validationType.${r.ruleType}.label`) : t('quality.rule.removed');
  };
  const items = issues.data?.pages.flatMap((p) => p.items) ?? [];
  const c = counts.data;
  return (
    <section aria-labelledby={`${base}-title`} className="space-y-4">
      <h2 id={`${base}-title`} className="text-base font-semibold">
        {t('quality.issue.title')}
      </h2>
      {c && (
        <div className="space-y-2">
          <CountsBar
            label={t('quality.counts.bySeverity')}
            items={SEVERITIES.map((s) => ({
              key: s,
              label: t(`quality.severity.${s}`),
              count: c.bySeverity[s] ?? 0,
              variant: SEVERITY_VARIANT[s],
              selected: filters.severity === s,
              onSelect: () => {
                toggle('severity', s);
              },
            }))}
          />
          <CountsBar
            label={t('quality.counts.byStatus')}
            items={ISSUE_STATUSES.map((s) => ({
              key: s,
              label: t(`quality.issueStatus.${s}`),
              count: c.byStatus[s] ?? 0,
              selected: filters.status === s,
              onSelect: () => {
                toggle('status', s);
              },
            }))}
          />
          {Object.keys(c.byRule).length > 0 && (
            <CountsBar
              label={t('quality.counts.byRule')}
              items={Object.entries(c.byRule).map(([ruleId, n]) => ({
                key: ruleId,
                label: ruleLabel(ruleId),
                count: n,
                selected: filters.ruleId === ruleId,
                onSelect: () => {
                  toggle('ruleId', ruleId);
                },
              }))}
            />
          )}
        </div>
      )}
      <p role="status" aria-live="polite" className="min-h-5 text-sm">
        {status}
      </p>
      <ProblemMessage error={counts.error ?? issues.error} />
      {issues.isPending && <p role="status">{t('workspaces.loading')}</p>}
      {issues.data && items.length === 0 && (
        <p className="text-sm text-muted-foreground">{t('quality.issue.none')}</p>
      )}
      {items.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <caption className="sr-only">{t('quality.issue.title')}</caption>
            <thead>
              <tr className="border-b">
                {(['location', 'severity', 'explanation', 'original', 'suggestion', 'status'] as const).map(
                  (h) => (
                    <th key={h} scope="col" className="py-2 text-start font-medium">
                      {t(`quality.issue.col.${h}`)}
                    </th>
                  ),
                )}
                <th scope="col">
                  <span className="sr-only">{t('quality.actions')}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {items.map((i) => (
                <IssueRow
                  key={i.id}
                  issue={i}
                  fileName={names.get(i.location.fileId)}
                  workspaceId={workspaceId}
                  onOpen={onOpen}
                  onStatus={setStatus}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {issues.hasNextPage && (
        <Button
          variant="outline"
          disabled={issues.isFetchingNextPage}
          onClick={() => {
            void issues.fetchNextPage();
          }}
        >
          {t('quality.loadMore')}
        </Button>
      )}
    </section>
  );
}

// ------------------------------------------------------------------ page
export function ValidationPage({ onOpenCell }: { onOpenCell: OpenCell }) {
  const { t } = useTranslation();
  const workspace = useActiveWorkspace((s) => s.workspace);
  const wsId = workspace?.id ?? '';
  const profiles = useValidationProfiles(wsId);
  const runs = useRuns(wsId, 'validation');
  const [profileId, setProfileId] = useState<string | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const run = useRun(wsId, 'validation', runId ?? runs.data?.[0]?.id ?? null);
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
  const shownRun = runId ?? runs.data?.[0]?.id ?? null;
  const runDone = isRunDone(run.data);
  const shownProfile = list.find((p) => p.id === runs.data?.find((r) => r.id === shownRun)?.profileId);
  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle>
            <h1>{t('quality.validationTitle')}</h1>
          </CardTitle>
          <p className="text-sm text-muted-foreground">{t('quality.validationIntro')}</p>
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
            kind="validation"
            profileId={profile?.id ?? null}
            runId={shownRun}
            onRunChange={setRunId}
          />
          {shownRun && runDone && (
            <IssuesSection
              key={`${shownRun}:${run.data?.status ?? ''}`}
              workspaceId={wsId}
              runId={shownRun}
              profile={shownProfile}
              onOpen={onOpenCell}
            />
          )}
        </CardContent>
      </Card>
      <Card>
        <CardContent className="pt-6">
          <MappingPanel workspaceId={wsId} />
        </CardContent>
      </Card>
    </div>
  );
}
