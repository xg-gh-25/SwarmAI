/**
 * The dispatch plan's picture (design docs/design/2026-11-30-session-dispatch-plan.md §4.6,
 * invariant P9). Questions:
 *  - does a chat tab's Canvas Runs tab (RunBoard, session scope) draw a plan as a group of
 *    its runs (design 2026-11-30-runs-grouped-by-plan §4.3), and a Swarm Run card show it
 *    with PlanView?
 *  - does a child that went out keep its dependency (an edge of the plan's graph,
 *    PlanGraph) on the Swarm Run card, and is PlanLayers gone (V16)?
 *  - is only a wait on the person amber: a package whose run waits on the agent, or that
 *    simply runs, never is, and then the next step is the line that stands out?
 *  - does a package not sent show its task and acceptance on a click, and a sent one open
 *    its big card?
 */
import { describe, it, expect, vi, beforeEach, beforeAll } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { swarmOutService, type DispatchPlanView, type SwarmOutRun } from '../../services/swarmOut';
import { RunBoard } from './RunBoard';
import { PlanView, planDuration } from './PlanView';
import { SwarmRunCard } from '../../pages/chat/components/SwarmRunCard';
import { _resetDispatchPoll } from '../../pages/chat/components/DispatchCard';
import { _resetSharedPolls } from './runsPoll';
import i18n from '../../i18n';

beforeAll(async () => { await i18n.changeLanguage('en'); });

vi.mock('../../services/swarmOut', () => ({
  swarmOutService: { runs: vi.fn(), plans: vi.fn(), swarmRun: vi.fn(), stop: vi.fn(), result: vi.fn(() => new Promise(() => {})) },
}));
const svc = vi.mocked(swarmOutService);
const SID = 's-abc123';
const RUN = 'run_0123456789ab';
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
  _resetDispatchPoll();
});

describe('PlanView', () => {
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

  it('turns amber only for a wait on the person', async () => {
    const rows = ROWS();
    rows[2] = run('so_000000000006', { state: 'waiting', state_reason: 'question', stage: 'needs_answer', needs_person: true });
    render(<PlanView plan={plan()} runs={rows} onOpenRun={() => undefined} />);
    const verdict = screen.getByTestId('so-plan-verdict');
    expect(verdict.dataset.kind).toBe('you');
    expect(verdict.textContent).toBe('W6 waits for you');
    expect(verdict.getAttribute('style')).toContain('var(--color-status-warning)');
    const you = (await screen.findAllByTestId('so-plan-pkg')).filter((e) => e.dataset.you);
    expect(you.map((e) => e.dataset.wp)).toEqual(['W6']);          // W2 waits on the agent: not amber
  });

  it('opens a sent package and shows a package not sent', async () => {
    const open = vi.fn();
    render(<PlanView plan={plan()} runs={ROWS()} onOpenRun={open} />);
    const pkgs = await screen.findAllByTestId('so-plan-pkg');
    fireEvent.click(pkgs.find((e) => e.dataset.wp === 'W6')!);
    expect(open).toHaveBeenCalledWith('so_000000000006');
    fireEvent.click(pkgs.find((e) => e.dataset.wp === 'W8')!);
    const d = screen.getByTestId('so-plan-detail');
    expect(d.textContent).toContain('run the e2e suite') ;
    expect(d.textContent).toContain('it passes');
  });

  it('says a dropped package will not go out, in its verdict and its detail', async () => {
    const p = plan();
    p.packages = [
      { ...p.packages[1], state: 'closed', stage: 'closed', dropped: true, dropped_why: 'not needed' },
      p.packages[2],
      { ...p.packages[3], after: ['W2'], waits_for: [], state: 'upstream_closed', closed_upstream: ['W2'], dropped: true, dropped_why: 'upstream W2 dropped' },
    ];
    p.layers = [['W2', 'W6'], ['W8']];
    const rows = [run('so_000000000002', { state: 'stopped', stage: 'closed', why: 'discarded' }), run('so_000000000006')];
    render(<PlanView plan={p} runs={rows} onOpenRun={() => undefined} />);
    const verdict = screen.getByTestId('so-plan-verdict');
    expect(verdict.dataset.kind).toBe('sent');
    expect(verdict.textContent).toBe('Every package left is out · W8 will not go out');
    const pkgs = await screen.findAllByTestId('so-plan-pkg');
    fireEvent.click(pkgs.find((e) => e.dataset.wp === 'W8')!);
    const d = screen.getByTestId('so-plan-detail');
    expect(d.textContent).toContain('upstream W2 discarded');
    expect(d.textContent).not.toContain('Not dispatched yet');
  });

  it('is the Swarm Run card’s plan too, a dispatched child keeping its dependency', async () => {
    svc.swarmRun.mockResolvedValue({ run_id: RUN, project: 'SwarmAI', title: 'Export', profile: 'full', status: 'active',
      stage: 'build', children: 2, planned: 3, children_cost_usd: null } as never);
    const kids = [run('so_000000000001', { parent_run: RUN, wp: 'W1' }), run('so_000000000002', { parent_run: RUN, wp: 'W2' })];
    svc.runs.mockResolvedValue({ runs: kids, asks: [], answered: [] } as never);
    svc.plans.mockResolvedValue([plan({
      kind: 'run', plan: RUN, title: 'Export', layers: [['W1'], ['W2', 'W3']],
      packages: [
        { wp: 'W1', title: 'part 1', after: [], layer: 0, dispatches: 1, sent: true, state: 'sent', stage: 'running', dispatch_id: 'so_000000000001', seconds: 60 },
        { wp: 'W2', title: 'part 2', after: ['W1'], layer: 1, dispatches: 1, sent: true, state: 'sent', stage: 'running', dispatch_id: 'so_000000000002', seconds: 60, early: ['W1'] },
        { wp: 'W3', title: 'docs', after: ['W1'], layer: 1, dispatches: 0, sent: false, state: 'waiting', waits_for: ['W1'], seconds: null },
      ] })]);
    render(<SwarmRunCard block={{ type: 'swarm_run', runId: RUN, project: 'SwarmAI' }} />);
    const card = await screen.findByTestId('swarm-run-plan');
    expect(svc.plans).toHaveBeenCalledWith({ run: RUN });
    const p = within(card).getByTestId('so-plan');                 // the same component
    const graph = await within(p).findByTestId('so-plan-graph');    // drawn by PlanGraph (V16)
    expect(within(p).queryAllByTestId('so-plan-layer')).toHaveLength(0);
    const w2 = within(graph).getAllByTestId('so-plan-pkg').find((e) => e.dataset.wp === 'W2')!;
    expect(w2.dataset.state).toBe('sent');
    // the sent child keeps its dependency: an edge W1 -> W2
    expect(within(graph).getAllByTestId('so-pg-edge').map((e) => `${e.dataset.u}>${e.dataset.v}`)).toEqual(['W1>W2', 'W1>W3']);
    const w3 = within(graph).getAllByTestId('so-plan-pkg').find((e) => e.dataset.wp === 'W3')!;
    expect(w3.textContent).toContain('waits for W1');
    // "sent before its upstream" is one muted mark in the graph, never amber
    const mark = within(w2).getByTestId('so-plan-mark');
    expect(mark.getAttribute('title')).toContain('W1');
    expect(mark.getAttribute('style') ?? '').not.toContain('warning');
    await waitFor(() => expect(screen.queryByTestId('swarm-run-pending')).toBeNull());
  });

  it('says durations as the text DAG does', () => {
    expect([planDuration(2100), planDuration(4320), planDuration(6420), planDuration(3600), planDuration(null)])
      .toEqual(['35m', '1h12m', '1h47m', '1h', '—']);
  });
});
