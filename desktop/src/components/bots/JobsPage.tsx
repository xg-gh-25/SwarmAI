/**
 * JobsPage — every scheduled job in one list, the person's and SwarmAI's own, what failed
 * first and why under its name. A row opens in place: its full name, its last output and runs,
 * and what can be done with it.
 *
 * WRITES GO THROUGH CHAT: create, pause, resume, edit and delete hand a prompt to a chat tab,
 * because s_job-manager owns user-jobs.yaml; "let Swarm fix it" starts one with the error.
 * "Run now" is the one direct call (POST /api/jobs/run). SwarmAI's own jobs are not edited.
 *
 * SCHEDULES are shown in words in this computer's own time (utils/cronWords: the backend
 * evaluates cron in UTC); the expression itself, labelled UTC, is in the tooltip, and the New
 * Job form says the words live under its cron field.
 *
 * @exports JobsPage
 */
import { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { overlayQuery, invalidateOverlay } from '../layout/overlayQueries';
import { OverlayError, OverlayLoading } from '../layout/OverlayState';
import { OverlayDrawer } from '../layout/overlayShell';
import { classifyLoadError, isApiError } from '../../services/api';
import { jobsService, type JobRosterRow, type JobRunsResult } from '../../services/jobs';
import { parseSchedule, rawSchedule, scheduleText } from '../../utils/cronWords';
import { clockTime, dayKey } from '../inbox/parts';
import { jobFixPrompt } from '../inbox/chatPrompt';
import { jobHealth, type JobHealth } from './jobHealth';
import { clearOnEscape, PageHead, useBots } from './kit';
import { useEscape } from '../../hooks/useLayer';

type T = (key: string, opts?: Record<string, unknown>) => string;

/** Shown names for the backend's values (jobs/models.py JobResult.status, plus "never");
 *  a value not listed shows as it is. */
const STATUS_LABEL_KEY: Record<string, string> = {
  success: 'ui.JobsRunsOverlay.status_success',
  partial: 'ui.JobsRunsOverlay.status_partial',
  failed: 'ui.JobsRunsOverlay.status_failed',
  skipped: 'ui.JobsRunsOverlay.status_skipped',
  auth_failed: 'ui.JobsRunsOverlay.status_auth_failed',
  never: 'ui.JobsRunsOverlay.status_never',
};
const statusLabel = (t: T, status: string) => (STATUS_LABEL_KEY[status] ? t(STATUS_LABEL_KEY[status]) : status);

/** What a job does each run. The types only SwarmAI's own jobs use share one name. */
const TYPE_LABEL_KEY: Record<string, string> = {
  agent_task: 'ui.JobsRunsOverlay.type_agent_task',
  script: 'ui.JobsRunsOverlay.type_script',
  notify: 'ui.JobsRunsOverlay.type_notify',
};
const typeLabel = (t: T, type: string) => t(TYPE_LABEL_KEY[type] ?? 'ui.JobsRunsOverlay.type_builtin');

/** The line under the New Job form's cron field: when it will run, or what is missing. */
function willRun(t: T, schedule: string): string {
  const { kind } = parseSchedule(schedule);
  const when = scheduleText(t, schedule);
  if (kind === 'invalid') return t('ui.JobsRunsOverlay.cronShape');
  if (kind === 'raw') return t('ui.JobsRunsOverlay.runsRaw', { when });
  if (kind === 'never' || kind === 'after' || kind === 'event') return when;   // no clock time to place
  return t('ui.JobsRunsOverlay.runsWhen', { when });
}

/** A job's schedule in words; an `after:` schedule names the job it waits for. */
function jobSchedule(t: T, job: JobRosterRow, roster: JobRosterRow[]): string {
  return job.schedule
    ? scheduleText(t, job.schedule, { jobName: (id) => roster.find((j) => j.id === id)?.name })
    : '—';
}

const ORDER: Record<JobHealth, number> = { failing: 0, healthy: 1, idle: 2 };

/** The name without its explanation: "DDD Auto-Refresh (weekly ...)" is "DDD Auto-Refresh". */
const shortName = (name: string) => name.split(/ \(| — | – /)[0].trim() || name;

/** When it last ran: "today 13:30", "12/25 17:49". */
function lastRunText(iso: string | null, t: T): string {
  if (!iso) return '';
  const day = dayKey(iso);
  if (!day) return '';
  if (day === dayKey(new Date().toISOString())) return `${t('ui.InboxOverlay.time.today')} ${clockTime(iso)}`;
  const [, m, d] = day.split('-').map(Number);
  return `${m}/${d} ${clockTime(iso)}`;
}

type Filter = 'all' | 'failing' | 'user' | 'system';

export function JobsPage() {
  const { t } = useTranslation();
  const { picked, pick, toChat } = useBots();
  const q = useQuery(overlayQuery.jobsRoster());
  const [filter, setFilter] = useState<Filter>('all');
  const [words, setWords] = useState('');
  const [creating, setCreating] = useState(false);
  if (q.isError && !q.data) {
    return <OverlayError testid="jobs-load-error" retryTestid="jobs-load-retry" message={classifyLoadError(q.error, 'jobs')} onRetry={() => { void q.refetch(); }} />;
  }
  if (!q.data) return <OverlayLoading />;
  const roster = q.data;
  const fits = (j: JobRosterRow, f: Filter) => f === 'all' || (f === 'failing' ? jobHealth(j) === 'failing' : j.source === f);
  const find = words.trim().toLowerCase();
  const jobs = roster.filter((j) => fits(j, filter) && (!find || j.name.toLowerCase().includes(find)))
    .sort((a, b) => ORDER[jobHealth(a)] - ORDER[jobHealth(b)] || Number(a.source === 'system') - Number(b.source === 'system'));
  const failing = roster.filter((j) => jobHealth(j) === 'failing').length;
  return (
    <>
      <PageHead title={failing ? t('ui.Bots.jobsTitleFailing', { count: roster.length, failing }) : t(roster.length ? 'ui.Bots.jobsTitle' : 'ui.Bots.jobsNone', { count: roster.length })}
        sub={t('ui.Bots.jobsSub')}>
        <button type="button" className="btn-md btn-secondary" onClick={() => setCreating(true)} data-testid="jobs-new-btn">
          <span className="material-symbols-outlined icon-sm" aria-hidden>add</span>{t('ui.JobsRunsOverlay.newJob')}</button>
      </PageHead>
      <div className="bt-tools">
        {(['all', 'failing', 'user', 'system'] as Filter[]).map((f) => (
          <button key={f} type="button" className="bt-chip" aria-pressed={f === filter} onClick={() => setFilter(f)} data-testid={`jobs-filter-${f}`}>
            {t(`ui.Bots.jobsFilter_${f}`)}<b>{roster.filter((j) => fits(j, f)).length}</b></button>
        ))}
        <input className="bt-search" value={words} onChange={(e) => setWords(e.target.value)} placeholder={t('ui.Bots.jobsFind')} aria-label={t('ui.Bots.jobsFind')} data-testid="jobs-find" onKeyDown={clearOnEscape(words, setWords)} />
      </div>
      <div data-testid="jobs-roster">
        {jobs.length === 0 && <p className="bt-note" data-testid="jobs-empty">{roster.length ? t('ui.Bots.jobsFindNone') : t('ui.JobsPane.empty')}</p>}
        {jobs.map((j) => {
          const health = jobHealth(j);
          const open = picked.job === j.id;
          const last = lastRunText(j.lastRun, t);
          const state = j.enabled ? statusLabel(t, j.lastStatus) : t('ui.Bots.jobOff');
          return (
            <div key={j.id} className="bt-job" data-health={health} data-open={open || undefined} data-testid="job-card" data-job-id={j.id}>
              <button type="button" className="text-left" aria-expanded={open} title={j.name} onClick={() => pick('job', open ? null : j.id)}>
                <span className="bt-job-name min-w-0"><b>{shortName(j.name)}</b>{health === 'failing' && j.lastError && <small>{j.lastError}</small>}</span>
                <span className="bt-job-when" title={rawSchedule(t, j.schedule)} data-testid="job-when">{jobSchedule(t, j, roster)}</span>
                <span className="bt-job-last"><i aria-hidden />{[state, last].filter(Boolean).join(t('ui.Bots.comma'))}</span>
                <span className="bt-job-owner">{t(j.source === 'system' ? 'ui.Bots.jobsFilter_system' : 'ui.Bots.jobsFilter_user')}</span>
              </button>
              {open && <JobBody job={j} />}
            </div>
          );
        })}
      </div>
      {creating && <NewJobForm onDispatch={toChat} onCreated={() => setCreating(false)} onCancel={() => setCreating(false)} />}
    </>
  );
}

/** An open job: what it printed last, how it ran, and what can be done with it. */
function JobBody({ job }: { job: JobRosterRow }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const { toChat } = useBots();
  const [runs, setRuns] = useState<JobRunsResult | null | undefined>(undefined);
  const [state, setState] = useState<'idle' | 'running' | 'alreadyRunning' | 'error'>('idle');
  useEffect(() => {
    let alive = true;
    void jobsService.fetchJobRuns(job.id).then((r) => { if (alive) setRuns(r); }, () => { if (alive) setRuns(null); });
    return () => { alive = false; };
  }, [job.id, job.lastRun]);
  const runNow = async () => {
    setState('running');
    try {
      await jobsService.runJob(job.id);
      await invalidateOverlay(qc, 'jobs');
      setState('idle');
    } catch (e) {
      // 409: it runs already, and no second run was started
      setState(isApiError(e) && e.statusCode === 409 ? 'alreadyRunning' : 'error');
    }
  };
  const said = `the "${job.name}" job (id: ${job.id})`;
  return (
    <div className="bt-job-body" data-testid="job-detail">
      <p>{t('ui.Bots.jobAbout', { name: job.name, kind: typeLabel(t, job.type), count: job.totalRuns })}</p>
      {runs === undefined ? <p className="bt-note">{t('ui.JobsRunsOverlay.loading')}</p>
        : runs?.lastOutput ? <pre className="bt-output" data-testid="job-output">{runs.lastOutput}</pre> : <p className="bt-note">{t('ui.JobsRunsOverlay.noOutput')}</p>}
      {!!runs?.recent.length && (
        <p className="bt-note" data-testid="job-runs">{t('ui.JobsRunsOverlay.recentRuns')}: {runs.recent.slice(0, 8).map((r) => `${r.date} ${statusLabel(t, r.status)}`).join(' · ')}</p>
      )}
      {state === 'alreadyRunning' && <p className="bt-note" data-testid="job-run-already-running">{t('ui.JobsRunsOverlay.runNowAlreadyRunning')}</p>}
      {state === 'error' && <p className="bt-note" data-tone="error" role="alert" data-testid="job-run-error">{t('ui.JobsRunsOverlay.runNowFailed')}</p>}
      <div className="bt-acts">
        {jobHealth(job) === 'failing' && (
          <button type="button" className="btn-md btn-primary" onClick={() => toChat(jobFixPrompt({ id: job.id, name: job.name, error: job.lastError ?? '' }), true)}
            data-testid="job-action-fix">{t('ui.Bots.jobFix')}</button>
        )}
        <button type="button" className="btn-md btn-secondary" disabled={!job.enabled || state === 'running'} onClick={() => { void runNow(); }} data-testid="job-action-run-now">
          {state === 'running' ? t('ui.Bots.jobRunning') : t('ui.JobsRunsOverlay.runNow')}</button>
        {job.source !== 'system' && (
          <>
            <button type="button" className="btn-md btn-ghost" onClick={() => toChat(`${job.enabled ? 'pause' : 'resume'} ${said}`)}
              data-testid={`job-action-${job.enabled ? 'pause' : 'resume'}`}>{job.enabled ? t('ui.JobsRunsOverlay.pause') : t('ui.JobsRunsOverlay.resume')}</button>
            <button type="button" className="btn-md btn-ghost" onClick={() => toChat(`edit ${said}: `)} data-testid="job-action-edit">{t('common.button.edit')}</button>
            <button type="button" className="btn-md btn-ghost" onClick={() => toChat(`delete ${said}, confirm with me first`)} data-testid="job-action-delete">{t('common.button.delete')}</button>
          </>
        )}
      </div>
    </div>
  );
}

// ── New Job form (minimal 4 fields → chat inject) ───────────────────

const CRON_TYPES = ['agent_task', 'script'] as const;
type JobType = (typeof CRON_TYPES)[number];

function NewJobForm({ onDispatch, onCreated, onCancel }: {
  /** false: no chat could take it, and what was typed stays */
  onDispatch: (prompt: string) => boolean; onCreated: () => void; onCancel: () => void;
}) {
  const { t } = useTranslation();
  const [name, setName] = useState('');
  const [schedule, setSchedule] = useState('');
  const [type, setType] = useState<JobType>('agent_task');
  const [prompt, setPrompt] = useState('');
  const [err, setErr] = useState<string | null>(null);
  useEscape(true, onCancel);

  const submit = useCallback(() => {
    const n = name.trim();
    const s = schedule.trim();
    const p = prompt.trim();
    if (!n || !s || !p) { setErr(t('ui.JobsRunsOverlay.requiredErr')); return; }
    // Hand inline Swarm the FULL context in one structured message + name the create
    // path explicitly, so it creates the job via s_job-manager in one step rather
    // than inferring intent (mirror of ToDo dispatch handing full context to chat).
    // The overlay never writes yaml itself — s_job-manager owns cron/type/tool
    // validation + user-jobs.yaml integrity, and the human confirms before send
    // (dispatch is autoSend:false) and again at the skill's create gate (HITL).
    // Field placement differs by type — spell it out so inline Swarm creates a
    // RUNNABLE job (E2E proved a script command left in `prompt` fails run-now with
    // "No command configured"; executor._handle_script reads job.config.command):
    //  - agent_task → the run instruction goes in the `prompt` field
    //  - script     → the shell command goes in `config.command` (NOT prompt)
    // Gate the script instruction on the ACTUAL script type (not "anything that
    // isn't agent_task") so a future 3rd CRON_TYPE can't silently inherit the
    // config.command note — default to the neutral prompt phrasing (adversarial LOW).
    const bodyLine = type === 'script'
      ? `- Command (shell — put this in config.command, NOT the prompt field): ${p}`
      : `- Prompt (what Swarm should do each run): ${p}`;
    const landed = onDispatch(
      [
        `Create a new scheduled job for me using the s_job-manager skill. Confirm the details with me, then create it. Here's what I want:`,
        `- Name: ${n}`,
        `- Type: ${type}`,
        `- Schedule (cron, already in UTC: do not convert it): ${s}`,
        bodyLine,
      ].join('\n'),
    );
    if (landed) onCreated();
  }, [name, schedule, type, prompt, onDispatch, onCreated, t]);

  return (
    <OverlayDrawer widthPx={420} maxWidthPct={75} z={20} testid="jobs-new-form">
      <div className="flex items-center gap-2 px-4 py-3 border-b border-[var(--color-border)] shrink-0">
        <span className="flex-1 text-body font-semibold text-[var(--color-text)]">{t('ui.JobsRunsOverlay.newJob')}</span>
        <button type="button" onClick={onCancel} aria-label={t('common.button.cancel')} data-testid="jobs-new-cancel" className="text-[var(--color-text-muted)] hover:text-[var(--color-text)]">
          <span className="material-symbols-outlined icon-md" aria-hidden>close</span>
        </button>
      </div>
      <div className="flex-1 overflow-y-auto px-4 py-3 flex flex-col gap-3 text-small">
        <div className="text-meta text-[var(--color-text-muted)] leading-relaxed">
          {t('ui.JobsRunsOverlay.formHint')}
        </div>
        <FormField label={t('ui.JobsRunsOverlay.nameLabel')}>
          <input autoFocus value={name} onChange={(e) => setName(e.target.value)} data-testid="jobs-new-name"
            className="w-full px-2 py-1.5 rounded-md bg-[var(--color-bg)] border border-[var(--color-border)] text-[var(--color-text)] focus:border-primary/50 outline-none"
            placeholder={t('ui.JobsRunsOverlay.namePlaceholder')} />
        </FormField>
        <FormField label={t('ui.JobsRunsOverlay.scheduleLabel')}>
          <input value={schedule} onChange={(e) => setSchedule(e.target.value)} data-testid="jobs-new-schedule"
            className="w-full px-2 py-1.5 rounded-md bg-[var(--color-bg)] border border-[var(--color-border)] text-[var(--color-text)] font-mono focus:border-primary/50 outline-none"
            placeholder="0 9 * * 1-5" />
          {schedule.trim() && (
            <div className="text-meta text-[var(--color-text-muted)]" data-testid="jobs-new-when">{willRun(t, schedule)}</div>
          )}
        </FormField>
        <FormField group label={t('common.label.type')}>
          <div className="flex gap-1">
            {CRON_TYPES.map((ct) => (
              <button key={ct} type="button" aria-pressed={type === ct} onClick={() => setType(ct)} data-testid={`jobs-new-type-${ct}`}
                className={`btn-sm btn-secondary transition-colors ${
                  type === ct ? 'border-primary/50 bg-primary/10 text-primary' : 'border-[var(--color-border)] text-[var(--color-text-muted)] hover:bg-[var(--color-hover)]'
                }`}>{typeLabel(t, ct)}</button>
            ))}
          </div>
        </FormField>
        <FormField label={type === 'agent_task' ? t('ui.JobsRunsOverlay.promptLabel') : t('ui.JobsRunsOverlay.commandLabel')}>
          <textarea value={prompt} onChange={(e) => setPrompt(e.target.value)} data-testid="jobs-new-prompt" rows={3}
            className="w-full px-2 py-1.5 rounded-md bg-[var(--color-bg)] border border-[var(--color-border)] text-[var(--color-text)] focus:border-primary/50 outline-none resize-none"
            placeholder={type === 'agent_task' ? t('ui.JobsRunsOverlay.promptPlaceholder') : t('ui.JobsRunsOverlay.commandPlaceholder')} />
        </FormField>
        {err && <div className="text-meta text-[var(--color-status-error)]" data-testid="jobs-new-err">{err}</div>}
      </div>
      <div className="flex items-center gap-2 px-4 py-3 border-t border-[var(--color-border)] shrink-0">
        <button onClick={submit} data-testid="jobs-new-submit"
          className="btn-md btn-soft flex-1 transition-colors">
          {t('ui.JobsRunsOverlay.createInChat')}
        </button>
        <button onClick={onCancel} className="btn-md btn-ghost">{t('common.button.cancel')}</button>
      </div>
    </OverlayDrawer>
  );
}

/** A labelled field; `group` for a set of buttons, which a label cannot name. */
function FormField({ label, group, children }: { label: string; group?: boolean; children: React.ReactNode }) {
  const Tag = group ? 'div' : 'label';
  return (
    <Tag className="flex flex-col gap-1" role={group ? 'group' : undefined} aria-label={group ? label : undefined}>
      <span className="text-meta uppercase tracking-wider text-[var(--color-text-faint)]">{label}</span>
      {children}
    </Tag>
  );
}
