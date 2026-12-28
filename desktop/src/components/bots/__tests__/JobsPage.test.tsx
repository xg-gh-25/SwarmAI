/**
 * The scheduled jobs in the Bots page, with the jobs service answered in memory:
 *   - every job in one list, the person's and SwarmAI's own, what fails first with its reason;
 *     filters and a search; schedules in words, the expression in the tooltip labelled UTC;
 *   - a row opens in place with its last output and runs; Run now is the one direct call, and
 *     a run already going is said to be, not to have failed;
 *   - create, pause, edit, delete and "let Swarm fix it" go through chat: the page never writes
 *     yaml, and only the fix is sent at once; SwarmAI's own jobs offer no edit.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { ApiError } from '../../../services/api';
import { jobHealth } from '../jobHealth';
import { job, openBots, serve } from './harness';

let s: ReturnType<typeof serve>;
beforeEach(() => {
  s = serve({ jobs: [job('a'), job('off', { enabled: false, lastStatus: 'never', lastRun: null }), job('sys', { source: 'system', type: 'log_patrol', schedule: '*/30 * * * *', name: 'Sweep' }),
    job('b', { lastStatus: 'failed', lastError: 'the login expired', name: 'Nightly (a long explanation)' }), job('c', { schedule: 'after:sys' })] });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const cards = async () => (await screen.findAllByTestId('job-card')).map((x) => x.getAttribute('data-job-id'));
const openJob = async (id: string) => {
  await screen.findAllByTestId('job-card');
  const card = screen.getAllByTestId('job-card').find((x) => x.getAttribute('data-job-id') === id)!;
  fireEvent.click(within(card).queryByTestId('job-more') ?? within(card).getAllByRole('button')[0]);
  return within(card);
};

describe('the list', () => {
  it('holds every job, what fails first with its reason, then the person\'s, then SwarmAI\'s own', async () => {
    openBots({ startOn: 'jobs' });
    expect(await cards()).toEqual(['b', 'a', 'c', 'sys', 'off']);
    expect(screen.getByTestId('bot-title').textContent).toBe('5 jobs, 1 failing');
    const failing = screen.getAllByTestId('job-card')[0];
    expect(failing.textContent).toContain('the login expired');
    expect(failing.querySelector('b')?.textContent).toBe('Nightly');
    expect(screen.getAllByTestId('job-card')[3].textContent).toContain("SwarmAI's own");
  });

  it('filters and searches', async () => {
    openBots({ startOn: 'jobs' });
    fireEvent.click(await screen.findByTestId('jobs-filter-system'));
    expect(await cards()).toEqual(['b', 'sys']);          // what failed stays in sight
    fireEvent.click(screen.getByTestId('jobs-filter-all'));
    fireEvent.click(screen.getByTestId('jobs-filter-all'));
    fireEvent.change(screen.getByTestId('jobs-find'), { target: { value: 'nightly' } });
    expect(await cards()).toEqual(['b']);
    fireEvent.change(screen.getByTestId('jobs-find'), { target: { value: 'zzz' } });
    expect(screen.getByTestId('jobs-empty').textContent).toBe('Nothing found');
  });

  it('says when in words; the expression is the tooltip, labelled UTC; a job waited for is named', async () => {
    openBots({ startOn: 'jobs' });
    await cards();
    const when = (i: number) => { const x = within(screen.getAllByTestId('job-card')[i]).getByTestId('job-when'); return [x.textContent, x.getAttribute('title')]; };
    expect(when(3)).toEqual(['Every 30 minutes', '*/30 * * * * (UTC)']);
    expect(when(2)).toEqual(['After Sweep', 'after:sys']);
  });

  it('a list that cannot be read is an error with Retry, not an empty list', async () => {
    s.jobs.fetchRoster.mockRejectedValueOnce(new Error('down'));
    openBots({ startOn: 'jobs' });
    await screen.findByTestId('jobs-load-error');
    expect(screen.queryByTestId('jobs-empty')).toBeNull();
    fireEvent.click(screen.getByTestId('jobs-load-retry'));
    expect(await cards()).toHaveLength(5);
  });

  it('off or never run is idle; a sign-in failure is failing though not counted', () => {
    expect(jobHealth(job('x', { enabled: false, consecutiveFailures: 3 }))).toBe('idle');
    expect(jobHealth(job('x', { lastStatus: 'never' }))).toBe('idle');
    expect(jobHealth(job('x', { lastStatus: 'auth_failed' }))).toBe('failing');
    expect(jobHealth(job('x', { consecutiveFailures: 1 }))).toBe('failing');
    expect(jobHealth(job('x'))).toBe('healthy');
  });
});

describe('one job', () => {
  let card: Awaited<ReturnType<typeof openJob>>;
  it('opens in place with its last output and runs; one that never printed says so', async () => {
    s.jobs.fetchJobRuns.mockResolvedValue({ jobId: 'a', lastOutput: 'FULL REPORT\nline2', lastOutputDate: '', recent: [
      { date: '2026-07-31', status: 'success', tokens: 1, duration: 1, hasOutput: true }] });
    openBots({ startOn: 'jobs' });
    card = await openJob('a');
    expect((await screen.findByTestId('job-output')).textContent).toContain('FULL REPORT');
    expect(screen.getByTestId('job-runs').textContent).toContain('2026-07-31');
    s.jobs.fetchJobRuns.mockResolvedValue({ jobId: 'off', lastOutput: null, lastOutputDate: null, recent: [] });
    card = await openJob('off');
    await waitFor(() => expect(screen.getByTestId('job-detail').textContent).toContain('No output'));
    expect((card.getByTestId('job-action-run-now') as HTMLButtonElement).disabled).toBe(true);
    expect(card.getByTestId('job-action-resume')).toBeTruthy();
    expect(card.queryByTestId('job-action-fix')).toBeNull();
  });

  it('runs now, and shows what came of it', async () => {
    openBots({ startOn: 'jobs' });
    card = await openJob('a');
    s.world.jobs = s.world.jobs.map((j) => (j.id === 'a' ? { ...j, totalRuns: 43 } : j));
    fireEvent.click(card.getByTestId('job-action-run-now'));
    expect(s.jobs.runJob).toHaveBeenCalledWith('a');
    await waitFor(() => expect(screen.getByTestId('job-detail').textContent).toContain('43 times'));
  });

  it.each([[409, 'job-run-already-running', 'job-run-error'], [500, 'job-run-error', 'job-run-already-running']])(
    'a run refused with %i is said as what it is', async (status, shown, absent) => {
      s.jobs.runJob.mockRejectedValue(new ApiError({ code: 'x', message: 'x' } as never, status));
      openBots({ startOn: 'jobs' });
      card = await openJob('a');
      fireEvent.click(card.getByTestId('job-action-run-now'));
      expect(await screen.findByTestId(shown)).toBeTruthy();
      expect(screen.queryByTestId(absent)).toBeNull();
    });

  it('a failing job is handed to Swarm at once, its error as data; an edit waits for the person', async () => {
    const { onDispatch, close } = openBots({ startOn: 'jobs' });
    card = await openJob('b');
    fireEvent.click(card.getByTestId('job-action-edit'));
    expect(onDispatch).toHaveBeenLastCalledWith(expect.stringContaining('(id: b)'), { autoSend: false });
    fireEvent.click(card.getByTestId('job-action-fix'));
    expect(onDispatch).toHaveBeenLastCalledWith(expect.stringMatching(/```job-error\nthe login expired\n```/), { autoSend: true });
    expect(close).toHaveBeenCalled();
  });

  it('SwarmAI\'s own jobs offer no pause, edit or delete', async () => {
    openBots({ startOn: 'jobs' });
    card = await openJob('sys');
    expect(card.getByTestId('job-action-run-now')).toBeTruthy();
    for (const a of ['pause', 'edit', 'delete']) expect(card.queryByTestId(`job-action-${a}`)).toBeNull();
  });

  it('jobs that failed for one reason are one entry: fixed together, run one after the other', async () => {
    const why = { lastStatus: 'failed' as const, consecutiveFailures: 2, lastError: 'the CLI is too old' };
    s.world.jobs = [job('m', { ...why, name: 'Morning scan' }), job('e', { ...why, name: 'Evening scan' }), job('x', { ...why, lastError: 'another' }), job('ok')];
    const { onDispatch, qc } = openBots({ startOn: 'jobs' });
    expect(await cards()).toEqual(['m', 'x', 'ok']);
    const entry = within(screen.getAllByTestId('job-card')[0]);
    expect(entry.getByText('Morning scan, Evening scan')).toBeTruthy();
    // found by the name of one, it is still the whole of it
    fireEvent.change(screen.getByTestId('jobs-find'), { target: { value: 'evening' } });
    expect(await cards()).toEqual(['m']);
    expect(entry.getByText('Morning scan, Evening scan')).toBeTruthy();
    fireEvent.click(entry.getByTestId('job-action-fix'));
    expect(onDispatch).toHaveBeenLastCalledWith(expect.stringMatching(/m, e[\s\S]*the CLI is too old/), { autoSend: true });
    fireEvent.change(screen.getByTestId('jobs-find'), { target: { value: '' } });
    // the first works and leaves the reason; the second is refused, and that is still said
    let first: () => void = () => undefined;
    s.jobs.runJob.mockImplementation((id: string) => (id === 'm' ? new Promise<void>((ok) => { first = ok; }) : Promise.reject(new ApiError({ code: 'x', message: 'x' } as never, 500))));
    fireEvent.click(entry.getByTestId('job-action-run-now'));
    s.world.jobs = s.world.jobs.map((j) => (j.id === 'm' ? job('m', { name: 'Morning scan' }) : j));
    await act(async () => { await qc.invalidateQueries({ queryKey: ['overlay', 'jobs'] }); });
    await waitFor(async () => expect(await cards()).toEqual(['e', 'x', 'm', 'ok']));
    const left = within(screen.getAllByTestId('job-card')[0]);
    expect((left.getByTestId('job-action-run-now') as HTMLButtonElement).disabled).toBe(true);      // read again meanwhile, it is still running
    await act(async () => { first(); });
    expect(await left.findByTestId('job-run-error')).toBeTruthy();
    expect(s.jobs.runJob.mock.calls.map(([id]) => id)).toEqual(['m', 'e']);
  });
});

describe('a new job', () => {
  it('stays as typed when no chat can take it; Escape closes the form, not the page', async () => {
    const { close, onDispatch } = openBots({ startOn: 'jobs' });
    onDispatch.mockReturnValue(false);
    fireEvent.click(await screen.findByTestId('jobs-new-btn'));
    for (const [id, value] of [['name', 'N'], ['schedule', '0 9 * * *'], ['prompt', 'P']]) fireEvent.change(screen.getByTestId(`jobs-new-${id}`), { target: { value } });
    fireEvent.click(screen.getByTestId('jobs-new-submit'));
    expect((screen.getByTestId('jobs-new-name') as HTMLInputElement).value).toBe('N');
    expect(screen.getByTestId('bots-toast').textContent).toContain('No chat can take this');
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(screen.queryByTestId('jobs-new-form')).toBeNull();
    expect(close).not.toHaveBeenCalled();
  });

  it('New Job form routes creation through chat dispatch (never writes yaml)', async () => {
    const { onDispatch } = openBots({ startOn: 'jobs' });

    fireEvent.click(await screen.findByTestId('jobs-new-btn'));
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
    const { onDispatch } = openBots({ startOn: 'jobs' });

    fireEvent.click(await screen.findByTestId('jobs-new-btn'));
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
    const { onDispatch } = openBots({ startOn: 'jobs' });

    fireEvent.click(await screen.findByTestId('jobs-new-btn'));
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

  it('the New Job form says live when it will run', async () => {
    openBots({ startOn: 'jobs' });
    fireEvent.click(await screen.findByTestId('jobs-new-btn'));
    expect(screen.queryByTestId('jobs-new-when')).toBeNull();
    const type = (value: string) => fireEvent.change(screen.getByTestId('jobs-new-schedule'), { target: { value } });
    const line = () => screen.getByTestId('jobs-new-when').textContent;
    type('*/30 *');
    expect(line()).toMatch(/^Five parts/);
    type('*/30 * * * *');
    expect(line()).toBe("Runs, in this computer's time: Every 30 minutes");
    type('*/7 * * * *');
    expect(line()).toBe('Runs as written: */7 * * * * (UTC)');
    type('0 9 * * 7');
    expect(line()).toBe('No date or time matches it');
  });
});
