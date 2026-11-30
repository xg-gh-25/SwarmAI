/**
 * The Swarm Run card (design docs/design/2026-10-31-swarm-run.md §5.9; invariants I12,
 * I13). Questions:
 *  - is it the Swarm Out run list, filtered to this run's children (another run's
 *    children and ordinary runs are not on it), under the run's head line;
 *  - is a child waiting for its lead run not "waiting for you", and does its row offer no
 *    accept or rerun (the backend's actions are rendered as they are);
 *  - is the run's plan on it (PlanView: every package in its layer, the ones not
 *    dispatched yet with what each waits for), above the children's list;
 *  - does "Stop all" call the run's stop, and show only while a child runs;
 *  - does a chat swarm_run block render this card (a dispatch block still renders the
 *    dispatch card).
 */
import { describe, it, expect, vi, beforeEach, beforeAll } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { swarmOutService, type SwarmOutRun, type SwarmRunView } from '../../../../services/swarmOut';
import { SwarmRunCard } from '../SwarmRunCard';
import { _resetDispatchPoll } from '../DispatchCard';
import i18n from '../../../../i18n';

beforeAll(async () => { await i18n.changeLanguage('en'); });

vi.mock('../../../../services/swarmOut', () => ({
  swarmOutService: {
    runs: vi.fn(), swarmRun: vi.fn(), plans: vi.fn(), stopSwarmRun: vi.fn(async () => ({ stopped: ['so_000000000001'], not_stopped: [], lead_turn_stopped: true })),
    stop: vi.fn(), result: vi.fn(() => new Promise(() => {})),
  },
}));
const svc = vi.mocked(swarmOutService);
const RUN = 'run_0123456789ab';

function child(id: string, over: Partial<SwarmOutRun> = {}): SwarmOutRun {
  return {
    dispatch_id: id, hive_id: 'h1', hive: 'explorer', session_id: `9db44de7-b39e-4a35-b739-85b656a0426${id.slice(-1)}`,
    title: `W${id.slice(-1)} · part ${id.slice(-1)}`, origin: 'swarm-out', sent_at: new Date(Date.now() - 3_600_000).toISOString(),   // an hour ago: a fixed date made the stopped child disappear from the card days later
    state: 'running', state_reason: 'streaming', stage: 'running',
    actions: [{ key: 'stop', primary: true }, { key: 'open_session', primary: false }, { key: 'discard', primary: false }],
    project_agent: { brain: 'SwarmAI', mode: 'code-change', revision: 'r', profile: '', delivery: 'bundle', acceptance: 'a', returns: 'commits' },
    result: null, parent_run: RUN, wp: `W${id.slice(-1)}`, needs_person: false,
    ...over,
  } as SwarmOutRun;
}

const VIEW: SwarmRunView = {
  run_id: RUN, project: 'SwarmAI', title: 'Add the export command', profile: 'full', status: 'active', stage: 'build',
  children: 2, planned: 3, children_cost_usd: 1.25,
};

const PLAN = {
  kind: 'run', plan: RUN, title: 'Add the export command', owner: 's', done: false, ready: [], notes: [], text: '',
  layers: [['W1', 'W2'], ['W3']], longest: { chain: [], seconds: 0 },
  packages: [
    { wp: 'W1', title: 'part 1', after: [], layer: 0, dispatches: 1, sent: true, state: 'sent', stage: 'running', dispatch_id: 'so_000000000001', seconds: 60 },
    { wp: 'W2', title: 'part 2', after: [], layer: 0, dispatches: 1, sent: true, state: 'sent', stage: 'awaiting', dispatch_id: 'so_000000000002', seconds: 60 },
    { wp: 'W3', title: 'docs', after: ['W1', 'W2'], layer: 1, dispatches: 0, sent: false, state: 'waiting', waits_for: ['W1', 'W2'], seconds: null },
  ],
};

beforeEach(() => {
  vi.clearAllMocks();
  _resetDispatchPoll();
  svc.swarmRun.mockResolvedValue(VIEW);
  svc.plans.mockResolvedValue([PLAN] as never);
  svc.runs.mockResolvedValue({
    runs: [
      child('so_000000000001'),
      // waiting for its lead run's take: not the person's
      child('so_000000000002', { state: 'stopped', state_reason: 'idle', stage: 'awaiting',
        actions: [{ key: 'open_session', primary: false }, { key: 'discard', primary: false }] }),
      child('so_000000000009', { parent_run: 'run_ffffffffffff', title: 'another run' }),
      child('so_00000000000a', { parent_run: null, title: 'an ordinary run' }),
    ],
    asks: [], answered: [],
  } as never);
});

describe('SwarmRunCard', () => {
  it('lists only this run’s children under the run’s head, the waiting one not as yours', async () => {
    render(<SwarmRunCard block={{ type: 'swarm_run', runId: RUN, project: 'SwarmAI' }} />);
    await screen.findByText('Swarm Run · Add the export command');
    expect(screen.getByTestId('swarm-run-meta').textContent).toContain('SwarmAI · lead run full · 2 children');
    expect(screen.getByTestId('swarm-run-meta').textContent).toContain('$1.25');
    await waitFor(() => expect(screen.getByText('W1 · part 1')).toBeTruthy());
    expect(screen.getByText('W2 · part 2')).toBeTruthy();
    expect(screen.queryByText('another run')).toBeNull();
    expect(screen.queryByText('an ordinary run')).toBeNull();
    const you = screen.getByTestId('swarm-out-section-you');
    expect(within(you).getByText('0')).toBeTruthy();
    expect(screen.queryByTestId('swarm-out-cmd-accept')).toBeNull();
    const plan = await screen.findByTestId('swarm-run-plan');
    // the plan is drawn by PlanGraph (V16): a node per package, its waits in words
    const graph = await within(plan).findByTestId('so-plan-graph');
    const w3 = within(graph).getAllByTestId('so-plan-pkg').find((e) => e.dataset.wp === 'W3')!;
    expect(w3.textContent).toContain('docs');
    expect(w3.textContent).toContain('waits for W1, W2');
    expect(within(plan).queryAllByTestId('so-plan-layer')).toHaveLength(0);
  });

  it('stops the whole run from its head while a child runs', async () => {
    render(<SwarmRunCard block={{ type: 'swarm_run', runId: RUN, project: 'SwarmAI' }} />);
    fireEvent.click(await screen.findByTestId('swarm-run-stop-all'));
    await waitFor(() => expect(svc.stopSwarmRun).toHaveBeenCalledWith(RUN));
  });

  it('says in a line when Stop all left a child running, and shows the plan above the children', async () => {
    svc.stopSwarmRun.mockResolvedValueOnce({ stopped: [], not_stopped: ['so_000000000001'], lead_turn_stopped: true } as never);
    render(<SwarmRunCard block={{ type: 'swarm_run', runId: RUN, project: 'SwarmAI' }} />);
    fireEvent.click(await screen.findByTestId('swarm-run-stop-all'));
    expect((await screen.findByTestId('swarm-run-stop-failed')).textContent).toContain('Not everything stopped');
    const plan = await screen.findByTestId('swarm-run-plan');
    const list = screen.getByTestId('swarm-out-run-list');
    expect(plan.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('offers no Stop all while the lead run cannot be read', async () => {
    svc.swarmRun.mockRejectedValue(new Error('down'));
    render(<SwarmRunCard block={{ type: 'swarm_run', runId: RUN, project: 'SwarmAI' }} />);
    await screen.findByText('The lead run cannot be read now.');
    await waitFor(() => expect(screen.getByText('W1 · part 1')).toBeTruthy());
    expect(screen.queryByTestId('swarm-run-stop-all')).toBeNull();
  });

  it('stops reading the head once the lead run has ended', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      svc.swarmRun.mockResolvedValue({ ...VIEW, status: 'completed' });
      render(<SwarmRunCard block={{ type: 'swarm_run', runId: RUN, project: 'SwarmAI' }} />);
      await screen.findByText('Swarm Run · Add the export command');
      await waitFor(() => expect(svc.swarmRun).toHaveBeenCalled());
      const n = svc.swarmRun.mock.calls.length;
      await vi.advanceTimersByTimeAsync(60_000);
      expect(svc.swarmRun.mock.calls.length).toBe(n);
    } finally {
      vi.useRealTimers();
    }
  });

  it('names the lead run by its title in a child’s big card', async () => {
    render(<SwarmRunCard block={{ type: 'swarm_run', runId: RUN, project: 'SwarmAI' }} />);
    const row = (await screen.findAllByTestId('swarm-out-row')).find((r) => r.getAttribute('data-id') === 'so_000000000002');
    fireEvent.click(row!);
    await waitFor(() => expect(screen.getByTestId('swarm-out-child-of-run').textContent)
      .toBe('part of Swarm Run “Add the export command”'));
  });

  it('shows no Stop all once nothing runs', async () => {
    svc.runs.mockResolvedValue({ runs: [child('so_000000000002', { state: 'stopped', stage: 'accepted', why: 'swarm_run' })], asks: [], answered: [] } as never);
    render(<SwarmRunCard block={{ type: 'swarm_run', runId: RUN, project: 'SwarmAI' }} />);
    await screen.findByText('Swarm Run · Add the export command');
    await waitFor(() => expect(screen.getByText('W2 · part 2')).toBeTruthy());
    expect(screen.queryByTestId('swarm-run-stop-all')).toBeNull();
  });
});
