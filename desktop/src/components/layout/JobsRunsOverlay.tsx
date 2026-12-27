/**
 * JobsRunsOverlay — the left-nav "Jobs & Runs" workbench. A structural mirror of
 * ToDoOverlay (fullscreen Modal + view toggle + guide banner + absolute detail
 * drawer + inline create form), for the Swarm Job System instead of ToDos.
 *
 * Opens on `swarm:show-jobs` (via useExclusiveOverlay → single-overlay mux +
 * back-to-chat). Two views inside the fullscreen Modal (Jobs | Runs):
 *   • JOBS — overview stats strip + a roster of scheduled jobs (health dot,
 *            schedule, last-run, category). Click a card → detail drawer.
 *   • RUNS — a reverse-chron timeline of scheduled-job runs ONLY (each job's
 *            latest run). Pure jobs — no pipeline runs (XG: pipeline 别揉进来).
 *            Absolute YYYY-MM-DD HH:MM stamps.
 *
 * DETAIL DRAWER: absolute right-side overlay (z-10, NOT a flex sibling, so the
 * roster never compresses). Fetches GET /api/jobs/{id}/runs → shows schedule/type/
 * total-runs + the job's REAL last-run output body + a recent-runs list with real
 * per-run status/tokens/duration. Action row: Run now (POST /api/jobs/run direct),
 * Pause/Resume/Edit/Delete → routed to chat via `onDispatch` (s_job-manager owns
 * user-jobs.yaml integrity — the overlay never writes yaml directly).
 *
 * WRITES GO THROUGH CHAT (Gate-1 #7): a bare window `swarm:inject-chat-input` from
 * this layout-level overlay would silently no-op if no chat tab is active (the
 * ChatInput listener only sets the ACTIVE tab's input; it doesn't create/switch
 * tabs). So create/pause/edit/delete call `onDispatch(prompt)` — ChatPage lands +
 * activates a chat tab FIRST (mirror of handleDispatchTodo), THEN injects.
 *
 * SCHEDULES are shown in words in this computer's own time (utils/cronWords: the backend
 * evaluates cron in UTC); the expression itself, labelled UTC, is in the tooltip and the
 * drawer, and the New Job form says the words live under its cron field.
 *
 * GUIDE BANNER: persistent (both views), AI-native first — "ask Swarm in chat to
 * schedule a job" (chat sets cron/prompt/tools via s_job-manager), with the
 * minimal 4-field manual form as the explicit fallback.
 *
 * Local state ONLY — never MessageStore / active-tab mutation (OT01 safety).
 *
 * @exports JobsRunsOverlay
 */
import { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { overlayQuery, invalidateOverlay } from './overlayQueries';
import { OverlayError } from './OverlayState';
import { classifyLoadError, isApiError } from '../../services/api';
import { jobsService, type JobRosterRow, type JobsOverview, type JobRunsResult } from '../../services/jobs';
import { parseSchedule, rawSchedule, scheduleText } from '../../utils/cronWords';
import { fmtTs, WorkbenchToolbar, OverlayDrawer } from './overlayShell';

export interface JobsRunsContentProps {
  /** Hand a prompt to a chat tab (land+activate a tab, THEN inject). Returns true
   *  if it landed (→ host closes the overlay) or false on needs-close (stays open).
   *  MUST mirror ChatPage.handleDispatchTodo's tab-landing — a bare inject no-ops
   *  with no active chat tab (Gate-1 #7). */
  onDispatch: (prompt: string) => boolean;
  /** Host-owned close (called after a successful dispatch). */
  close: () => void;
}

type ViewMode = 'jobs' | 'runs';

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
const sourceLabel = (t: T, source: string) => t(source === 'system' ? 'ui.JobsRunsOverlay.source_system' : 'ui.JobsRunsOverlay.source_user');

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

/** Health dot color from a roster row: red = failing (its last run failed or could not
 *  sign in, which is not counted in consecutiveFailures), grey = disabled or never run,
 *  green = ok. The same rule as the Failing count (backend routers/jobs status). */
function healthColor(j: JobRosterRow): string {
  if (!j.enabled) return 'var(--color-text-faint)';
  if (j.consecutiveFailures > 0 || j.lastStatus === 'failed' || j.lastStatus === 'auth_failed') return 'var(--color-status-error)';
  if (j.lastStatus === 'never') return 'var(--color-text-faint)';
  return 'var(--color-status-success)';
}

export function JobsRunsContent({ onDispatch, close }: JobsRunsContentProps) {
  const { t } = useTranslation();
  const [view, setView] = useState<ViewMode>('jobs');
  // Roster + overview through the shared overlay queries (overlayQueries): a reopen
  // inside the freshness window or after a nav hover shows the cached roster at once.
  // They settle INDEPENDENTLY (F1): an overview (/jobs/status) failure leaves the
  // roster on screen. The Runs view needs only the roster (XG: pipeline 别揉进来).
  const qc = useQueryClient();
  const rosterQ = useQuery(overlayQuery.jobsRoster());
  const overviewQ = useQuery({ ...overlayQuery.jobsOverview(), enabled: view === 'jobs' });
  const roster: JobRosterRow[] = rosterQ.data ?? [];
  const overview: JobsOverview | null = overviewQ.isError ? null : overviewQ.data ?? null;
  const loading = rosterQ.isFetching || (view === 'jobs' && overviewQ.isFetching);
  // Track the selected job by ID (not a snapshot) so the drawer re-derives fresh
  // data after a refresh (F2: a captured row went stale after Run-now).
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  const selected = selectedId ? roster.find((j) => j.id === selectedId) ?? null : null;

  const refreshJobs = useCallback(() => invalidateOverlay(qc, 'jobs'), [qc]);

  // Route a chat prompt through the tab-landing dispatcher, then close on success.
  const dispatchToChat = useCallback((prompt: string) => {
    const landed = onDispatch(prompt);
    if (landed) requestAnimationFrame(() => requestAnimationFrame(() => close()));
  }, [onDispatch, close]);

  // How the run went — the drawer says so when it did not work (F3: a silent catch left
  // the user with no feedback on a failed run-now). A 409 is no failure: the job runs
  // already, and the backend started no second run.
  const handleRunNow = useCallback(async (job: JobRosterRow): Promise<RunNowOutcome> => {
    try {
      await jobsService.runJob(job.id);
      void refreshJobs();  // reflect the new last-run/status
      return 'ok';
    } catch (e) {
      return isApiError(e) && e.statusCode === 409 ? 'alreadyRunning' : 'error';
    }
  }, [refreshJobs]);

  const handleCreated = useCallback(() => { setCreating(false); }, []);

  return (
    <div className="flex-1 min-h-0 flex flex-col relative" data-testid="jobs-overlay">
        {/* Sub-header: Jobs | Runs toggle + New Job (shared WorkbenchToolbar). */}
        <WorkbenchToolbar
          gap={1}
          loading={loading}
          left={(['jobs', 'runs'] as ViewMode[]).map((v) => (
            <button
              key={v}
              role="radio"
              aria-checked={view === v}
              onClick={() => setView(v)}
              data-testid={`jobs-view-${v}`}
              className={`px-3 py-1 text-small rounded-md transition-colors ${
                view === v ? 'bg-primary/15 text-primary' : 'text-[var(--color-text-muted)] hover:bg-[var(--color-hover)]'
              }`}
            >
              {v === 'jobs' ? t('ui.JobsRunsOverlay.viewJobs') : t('ui.JobsRunsOverlay.viewRuns')}
            </button>
          ))}
          right={(
            <button
              onClick={() => { setSelectedId(null); setCreating(true); }}
              data-testid="jobs-new-btn"
              className="btn-sm btn-soft transition-colors"
            >
              <span className="material-symbols-outlined icon-xs">add</span>{t('ui.JobsRunsOverlay.newJob')}
            </button>
          )}
        />

        <GuideBanner />

        {/* A failed first roster load is an error, never "No jobs yet" (OverlayState). */}
        {rosterQ.isError && !rosterQ.data ? (
          <OverlayError
            testid="jobs-load-error"
            retryTestid="jobs-load-retry"
            message={classifyLoadError(rosterQ.error, 'jobs')}
            onRetry={() => { void rosterQ.refetch(); }}
          />
        ) : view === 'jobs' ? (
          <JobsView roster={roster} overview={overview} onSelect={(j) => { setCreating(false); setSelectedId(j.id); }} />
        ) : (
          <RunsView roster={roster} />
        )}

        {/* Detail drawer — absolute overlay, never a flex sibling. Mutually
            exclusive with the New Job form (F2): never stack z-10 under z-20. */}
        {selected && !creating && (
          <JobDetailDrawer
            job={selected}
            when={jobSchedule(t, selected, roster)}
            onClose={() => setSelectedId(null)}
            onRunNow={handleRunNow}
            onDispatch={dispatchToChat}
          />
        )}

        {/* New Job inline form — absolute overlay */}
        {creating && <NewJobForm onDispatch={dispatchToChat} onCreated={handleCreated} onCancel={() => setCreating(false)} />}
    </div>
  );
}

// ── Guide banner ────────────────────────────────────────────────────

function GuideBanner() {
  const { t } = useTranslation();
  return (
    <div
      className="shrink-0 mx-4 mt-3 rounded-lg border border-primary/25 bg-primary/[0.06] px-3.5 py-2.5 flex items-start gap-2.5"
      data-testid="jobs-guide-banner"
    >
      <span className="material-symbols-outlined icon-sm text-primary mt-0.5 shrink-0">auto_awesome</span>
      <div className="flex-1 min-w-0 text-meta leading-relaxed text-[var(--color-text-muted)]">
        <span className="text-[var(--color-text)] ">{t('ui.JobsRunsOverlay.bannerAsk')}</span>{' '}{t('ui.JobsRunsOverlay.bannerAiNative')}{' '}
        <span className="tabular-nums text-[var(--color-text)]">{t('ui.JobsRunsOverlay.bannerExample')}</span>{' '}{t('ui.JobsRunsOverlay.bannerSetsUp')}{' '}
        <span className="text-[var(--color-text)]">{t('ui.JobsRunsOverlay.bannerEdits')}</span>{' '}{t('ui.JobsRunsOverlay.bannerEditsExample')}{' '}
        <span className="text-[var(--color-text)]">{t('ui.JobsRunsOverlay.bannerDeletes')}</span>{t('ui.JobsRunsOverlay.sentenceEnd')}
        <span className="text-[var(--color-text-faint)]">{' '}{t('ui.JobsRunsOverlay.bannerManual')}{' '}<span className="text-primary ">{t('ui.JobsRunsOverlay.newJobPlus')}</span>{t('ui.JobsRunsOverlay.sentenceEnd')}</span>
      </div>
    </div>
  );
}

// ── Jobs view: stats strip + roster ─────────────────────────────────

function JobsView({ roster, overview, onSelect }: {
  roster: JobRosterRow[]; overview: JobsOverview | null; onSelect: (j: JobRosterRow) => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="flex-1 min-h-0 flex flex-col overflow-hidden" data-testid="jobs-jobs-view">
      {overview && <OverviewStrip o={overview} />}
      <div className="flex-1 overflow-y-auto px-4 py-3 flex flex-col gap-1.5" data-testid="jobs-roster">
        {roster.length === 0 ? (
          <div className="text-meta text-[var(--color-text-faint)] text-center py-8" data-testid="jobs-empty">
            {t('ui.JobsRunsOverlay.emptyJobs')}{' '}<span className="text-primary ">{t('ui.JobsRunsOverlay.newJobPlus')}</span>{t('ui.JobsRunsOverlay.sentenceEnd')}
          </div>
        ) : (
          roster.map((j) => <JobCard key={j.id} job={j} when={jobSchedule(t, j, roster)} onSelect={onSelect} />)
        )}
      </div>
    </div>
  );
}

function OverviewStrip({ o }: { o: JobsOverview }) {
  const { t } = useTranslation();
  const cells: { label: string; value: string; danger?: boolean }[] = [
    { label: t('ui.JobsRunsOverlay.statTotal'), value: String(o.total) },
    { label: t('ui.JobsRunsOverlay.statHealthy'), value: String(o.healthy) },
    { label: t('ui.JobsRunsOverlay.statFailing'), value: String(o.failing), danger: o.failing > 0 },
    { label: t('ui.JobsRunsOverlay.statNeverRun'), value: String(o.neverRun) },
    { label: t('ui.JobsRunsOverlay.statMonthlySpend'), value: o.monthlySpendUsd == null ? '—' : `${o.monthlySpendPartial ? '≥ ' : ''}$${o.monthlySpendUsd.toFixed(2)}` },
  ];
  return (
    <div className="shrink-0 mx-4 mt-3 grid grid-cols-3 sm:grid-cols-5 gap-2" data-testid="jobs-overview">
      {cells.map((c) => (
        <div key={c.label} className="rounded-md border border-[var(--color-border)] bg-[var(--color-card)] px-2.5 py-1.5 flex flex-col">
          <span className={`text-heading font-semibold ${c.danger ? 'text-[var(--color-status-error)]' : 'text-[var(--color-text)]'}`}>{c.value}</span>
          <span className="text-meta uppercase tracking-wider text-[var(--color-text-faint)]">{c.label}</span>
        </div>
      ))}
    </div>
  );
}

function JobCard({ job, when, onSelect }: { job: JobRosterRow; when: string; onSelect: (j: JobRosterRow) => void }) {
  const { t } = useTranslation();
  return (
    <div
      className="rounded-md border border-[var(--color-border)] bg-[var(--color-bg)] px-3 py-2 flex items-center gap-2.5 cursor-pointer hover:border-primary/40 transition-colors"
      data-testid="job-card"
      onClick={() => onSelect(job)}
    >
      <span className="w-2 h-2 rounded-full shrink-0" style={{ background: healthColor(job) }} data-testid="job-health-dot" />
      <span className="flex-1 min-w-0 text-small text-[var(--color-text)] truncate">{job.name}</span>
      <span className="text-meta tabular-nums text-[var(--color-text-faint)] shrink-0" title={rawSchedule(t, job.schedule)} data-testid="job-when">{when}</span>
      <span className="text-meta tabular-nums text-[var(--color-text-muted)] shrink-0 w-[110px] text-right">{fmtTs(job.lastRun)}</span>
      <span className={`text-meta uppercase px-1.5 py-0.5 rounded shrink-0 ${
        job.source === 'system' ? 'text-[var(--color-text-faint)] bg-[var(--color-hover)]' : 'text-primary bg-primary/10'
      }`}>{sourceLabel(t, job.source)}</span>
    </div>
  );
}

// ── Runs view: PURE job-run timeline (no pipeline — XG: pipeline 别揉进来) ──

function RunsView({ roster }: { roster: JobRosterRow[] }) {
  const { t } = useTranslation();
  // Each scheduled job's latest run (from roster lastRun), newest-first. Jobs only.
  type Row = { key: string; name: string; status: string; when: string; raw: string; ts: string };
  const rows: Row[] = roster
    .filter((j) => j.lastRun)
    .map((j): Row => ({
      key: `j-${j.id}`, name: j.name, status: j.lastStatus, when: jobSchedule(t, j, roster), raw: rawSchedule(t, j.schedule), ts: j.lastRun ?? '',
    }))
    // Sort on the parsed INSTANT, not the raw ISO string (job lastRun is UTC/Z;
    // Date.parse normalizes; invalid/empty stamps → NaN → 0 sort last).
    .sort((a, b) => (Date.parse(b.ts) || 0) - (Date.parse(a.ts) || 0));

  return (
    <div className="flex-1 min-h-0 overflow-y-auto px-4 py-3" data-testid="jobs-runs-view">
      {rows.length === 0 ? (
        <div className="text-meta text-[var(--color-text-faint)] text-center py-8">{t('ui.JobsRunsOverlay.noRuns')}</div>
      ) : (
        <div className="flex flex-col gap-1">
          {rows.map((r) => (
            <div key={r.key} className="flex items-center gap-2.5 rounded-md border border-[var(--color-border)] bg-[var(--color-bg)] px-3 py-1.5" data-testid="run-row">
              <span className="flex-1 min-w-0 text-small text-[var(--color-text)] truncate">{r.name}</span>
              <span className="text-meta tabular-nums text-[var(--color-text-muted)] shrink-0" title={r.raw} data-testid="run-when">{r.when}</span>
              <StatusBadge status={r.status} />
              <span className="text-meta tabular-nums text-[var(--color-text-faint)] shrink-0 w-[110px] text-right">{fmtTs(r.ts)}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function StatusBadge({ status }: { status: string }) {
  const { t } = useTranslation();
  const ok = status === 'success' || status === 'completed';
  const bad = status === 'failed' || status === 'cancelled' || status === 'abandoned';
  const cls = ok ? 'text-[var(--color-status-success)] bg-[color-mix(in_srgb,var(--color-status-success)_10%,transparent)]' : bad ? 'text-[var(--color-status-error)] bg-[color-mix(in_srgb,var(--color-status-error)_10%,transparent)]' : 'text-[var(--color-text-muted)] bg-[var(--color-hover)]';
  return <span className={`text-meta tabular-nums px-1.5 py-0.5 rounded shrink-0 ${cls}`}>{statusLabel(t, status)}</span>;
}

// ── Detail drawer ───────────────────────────────────────────────────

type RunNowOutcome = 'ok' | 'alreadyRunning' | 'error';

function JobDetailDrawer({ job, when, onClose, onRunNow, onDispatch }: {
  job: JobRosterRow;
  /** Its schedule in words. */
  when: string;
  onClose: () => void;
  onRunNow: (j: JobRosterRow) => Promise<RunNowOutcome>;
  onDispatch: (prompt: string) => void;
}) {
  const { t } = useTranslation();
  const [runs, setRuns] = useState<JobRunsResult | null>(null);
  const [loadingRuns, setLoadingRuns] = useState(true);
  const [runState, setRunState] = useState<'idle' | 'running' | 'alreadyRunning' | 'error'>('idle');

  useEffect(() => {
    let alive = true;
    setLoadingRuns(true);
    jobsService.fetchJobRuns(job.id)
      .then((r) => { if (alive) setRuns(r); })
      .catch(() => { if (alive) setRuns(null); })
      .finally(() => { if (alive) setLoadingRuns(false); });
    return () => { alive = false; };
  }, [job.id]);

  const pauseVerb = job.enabled ? 'pause' : 'resume';
  const isSystem = job.source === 'system';

  return (
    <OverlayDrawer widthPx={420} maxWidthPct={75} z={10} testid="job-detail-drawer">
      <div className="flex items-start gap-2 px-4 py-3 border-b border-[var(--color-border)] shrink-0">
        <span className="mt-1 w-2 h-2 rounded-full shrink-0" style={{ background: healthColor(job) }} />
        <div className="flex-1 min-w-0">
          <div className="text-body font-semibold text-[var(--color-text)] leading-snug break-words">{job.name}</div>
          <div className="mt-0.5 flex items-center gap-2 text-meta tabular-nums text-[var(--color-text-faint)]">
            <span>{job.type ? typeLabel(t, job.type) : '—'}</span><span>·</span><span>{sourceLabel(t, job.source)}</span><span>·</span><span>{statusLabel(t, job.lastStatus)}</span>
          </div>
        </div>
        <button onClick={onClose} data-testid="job-drawer-close" className="text-[var(--color-text-muted)] hover:text-[var(--color-text)]">
          <span className="material-symbols-outlined icon-md">close</span>
        </button>
      </div>

      <div className="flex-1 overflow-y-auto px-4 py-3 flex flex-col gap-4 text-small">
        <Section label={t('ui.JobsRunsOverlay.schedule')}>
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 tabular-nums text-meta">
            <dt className="text-[var(--color-text-faint)]">{t('ui.JobsRunsOverlay.when')}</dt><dd className="text-[var(--color-text)]" data-testid="job-detail-when">{when}</dd>
            {/* an after: / on: schedule is no cron: its words above are all there is to say */}
            {job.schedule && !/^(after|on):/.test(job.schedule) && (
              <><dt className="text-[var(--color-text-faint)]">{t('ui.JobsRunsOverlay.cron')}</dt><dd className="font-mono text-[var(--color-text)] break-all" data-testid="job-detail-cron">{job.schedule}</dd></>
            )}
            <dt className="text-[var(--color-text-faint)]">{t('ui.JobsRunsOverlay.totalRuns')}</dt><dd className="text-[var(--color-text)]">{job.totalRuns}</dd>
            <dt className="text-[var(--color-text-faint)]">{t('ui.JobsRunsOverlay.lastRun')}</dt><dd className="text-[var(--color-text)]">{fmtTs(job.lastRun)}</dd>
          </dl>
          {job.lastError && <div className="mt-1 text-meta text-[var(--color-status-error)] break-words">{job.lastError}</div>}
        </Section>

        <Section label={t('ui.JobsRunsOverlay.lastOutput')}>
          {loadingRuns ? (
            <div className="text-meta text-[var(--color-text-faint)]">{t('ui.JobsRunsOverlay.loading')}</div>
          ) : runs?.lastOutput ? (
            <pre className="text-meta text-[var(--color-text)] whitespace-pre-wrap break-words max-h-64 overflow-y-auto bg-[var(--color-bg)] rounded p-2 border border-[var(--color-border)]">{runs.lastOutput}</pre>
          ) : (
            <div className="text-meta text-[var(--color-text-faint)] italic">{t('ui.JobsRunsOverlay.noOutput')}</div>
          )}
        </Section>

        <Section label={t('ui.JobsRunsOverlay.recentRuns')}>
          {runs && runs.recent.length > 0 ? (
            <ul className="flex flex-col gap-0.5">
              {runs.recent.map((r, i) => (
                <li key={i} className="flex items-center gap-2 text-meta tabular-nums">
                  <span className="text-[var(--color-text-faint)] w-[80px]">{r.date}</span>
                  <StatusBadge status={r.status} />
                  <span className="text-[var(--color-text-muted)]">{t('ui.JobsRunsOverlay.tokens', { n: r.tokens ?? 0 })}</span>
                  <span className="text-[var(--color-text-faint)]">{(r.duration ?? 0).toFixed(1)}s</span>
                </li>
              ))}
            </ul>
          ) : (
            <div className="text-meta text-[var(--color-text-faint)] italic">{t('ui.JobsRunsOverlay.noRunHistory')}</div>
          )}
        </Section>
      </div>

      {/* Action row */}
      {runState === 'alreadyRunning' && (
        <div className="px-4 pt-2 text-meta text-[var(--color-text-muted)] shrink-0" data-testid="job-run-already-running">
          {t('ui.JobsRunsOverlay.runNowAlreadyRunning')}
        </div>
      )}
      {runState === 'error' && (
        <div className="px-4 pt-2 text-meta text-[var(--color-status-error)] shrink-0" data-testid="job-run-error">
          {t('ui.JobsRunsOverlay.runNowFailed')}
        </div>
      )}
      <div className="flex items-center gap-1.5 px-4 py-3 border-t border-[var(--color-border)] shrink-0 flex-wrap">
        <DrawerBtn icon="play_arrow" action="run-now" label={t('ui.JobsRunsOverlay.runNow')} primary disabled={!job.enabled || runState === 'running'}
          onClick={async () => {
            setRunState('running');
            const outcome = await onRunNow(job);
            setRunState(outcome === 'ok' ? 'idle' : outcome);
          }} />
        {!isSystem && (
          <>
            <DrawerBtn icon={job.enabled ? 'pause' : 'play_circle'} action={job.enabled ? 'pause' : 'resume'}
              label={job.enabled ? t('ui.JobsRunsOverlay.pause') : t('ui.JobsRunsOverlay.resume')}
              onClick={() => onDispatch(`${pauseVerb} the "${job.name}" job (id: ${job.id})`)} />
            <DrawerBtn icon="edit" action="edit" label={t('common.button.edit')}
              onClick={() => onDispatch(`edit the "${job.name}" job (id: ${job.id}) — `)} />
            <DrawerBtn icon="delete" action="delete" label={t('common.button.delete')}
              onClick={() => onDispatch(`delete the "${job.name}" job (id: ${job.id}) — confirm first`)} />
          </>
        )}
      </div>
    </OverlayDrawer>
  );
}

function DrawerBtn({ icon, action, label, primary, disabled, onClick }: {
  /** Stable, language-independent id for the test hook (the label is translated). */
  icon: string; action: string; label: string; primary?: boolean; disabled?: boolean; onClick: () => void;
}) {
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      data-testid={`job-action-${action}`}
      className={`btn-sm disabled:opacity-40 ${primary ? 'btn-soft' : 'btn-ghost'}`}
    >
      <span className="material-symbols-outlined icon-xs">{icon}</span>{label}
    </button>
  );
}

function Section({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <div className="text-meta uppercase tracking-wider text-[var(--color-text-faint)]">{label}</div>
      {children}
    </div>
  );
}

// ── New Job form (minimal 4 fields → chat inject) ───────────────────

const CRON_TYPES = ['agent_task', 'script'] as const;
type JobType = (typeof CRON_TYPES)[number];

function NewJobForm({ onDispatch, onCreated, onCancel }: {
  onDispatch: (prompt: string) => void; onCreated: () => void; onCancel: () => void;
}) {
  const { t } = useTranslation();
  const [name, setName] = useState('');
  const [schedule, setSchedule] = useState('');
  const [type, setType] = useState<JobType>('agent_task');
  const [prompt, setPrompt] = useState('');
  const [err, setErr] = useState<string | null>(null);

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
    onDispatch(
      [
        `Create a new scheduled job for me using the s_job-manager skill. Confirm the details with me, then create it. Here's what I want:`,
        `- Name: ${n}`,
        `- Type: ${type}`,
        `- Schedule (cron, already in UTC: do not convert it): ${s}`,
        bodyLine,
      ].join('\n'),
    );
    onCreated();
  }, [name, schedule, type, prompt, onDispatch, onCreated, t]);

  return (
    <OverlayDrawer widthPx={420} maxWidthPct={75} z={20} testid="jobs-new-form">
      <div className="flex items-center gap-2 px-4 py-3 border-b border-[var(--color-border)] shrink-0">
        <span className="flex-1 text-body font-semibold text-[var(--color-text)]">{t('ui.JobsRunsOverlay.newJob')}</span>
        <button onClick={onCancel} data-testid="jobs-new-cancel" className="text-[var(--color-text-muted)] hover:text-[var(--color-text)]">
          <span className="material-symbols-outlined icon-md">close</span>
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
        <FormField label={t('common.label.type')}>
          <div className="flex gap-1">
            {CRON_TYPES.map((ct) => (
              <button key={ct} onClick={() => setType(ct)} data-testid={`jobs-new-type-${ct}`}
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

function FormField({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <label className="text-meta uppercase tracking-wider text-[var(--color-text-faint)]">{label}</label>
      {children}
    </div>
  );
}
