import type React from 'react';
/**
 * JobsPane — the scheduled jobs inside the Bots place, with jobsService mocked:
 *   - one list per owner; a failing job first; the head line counts them;
 *   - a click on a job opens its drawer with the real last output and its recent runs;
 *   - Run now calls jobsService.runJob; create, pause, edit and delete go through chat
 *     (onDispatch): the page never writes yaml;
 *   - schedules read in words, the expression labelled UTC.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { JobsPane, jobHealth } from '../JobsPane';
import { ApiError } from '../../../services/api';
import { jobsService, type JobRosterRow, type JobRunsResult } from '../../../services/jobs';
import { QueryClient as __QC, QueryClientProvider as __QCP } from '@tanstack/react-query';
import { render as __render } from '@testing-library/react';
// The overlay reads its data through TanStack Query (overlayQueries): a fresh client
// per render, so no cache carries over between tests.
const renderQ = (ui: React.ReactElement) =>
  __render(<__QCP client={new __QC({ defaultOptions: { queries: { retry: false } } })}>{ui}</__QCP>);

vi.mock('../../../services/jobs', () => ({
  jobsService: {
    fetchRoster: vi.fn(),
    runJob: vi.fn(),
    fetchJobRuns: vi.fn(),
  },
}));

const fn = (f: unknown) => f as ReturnType<typeof vi.fn>;

function mkRoster(over: Partial<JobRosterRow> = {}): JobRosterRow {
  return {
    id: 'stock-analysis', name: 'Stock Analysis', consecutiveFailures: 0, enabled: true,
    lastRun: '2026-07-31T06:46:00+00:00', lastError: null, schedule: '0 6 * * 1-5',
    lastStatus: 'success', type: 'agent_task', category: 'user', source: 'user', totalRuns: 42,
    ...over,
  };
}

const RUNS: JobRunsResult = {
  jobId: 'stock-analysis', lastOutput: 'FULL STOCK REPORT BODY\nline2',
  lastOutputDate: '2026-07-31',
  recent: [
    { date: '2026-07-31', status: 'success', tokens: 200, duration: 6.0, hasOutput: true },
    { date: '2026-07-30', status: 'failed', tokens: 10, duration: 2.0, hasOutput: false },
  ],
};

describe('JobsPane', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    fn(jobsService.fetchRoster).mockResolvedValue([mkRoster(), mkRoster({ id: 'brain-push', name: 'Brain Push', enabled: false, lastStatus: 'never', source: 'user' })]);
    fn(jobsService.fetchJobRuns).mockResolvedValue(RUNS);
    fn(jobsService.runJob).mockResolvedValue({ status: 'success', summary: 'ran' });
  });

  it('a job that could not sign in is red like a failed one, not green', async () => {
    fn(jobsService.fetchRoster).mockResolvedValue(
      ['success', 'auth_failed', 'failed'].map((s) => mkRoster({ id: s, name: s, lastStatus: s })));
    renderQ(<JobsPane source="user" onDispatch={() => true} close={() => {}} />);
    const dots = await screen.findAllByTestId('job-health-dot');
    expect(dots.map((d) => [d.getAttribute('aria-label'), d.style.background])).toEqual([
      ['sign-in expired', 'var(--color-status-error)'], ['failed', 'var(--color-status-error)'],
      ['worked', 'var(--color-status-success)']]);
  });

  it('a failed roster load is an error with Retry, not "No jobs yet" (OverlayState)', async () => {
    fn(jobsService.fetchRoster).mockReset()
      .mockRejectedValueOnce(new Error('down'))
      .mockResolvedValue([mkRoster()]);
    renderQ(<JobsPane source="user" onDispatch={() => true} close={() => {}} />);
    await screen.findByTestId('jobs-load-error');
    expect(screen.queryByTestId('jobs-empty')).toBeNull();
    fireEvent.click(screen.getByTestId('jobs-load-retry'));
    await waitFor(() => expect(screen.queryByTestId('jobs-load-error')).toBeNull());
    expect(screen.queryByTestId('jobs-empty')).toBeNull();
    expect(fn(jobsService.fetchRoster)).toHaveBeenCalledTimes(2);
  });

  it('lists one owner\'s jobs, the failing ones first, with the counts said once', async () => {
    fn(jobsService.fetchRoster).mockResolvedValue([
      mkRoster({ id: 'ok', name: 'Fine' }),
      mkRoster({ id: 'off', name: 'Off', enabled: false }),
      mkRoster({ id: 'bad', name: 'Broken', consecutiveFailures: 2, lastStatus: 'failed' }),
      mkRoster({ id: 'sys', name: 'Weekly maintenance', source: 'system' }),
    ]);
    const { unmount } = renderQ(<JobsPane source="user" onDispatch={() => true} close={() => {}} />);
    const cards = await screen.findAllByTestId('job-card');
    expect(cards.map((c) => within(c).getByText(/^(Fine|Off|Broken)$/).textContent)).toEqual(['Broken', 'Fine', 'Off']);
    expect(screen.getByTestId('jobs-summary').textContent).toBe('1 healthy · 1 failing · 1 off or not run yet');
    expect(screen.getByTestId('jobs-count-failing').style.color).toBe('var(--color-status-error)');
    unmount();
    renderQ(<JobsPane source="system" onDispatch={() => true} close={() => {}} />);
    expect((await screen.findAllByTestId('job-card')).map((c) => within(c).getByText('Weekly maintenance').textContent)).toHaveLength(1);
    // SwarmAI's own jobs come with the app: none is created here, and nothing failing is not said
    expect(screen.queryByTestId('jobs-new-btn')).toBeNull();
    expect(screen.queryByTestId('jobs-count-failing')).toBeNull();
  });

  it('jobHealth: off or never run is idle; a sign-in failure is failing though not counted', () => {
    expect(jobHealth(mkRoster())).toBe('healthy');
    expect(jobHealth(mkRoster({ lastStatus: 'auth_failed' }))).toBe('failing');
    expect(jobHealth(mkRoster({ consecutiveFailures: 1 }))).toBe('failing');
    expect(jobHealth(mkRoster({ lastStatus: 'never' }))).toBe('idle');
    // switched off: not failing, whatever its last run was
    expect(jobHealth(mkRoster({ enabled: false, lastStatus: 'failed' }))).toBe('idle');
  });

  it('clicking a job card opens the drawer with real last-output + recent runs', async () => {
    renderQ(<JobsPane source="user" onDispatch={() => true} close={() => {}} />);

    fireEvent.click((await screen.findAllByTestId('job-card'))[0]);

    const drawer = await screen.findByTestId('job-detail-drawer');
    // the real last output, not a cut summary
    await waitFor(() => expect(within(drawer).getByText(/FULL STOCK REPORT BODY/)).toBeTruthy());
    // Recent-runs list carries real per-run status/tokens
    expect(within(drawer).getByText('200 tok')).toBeTruthy();
    expect(fn(jobsService.fetchJobRuns)).toHaveBeenCalledWith('stock-analysis');
  });

  it('Run now calls runJob; Edit routes through chat dispatch', async () => {
    const onDispatch = vi.fn(() => true);
    renderQ(<JobsPane source="user" onDispatch={onDispatch} close={() => {}} />);

    fireEvent.click((await screen.findAllByTestId('job-card'))[0]);
    await screen.findByTestId('job-detail-drawer');

    fireEvent.click(screen.getByTestId('job-action-run-now'));
    await waitFor(() => expect(fn(jobsService.runJob)).toHaveBeenCalledWith('stock-analysis'));

    // Edit must NOT write yaml — it hands a prompt to chat (s_job-manager owns it)
    fireEvent.click(screen.getByTestId('job-action-edit'));
    expect(onDispatch).toHaveBeenCalledTimes(1);
    expect(onDispatch.mock.calls[0][0]).toContain('stock-analysis');
  });

  it('New Job form routes creation through chat dispatch (never writes yaml)', async () => {
    const onDispatch = vi.fn(() => true);
    renderQ(<JobsPane source="user" onDispatch={onDispatch} close={() => {}} />);

    fireEvent.click(screen.getByTestId('jobs-new-btn'));
    fireEvent.change(await screen.findByTestId('jobs-new-name'), { target: { value: 'Nightly audit' } });
    fireEvent.change(screen.getByTestId('jobs-new-schedule'), { target: { value: '0 2 * * *' } });
    fireEvent.change(screen.getByTestId('jobs-new-prompt'), { target: { value: 'audit deps' } });
    fireEvent.click(screen.getByTestId('jobs-new-submit'));

    expect(onDispatch).toHaveBeenCalledTimes(1);
    const prompt = onDispatch.mock.calls[0][0];
    // The dispatched prompt must hand inline Swarm the FULL context (all 4 fields)
    // AND explicitly name the create path so the agent creates the job in one step
    // rather than inferring intent (mirror of ToDo dispatch handing full context).
    expect(prompt).toContain('Nightly audit');    // name
    // the form's cron is UTC: said, or the skill would convert it a second time
    expect(prompt).toContain('already in UTC: do not convert it): 0 2 * * *');
    expect(prompt).toMatch(/agent_task/);          // type present
    expect(prompt).toContain('audit deps');        // prompt/command body
    expect(prompt).toMatch(/s_job-manager/);       // names the create skill
    expect(prompt.toLowerCase()).toMatch(/confirm/); // confirm-then-create (HITL)
  });

  it('New Job form: script type surfaces the command as the command body + names the skill', async () => {
    const onDispatch = vi.fn(() => true);
    renderQ(<JobsPane source="user" onDispatch={onDispatch} close={() => {}} />);

    fireEvent.click(screen.getByTestId('jobs-new-btn'));
    fireEvent.change(await screen.findByTestId('jobs-new-name'), { target: { value: 'Disk cleanup' } });
    fireEvent.change(screen.getByTestId('jobs-new-schedule'), { target: { value: '0 3 * * 0' } });
    fireEvent.click(screen.getByTestId('jobs-new-type-script'));
    fireEvent.change(screen.getByTestId('jobs-new-prompt'), { target: { value: 'rm -rf /tmp/cache' } });
    fireEvent.click(screen.getByTestId('jobs-new-submit'));

    const prompt = onDispatch.mock.calls[0][0];
    expect(prompt).toMatch(/script/);
    expect(prompt).toContain('rm -rf /tmp/cache');
    expect(prompt).toMatch(/s_job-manager/);
    // A script job's shell command MUST land in config.command (the field
    // executor._handle_script reads) — a script job built with the command in
    // the prompt field fails run-now with "No command configured" (proven by E2E).
    // The dispatched prompt must tell inline Swarm exactly where the command goes.
    expect(prompt).toMatch(/config\.command/);
  });

  it('New Job form: agent_task type does NOT mention config.command (only script needs it)', async () => {
    const onDispatch = vi.fn(() => true);
    renderQ(<JobsPane source="user" onDispatch={onDispatch} close={() => {}} />);

    fireEvent.click(screen.getByTestId('jobs-new-btn'));
    fireEvent.change(await screen.findByTestId('jobs-new-name'), { target: { value: 'Daily digest' } });
    fireEvent.change(screen.getByTestId('jobs-new-schedule'), { target: { value: '0 9 * * *' } });
    fireEvent.change(screen.getByTestId('jobs-new-prompt'), { target: { value: 'summarize my inbox' } });
    fireEvent.click(screen.getByTestId('jobs-new-submit'));

    const prompt = onDispatch.mock.calls[0][0];
    // agent_task reads the prompt field directly — no config.command note (avoids
    // steering the agent to the wrong field for an agent_task job).
    expect(prompt).not.toMatch(/config\.command/);
    expect(prompt).toContain('summarize my inbox');
  });

  it('system jobs hide pause/edit/delete (yaml-read-only)', async () => {
    fn(jobsService.fetchRoster).mockResolvedValue([mkRoster({ id: 'weekly-maintenance', name: 'Weekly Maintenance', source: 'system', category: 'system' })]);
    renderQ(<JobsPane source="system" onDispatch={() => true} close={() => {}} />);

    fireEvent.click((await screen.findAllByTestId('job-card'))[0]);
    await screen.findByTestId('job-detail-drawer');
    // Run-now always available; edit/delete absent for a system job
    expect(screen.getByTestId('job-action-run-now')).toBeTruthy();
    expect(screen.queryByTestId('job-action-edit')).toBeNull();
    expect(screen.queryByTestId('job-action-delete')).toBeNull();
  });

  it('pause/resume label reflects enabled state; run-now disabled for a paused job', async () => {
    fn(jobsService.fetchRoster).mockResolvedValue([mkRoster({ id: 'brain-push', name: 'Brain Push', enabled: false, lastStatus: 'never', source: 'user' })]);
    renderQ(<JobsPane source="user" onDispatch={() => true} close={() => {}} />);
    fireEvent.click((await screen.findAllByTestId('job-card'))[0]);
    await screen.findByTestId('job-detail-drawer');

    // Disabled job → the toggle reads "Resume" (not "Pause"); run-now disabled.
    expect(screen.getByTestId('job-action-resume')).toBeTruthy();
    expect(screen.queryByTestId('job-action-pause')).toBeNull();
    expect((screen.getByTestId('job-action-run-now') as HTMLButtonElement).disabled).toBe(true);
  });

  it('empty roster says how to get one, not a blank column', async () => {
    fn(jobsService.fetchRoster).mockResolvedValue([]);
    renderQ(<JobsPane source="user" onDispatch={() => true} close={() => {}} />);
    expect(await screen.findByTestId('jobs-empty')).toBeTruthy();
    expect(screen.queryByTestId('job-card')).toBeNull();
  });

  it('never-run drawer shows "No output captured", never crashes on empty runs', async () => {
    fn(jobsService.fetchJobRuns).mockResolvedValue({ jobId: 'stock-analysis', lastOutput: null, lastOutputDate: null, recent: [] });
    renderQ(<JobsPane source="user" onDispatch={() => true} close={() => {}} />);
    fireEvent.click((await screen.findAllByTestId('job-card'))[0]);
    const drawer = await screen.findByTestId('job-detail-drawer');
    await waitFor(() => expect(within(drawer).getByText(/No output captured/)).toBeTruthy());
    expect(within(drawer).getByText(/No run history/)).toBeTruthy();
  });

  it('drawer reflects fresh data after Run now (re-derived by id, not a stale snapshot)', async () => {
    // First roster: lastStatus success. After run-now, refreshJobs returns an
    // updated row (lastStatus running) — the open drawer must show the NEW status.
    const before = mkRoster({ id: 'stock-analysis', name: 'Stock Analysis', lastStatus: 'success', totalRuns: 42 });
    const after = mkRoster({ id: 'stock-analysis', name: 'Stock Analysis', lastStatus: 'running', totalRuns: 43 });
    fn(jobsService.fetchRoster).mockResolvedValueOnce([before]).mockResolvedValue([after]);
    renderQ(<JobsPane source="user" onDispatch={() => true} close={() => {}} />);
    fireEvent.click((await screen.findAllByTestId('job-card'))[0]);
    const drawer = await screen.findByTestId('job-detail-drawer');
    expect(within(drawer).getByText('42')).toBeTruthy();  // totalRuns before

    fireEvent.click(screen.getByTestId('job-action-run-now'));
    // After run-now → refreshJobs → roster replaced → drawer re-derives to the new row.
    await waitFor(() => expect(within(screen.getByTestId('job-detail-drawer')).getByText('43')).toBeTruthy());
  });

  it('run-now failure surfaces an error line (not silent)', async () => {
    fn(jobsService.runJob).mockRejectedValue(new Error('boom'));
    renderQ(<JobsPane source="user" onDispatch={() => true} close={() => {}} />);
    fireEvent.click((await screen.findAllByTestId('job-card'))[0]);
    await screen.findByTestId('job-detail-drawer');
    fireEvent.click(screen.getByTestId('job-action-run-now'));
    expect(await screen.findByTestId('job-run-error')).toBeTruthy();
  });

  it('run-now of a job that is already running (409) says so, not that it failed', async () => {
    fn(jobsService.runJob).mockRejectedValue(new ApiError(
      { code: 'CONFLICT', message: "Job 'x' is already running" }, 409));
    renderQ(<JobsPane source="user" onDispatch={() => true} close={() => {}} />);
    fireEvent.click((await screen.findAllByTestId('job-card'))[0]);
    await screen.findByTestId('job-detail-drawer');
    fireEvent.click(screen.getByTestId('job-action-run-now'));
    expect(await screen.findByTestId('job-run-already-running')).toBeTruthy();
    expect(screen.queryByTestId('job-run-error')).toBeNull();
  });

  describe('schedules in words', () => {
    // the words themselves, in four timezones: utils/__tests__/cronWords.test.ts
    const cron = '*/30 * * * *';
    beforeEach(() => {
      fn(jobsService.fetchRoster).mockResolvedValue([
        mkRoster({ id: 'a', name: 'Sweep', schedule: cron, lastRun: '2026-07-31T06:00:00Z', source: 'system', type: 'log_patrol' }),
        mkRoster({ id: 'b', name: 'Follow up', schedule: 'after:a', lastRun: null, lastStatus: 'never' }),
      ]);
    });

    it('the list says when in words; the expression is the tooltip, labelled UTC', async () => {
      const { unmount } = renderQ(<JobsPane source="system" onDispatch={() => true} close={() => {}} />);
      let when = await screen.findByTestId('job-when');
      expect([when.textContent, when.getAttribute('title')]).toEqual(['Every 30 minutes', `${cron} (UTC)`]);
      unmount();
      // the job it waits for is named though it is SwarmAI's own, in the other list
      renderQ(<JobsPane source="user" onDispatch={() => true} close={() => {}} />);
      when = await screen.findByTestId('job-when');
      expect([when.textContent, when.getAttribute('title')]).toEqual(['After Sweep', 'after:a']);
    });

    it('the drawer shows the words and the expression labelled UTC, and no backend type name', async () => {
      renderQ(<JobsPane source="system" onDispatch={() => true} close={() => {}} />);
      fireEvent.click((await screen.findAllByTestId('job-card'))[0]);
      const drawer = await screen.findByTestId('job-detail-drawer');
      expect(within(drawer).getByTestId('job-detail-when').textContent).toBe('Every 30 minutes');
      expect(within(drawer).getByTestId('job-detail-cron').textContent).toBe(cron);
      expect(within(drawer).getByText('Cron (UTC)')).toBeTruthy();
      expect(drawer.textContent).not.toContain('log_patrol');
    });

    it('the New Job form says live when it will run', async () => {
      renderQ(<JobsPane source="user" onDispatch={() => true} close={() => {}} />);
      fireEvent.click(screen.getByTestId('jobs-new-btn'));
      expect(screen.queryByTestId('jobs-new-when')).toBeNull();
      const type = (value: string) => fireEvent.change(screen.getByTestId('jobs-new-schedule'), { target: { value } });
      const line = () => screen.getByTestId('jobs-new-when').textContent;
      type('*/30 *');
      expect(line()).toMatch(/^Five parts/);
      type(cron);
      expect(line()).toBe("Runs, in this computer's time: Every 30 minutes");
      type('*/7 * * * *');
      expect(line()).toBe('Runs as written: */7 * * * * (UTC)');
      type('0 9 * * 7');
      expect(line()).toBe('No date or time matches it');
    });
  });
});
