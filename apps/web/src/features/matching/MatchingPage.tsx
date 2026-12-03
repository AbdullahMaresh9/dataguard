import { Play, Plus } from 'lucide-react';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { MatchingRunDto } from '@/api/client';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { NativeSelect } from '@/components/ui/native-select';
import { useActiveWorkspace } from '@/features/files/activeWorkspace';
import type { OpenCell } from '@/features/quality/common';
import { ProblemMessage } from '@/features/workspaces/ProblemMessage';
import { useJob } from '@/features/workspaces/useWorkspaces';

import { draftOf, emptyDraft, ProfileEditor } from './ProfileEditor';
import { ReconcileSection } from './ReconcileSection';
import { ResultsSection, SimilarityWarning } from './ResultsSection';
import {
  isMatchRunDone,
  useMatchingProfiles,
  useMatchingRun,
  useMatchingRuns,
  useStartMatchingRun,
} from './useMatching';

function RunProgress({ run }: { run: MatchingRunDto }) {
  const { t } = useTranslation();
  const job = useJob(run.jobId && !isMatchRunDone(run) ? run.jobId : null);
  const p = job.data?.progress != null ? Math.round(job.data.progress * 100) : null;
  const code = typeof run.stats.code === 'string' ? run.stats.code : null;
  return (
    <p role="status" aria-live="polite" className="text-sm">
      {t(`quality.runStatus.${run.status}`)}
      {p !== null && !isMatchRunDone(run) && ` — ${String(p)}%`}
      {run.status === 'failed' &&
        ` — ${code ? t(`matching.failure.${code}`, { defaultValue: code }) : typeof run.stats.error === 'string' ? run.stats.error : ''}`}
    </p>
  );
}

export function MatchingPage({ onOpenCell }: { onOpenCell: OpenCell }) {
  const { t } = useTranslation();
  const base = useId();
  const workspace = useActiveWorkspace((s) => s.workspace);
  const wsId = workspace?.id ?? '';
  const profiles = useMatchingProfiles(wsId);
  const runs = useMatchingRuns(wsId);
  const start = useStartMatchingRun(wsId);
  const [profileId, setProfileId] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [runId, setRunId] = useState<string | null>(null);
  const shownRunId = runId ?? runs.data?.[0]?.id ?? null;
  const run = useMatchingRun(wsId, shownRunId);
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
  const profile = creating ? undefined : (list.find((p) => p.id === profileId) ?? list[0]);
  const editing = creating || list.length === 0 ? emptyDraft() : profile ? draftOf(profile) : null;
  const busy = start.isPending || (run.data !== undefined && !isMatchRunDone(run.data));
  const runProfile = list.find((p) => p.id === run.data?.profileId);
  const rerun = (pid: string | null | undefined) =>
    pid
      ? () => {
          start.mutate(pid, {
            onSuccess: (r) => {
              setRunId(r.runId);
            },
          });
        }
      : undefined;
  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle>
            <h1>{t('matching.title')}</h1>
          </CardTitle>
          <p className="text-sm text-muted-foreground">{t('matching.intro')}</p>
        </CardHeader>
        <CardContent className="space-y-6">
          <SimilarityWarning />
          <ProblemMessage error={profiles.error} />
          {profiles.isPending && <p role="status">{t('workspaces.loading')}</p>}
          {list.length > 0 && (
            <div className="flex flex-wrap items-end gap-3">
              <label className="grid gap-1 text-sm" htmlFor={`${base}-profile`}>
                <span>{t('matching.profile.label')}</span>
                <NativeSelect
                  id={`${base}-profile`}
                  className="w-72"
                  value={creating ? '' : (profile?.id ?? '')}
                  onChange={(e) => {
                    setCreating(false);
                    setProfileId(e.target.value || null);
                  }}
                >
                  {creating && <option value="">{t('matching.profile.new')}</option>}
                  {list.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </NativeSelect>
              </label>
              <Button
                variant="outline"
                onClick={() => {
                  setCreating(true);
                }}
              >
                <Plus aria-hidden />
                {t('matching.profile.new')}
              </Button>
            </div>
          )}
          {profiles.data && editing && (
            <ProfileEditor
              key={creating ? 'new' : `${profile?.id ?? 'none'}:${String(profile?.version ?? 0)}`}
              workspaceId={wsId}
              initial={editing}
              onSaved={(p) => {
                setCreating(false);
                setProfileId(p.id);
              }}
              onDeleted={() => {
                setProfileId(null);
              }}
            />
          )}
        </CardContent>
      </Card>
      <Card>
        <CardContent className="space-y-6 pt-6">
          <div className="flex flex-wrap items-end gap-3">
            <Button
              disabled={!profile || busy}
              onClick={() => {
                if (profile)
                  start.mutate(profile.id, {
                    onSuccess: (r) => {
                      setRunId(r.runId);
                    },
                  });
              }}
            >
              <Play aria-hidden />
              {t('matching.run.start')}
            </Button>
            {(runs.data?.length ?? 0) > 0 && (
              <label className="grid gap-1 text-sm" htmlFor={`${base}-run`}>
                <span>{t('quality.run.shown')}</span>
                <NativeSelect
                  id={`${base}-run`}
                  className="w-80"
                  value={shownRunId ?? ''}
                  onChange={(e) => {
                    setRunId(e.target.value || null);
                  }}
                >
                  {(runs.data ?? []).map((r) => (
                    <option key={r.id} value={r.id}>
                      {t('quality.run.option', {
                        profile: r.profileName,
                        at: new Date(r.startedAt).toLocaleString(),
                        status: t(`quality.runStatus.${r.status}`),
                      })}
                      {r.stale ? ` · ${t('matching.stale.badge')}` : ''}
                    </option>
                  ))}
                </NativeSelect>
              </label>
            )}
          </div>
          {!profile && <p className="text-sm text-muted-foreground">{t('matching.run.needProfile')}</p>}
          <ProblemMessage error={start.error ?? run.error} />
          {run.data && <RunProgress run={run.data} />}
          {run.data && (run.data.status === 'completed' || run.data.status === 'superseded') && (
            <ResultsSection
              key={run.data.id}
              workspaceId={wsId}
              run={run.data}
              profile={runProfile}
              onOpen={onOpenCell}
              rerunBusy={busy}
              onRerun={rerun(run.data.profileId)}
            />
          )}
          {run.data?.status === 'completed' && run.data.targetWorksheetId && (
            <ReconcileSection key={`r-${run.data.id}`} workspaceId={wsId} run={run.data} />
          )}
        </CardContent>
      </Card>
    </div>
  );
}
