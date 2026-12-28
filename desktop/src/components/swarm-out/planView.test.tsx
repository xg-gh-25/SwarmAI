/**
 * Dispatch plans on the run board (design docs/design/2026-11-30-runs-grouped-by-plan.md
 * §4.3): is a session's plan drawn as a group of its runs, and is a duration worded as the
 * backend words it?
 */
import { describe, it, expect, vi, beforeEach, beforeAll } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import { swarmOutService, type DispatchPlanView, type SwarmOutRun } from '../../services/swarmOut';
import { RunBoard } from './RunBoard';
import { planDuration } from './PlanView';
import { _resetSharedPolls } from './runsPoll';
import i18n from '../../i18n';

beforeAll(async () => { await i18n.changeLanguage('en'); });

vi.mock('../../services/swarmOut', () => ({
  swarmOutService: { runs: vi.fn(), plans: vi.fn(), swarmRun: vi.fn(), stop: vi.fn(), result: vi.fn(() => new Promise(() => {})) },
}));
const svc = vi.mocked(swarmOutService);
const SID = 's-abc123';
const NOW = Date.now();

function run(id: string, over: Partial<SwarmOutRun> = {}): SwarmOutRun {
  return {
    dispatch_id: id, hive_id: 'h1', hive: 'explorer', session_id: `hs-${id}`, title: `run ${id}`, origin: 'swarm-out',
    sent_at: new Date(NOW - 3_600_000).toISOString(), state: 'running', state_reason: 'streaming', stage: 'running',
    actions: [{ key: 'stop', primary: true }], result: null, dispatched_from: SID, needs_person: false, ...over,
  } as SwarmOutRun;
}

function plan(over: Partial<DispatchPlanView> = {}): DispatchPlanView {
  return {
    kind: 'plan', plan: 'pl_3f9a1c2e', title: 'Elastic Hive', owner: SID, done: false, ready: [], notes: [], text: '',
    layers: [['W1', 'W2'], ['W6'], ['W8']],
    longest: { chain: [{ wp: 'W1', seconds: 2100, state: 'done' }, { wp: 'W6', seconds: 4320, state: 'sent' }], seconds: 6420 },
    packages: [
      { wp: 'W1', title: 'carrier', after: [], layer: 0, dispatches: 1, sent: true, state: 'done', stage: 'accepted', dispatch_id: 'so_000000000001', seconds: 2100 },
      { wp: 'W2', title: 'placement', after: [], layer: 0, dispatches: 1, sent: true, state: 'sent', stage: 'awaiting', dispatch_id: 'so_000000000002', seconds: 600 },
      { wp: 'W6', title: 'round', after: ['W1'], layer: 1, dispatches: 1, sent: true, state: 'sent', stage: 'running', dispatch_id: 'so_000000000006', seconds: 4320, early: ['W1'] },
      { wp: 'W8', title: 'e2e', after: ['W6'], layer: 2, dispatches: 0, sent: false, state: 'waiting', waits_for: ['W6'], seconds: null,
        task: 'run the e2e suite', acceptance: 'it passes' },
    ],
    ...over,
  };
}

const ROWS = () => [
  run('so_000000000001', { state: 'stopped', stage: 'accepted' }),
  // waits on the agent (it answers for it): not the person's
  run('so_000000000002', { state: 'stopped', state_reason: 'idle', stage: 'awaiting', needs_person: false,
    actions: [{ key: 'accept', primary: true }] }),
  run('so_000000000006'),
];

beforeEach(() => {
  vi.clearAllMocks();
  _resetSharedPolls();
});

describe('dispatch plans', () => {
  it('draws the plan in the Canvas Runs tab as a group of its runs, not a section of its own', async () => {
    svc.plans.mockResolvedValue([plan()]);
    const rows = ROWS().map((r, i) => ({ ...r, plan: 'pl_3f9a1c2e', wp: ['W1', 'W2', 'W6'][i] }));
    render(<RunBoard scope="session" sessionId={SID} compact now={NOW}
      source={{ data: { runs: rows, asks: [], answered: [] } as never, failed: false, reload: () => undefined }} />);
    await waitFor(() => expect(screen.getByTestId('so-group').textContent).toContain('Elastic Hive'));
    expect(svc.plans).toHaveBeenCalledWith({ session: SID });
    expect(screen.queryByTestId('so-plans')).toBeNull();
    const g = screen.getByTestId('so-group');
    expect(within(screen.getByTestId('so-running')).getByTestId('so-group')).toBe(g);
    expect(within(g).getAllByTestId('so-run-card').map((c) => c.dataset.id)).toEqual(['so_000000000002', 'so_000000000006']);
    expect(within(g).getByTestId('so-group-line').dataset.wp).toBe('W1');
    expect(within(g).getByTestId('so-group-ghost').dataset.wp).toBe('W8');
    expect(within(g).getByTestId('so-group-line-says').textContent).toBe('W8 waits for W6');
    expect(within(g).getByTestId('so-group-progress').textContent).toBe('1/4 done · 1h47m');
    // sent before its upstream: one small mark on its card, said on hover
    const w6 = within(g).getAllByTestId('so-run-card')[1];
    expect(within(w6).getByTestId('so-mark').getAttribute('title')).toContain('sent before upstream W1 was done');
  });

  it('says durations as the text DAG does', () => {
    expect([planDuration(2100), planDuration(4320), planDuration(6420), planDuration(3600), planDuration(null)])
      .toEqual(['35m', '1h12m', '1h47m', '1h', '—']);
  });
});
