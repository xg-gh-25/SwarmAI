/**
 * Runs grouped by plan, the boards (design docs/design/2026-11-30-runs-grouped-by-plan.md
 * §4.3, the invariants of §5).
 *
 * Questions:
 *  - I5: on both boards, does each run appear once, and does a run that names a plan whose
 *    document is not loaded, failed to load or is another session's still appear, in a
 *    group built from the runs?
 *  - I6: is a group only its runs' ``plan`` / ``parent_run``: two runs with the same title
 *    and different plans in two groups, runs with neither each on their own?
 *  - I7: does a package sent twice show only its latest run, its live stage saying
 *    "attempt 2", and its big card list both attempts?
 *  - I8: is a group with a run that waits on the person first, its frame (head, line,
 *    rail) never amber, and a group that waits only on the agent not moved first?
 *  - I9: are the section count and the verdict counted in pieces of work (a group or a
 *    loose run is one, a piece that waits on the person counted once), and only pieces
 *    with a live run (a plan whose packages were never sent is on the folded line)?
 *  - is today's RunningCard drawn unchanged inside a group (only the package id, what it
 *    waits for and the attempt added); do J / K walk the runs in the order shown; is the
 *    Canvas plan section gone?
 */
import { describe, it, expect, vi, beforeAll, beforeEach, afterEach } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import type { DispatchPlanPackage, DispatchPlanView, SwarmOutAction, SwarmOutRun, SwarmOutRuns } from '../../services/swarmOut';
import { swarmOutService } from '../../services/swarmOut';
import i18n from '../../i18n';
import { RunBoard } from './RunBoard';
import { boardPieces, groupKey, groupLine } from './runGroups';
import { nodeLook } from './PlanGraph';
import { planVerdict } from './PlanView';
import { boardParts } from './runReview';
import { _resetSharedPolls } from './runsPoll';

vi.mock('../../services/swarmOut', () => {
  const never = () => new Promise(() => {});
  const svc: Record<string, unknown> = { runs: vi.fn(), plans: vi.fn(), fleet: vi.fn(async () => ({ hives: [] })) };
  return {
    swarmOutService: new Proxy(svc, {
      get: (t, k: string) => (k in t ? t[k] : (t[k] = vi.fn(never))),
    }),
  };
});
const plansFn = vi.mocked(swarmOutService.plans);

beforeAll(async () => { await i18n.changeLanguage('en'); });
beforeEach(() => { plansFn.mockReset(); plansFn.mockResolvedValue([]); _resetSharedPolls(); window.localStorage.clear(); });
afterEach(() => { cleanup(); });

const NOW = Date.parse('2026-11-30T12:00:00Z');
const at = (min: number) => new Date(NOW - min * 60_000).toISOString();
const A = (key: SwarmOutAction['key'], primary = false, variant?: SwarmOutAction['variant']): SwarmOutAction =>
  ({ key, primary, ...(variant ? { variant } : {}) });
const ACTIONS: Record<string, SwarmOutAction[]> = {
  running: [A('stop', true), A('open_session'), A('discard')],
  needs_answer: [A('answer', false, 'hint'), A('open_session'), A('discard')],
  awaiting: [A('accept', true, 'verdict'), A('rerun'), A('open_session'), A('discard')],
  accepted: [A('open_session', false, 'read_only')],
  closed: [],
};

function run(id: string, stage: NonNullable<SwarmOutRun['stage']>, over: Partial<SwarmOutRun> = {}): SwarmOutRun {
  return {
    dispatch_id: id, hive_id: 'h1', hive: 'explorer', session_id: `hs-${id}`, title: `task ${id}`,
    origin: 'swarm-out', sent_at: at(60),
    state: stage === 'running' ? 'running' : stage === 'needs_answer' ? 'waiting' : 'stopped', state_reason: 'idle',
    project_agent: { brain: 'SwarmAI', mode: 'code-change', revision: 'r1', profile: 'full', acceptance: 'tests', returns: 'commits' },
    result: null, stage, actions: ACTIONS[stage] ?? [], why: null,
    settle: { code: 'none', why_not: ['verdict'], settled: stage === 'accepted' || stage === 'closed' ? { at: at(30) } : null },
    dispatched_from: 'S1', owner_session: 'S1', needs_person: stage === 'accepted' || stage === 'closed' ? null : false,
    live_stage: stage === 'running' ? { run_id: `run_${id}`, stage: 'build', stages: ['evaluate', 'plan', 'build', 'review', 'test', 'deliver', 'reflect'], at: null } : null,
    live_now: stage === 'running' ? { text: null, tool: 'Edit', object: 'backend/x.py', checked_at: at(1) } : null,
    ...over,
  } as SwarmOutRun;
}
const youRun = (id: string, over: Partial<SwarmOutRun> = {}) => run(id, 'needs_answer', { needs_person: true, state_reason: 'question', ...over });

function pkg(wp: string, over: Partial<DispatchPlanPackage> = {}): DispatchPlanPackage {
  return { wp, title: `${wp} work`, after: [], layer: 0, dispatches: 1, sent: true, state: 'sent', seconds: 600, ...over };
}
function plan(id: string, packages: DispatchPlanPackage[], over: Partial<DispatchPlanView> = {}): DispatchPlanView {
  const layers: string[][] = [];
  for (const p of packages) (layers[p.layer] ??= []).push(p.wp);
  return { kind: 'plan', plan: id, title: `Plan ${id}`, owner: 'S1', packages, layers, ready: [], done: false,
    longest: { chain: [], seconds: 4320 }, notes: [], text: '', ...over };
}
const data = (runs: SwarmOutRun[]): SwarmOutRuns => ({ runs, asks: [], answered: [], errors: [] }) as SwarmOutRuns;
const source = (runs: SwarmOutRun[]) => ({ data: data(runs), failed: false, reload: () => undefined });
const board = (runs: SwarmOutRun[], scope: 'all' | 'session' = 'session') =>
  render(<RunBoard scope={scope} sessionId="S1" source={source(runs)} now={NOW} />);
const cardIds = () => screen.getAllByTestId('so-run-card').map((c) => c.getAttribute('data-id'));
const groups = () => screen.queryAllByTestId('so-group');

describe('I5: every run once, and a run of a plan never lost', () => {
  for (const [why, answer] of [['not loaded', () => new Promise(() => {})], ['failed', () => Promise.reject(new Error('down'))],
    ['another session\'s', () => Promise.resolve([])]] as const) {
    it(`a run whose plan is ${why} is in a group built from the runs`, async () => {
      plansFn.mockImplementation(answer as never);
      const rows = [run('a1', 'running', { plan: 'pl_00000001', wp: 'W1', title: 'W1 · parser' }),
        run('a2', 'running', { plan: 'pl_00000001', wp: 'W2', title: 'W2 · docs' }), run('l1', 'running')];
      for (const scope of ['session', 'all'] as const) {
        board(rows, scope);
        await waitFor(() => expect(plansFn).toHaveBeenCalled());
        const [g] = groups();
        expect(g.dataset.group).toBe('plan:pl_00000001');
        expect(within(g).getAllByTestId('so-run-card').map((c) => c.dataset.id)).toEqual(['a1', 'a2']);
        expect(cardIds().sort()).toEqual(['a1', 'a2', 'l1']);       // each once, none lost
        cleanup();
      }
    });
  }

  it('a done package is a line in its group, never also a row of Recently done', async () => {
    plansFn.mockResolvedValue([plan('pl_00000001', [pkg('W1', { state: 'done', stage: 'accepted', dispatch_id: 'd1' }),
      pkg('W2', { dispatch_id: 'd2' })])]);
    board([run('d1', 'accepted', { plan: 'pl_00000001', wp: 'W1', title: 'W1 · parser' }),
      run('d2', 'running', { plan: 'pl_00000001', wp: 'W2', title: 'W2 · docs' })]);
    const g = (await screen.findAllByTestId('so-group'))[0];
    await waitFor(() => expect(within(g).getByTestId('so-group-progress').textContent).toContain('1/2 done'));
    expect(within(g).getByTestId('so-group-line').dataset.wp).toBe('W1');
    expect(screen.queryAllByTestId('so-done-line')).toHaveLength(0);
    expect(screen.queryAllByTestId('so-done-day')).toHaveLength(0);
    expect(cardIds()).toEqual(['d2']);
  });
});

describe('I6: a group is the id written at dispatch, never the title', () => {
  it('two runs with one title and two plans are two groups; runs of neither stand alone', () => {
    // two packages each: a one-package plan is drawn as its run's card, not a group
    board([run('p1', 'running', { plan: 'pl_0000000a', wp: 'W1', title: 'Fix login' }),
      run('q1', 'running', { plan: 'pl_0000000a', wp: 'W2', title: 'Fix login' }),
      run('p2', 'running', { plan: 'pl_0000000b', wp: 'W1', title: 'Fix login' }),
      run('q2', 'running', { plan: 'pl_0000000b', wp: 'W2', title: 'Fix login' }),
      run('l1', 'running', { title: 'Fix login' }), run('l2', 'running', { title: 'Fix login' }),
      run('c1', 'running', { parent_run: 'run_0000000000aa', wp: 'W1', title: 'Fix login' }),
      run('c2', 'running', { parent_run: 'run_0000000000aa', wp: 'W2', title: 'Fix login' })]);
    expect(groups().map((g) => g.dataset.group).sort()).toEqual(['plan:pl_0000000a', 'plan:pl_0000000b', 'run:run_0000000000aa']);
    const inGroups = groups().flatMap((g) => within(g).getAllByTestId('so-run-card').map((c) => c.dataset.id));
    expect(inGroups.sort()).toEqual(['c1', 'c2', 'p1', 'p2', 'q1', 'q2']);
    expect(cardIds().filter((id) => !inGroups.includes(id)).sort()).toEqual(['l1', 'l2']);
    expect([groupKey({ plan: null, parent_run: null }), groupKey({ plan: 'pl_x', parent_run: null }),
      groupKey({ plan: null, parent_run: 'run_y' })]).toEqual([null, 'plan:pl_x', 'run:run_y']);
  });
});

describe('I7: a package sent again', () => {
  it('shows its latest run, says the attempt, and its big card lists both (a one-package plan: its run\'s card)', async () => {
    const first = run('t1', 'closed', { plan: 'pl_00000001', wp: 'W1', title: 'W1 · parser', sent_at: at(120), why: 'discarded' });
    const second = run('t2', 'running', { plan: 'pl_00000001', wp: 'W1', title: 'W1 · parser', sent_at: at(20) });
    plansFn.mockResolvedValue([plan('pl_00000001', [pkg('W1', { dispatches: 2, dispatch_id: 't2', attempts: [
      { dispatch_id: 't1', sent_at: first.sent_at, hive: 'elastic', stage: 'closed', ended: at(100) },
      { dispatch_id: 't2', sent_at: second.sent_at, hive: 'explorer', stage: 'running', ended: null }] })])]);
    board([first, second]);
    await waitFor(() => expect(plansFn).toHaveBeenCalled());
    await waitFor(() => expect(screen.getByTestId('so-run-title').textContent).toBe('parser'));
    expect(screen.queryByTestId('so-group')).toBeNull();
    expect(cardIds()).toEqual(['t2']);                              // the earlier attempt is not a card
    expect(screen.queryAllByTestId('so-group-line')).toHaveLength(0);
    // which attempt, after the live stage, in the card's one sentence (never in the title)
    expect(screen.getByTestId('so-now-line').textContent).toBe('On the Hive · BUILD 3/7 · attempt 2 · Edit backend/x.py');
    expect(screen.getByTestId('so-run-title').textContent).not.toContain('attempt');
    fireEvent.click(screen.getByTestId('so-run-title'));
    const tries = await screen.findAllByTestId('swarm-out-review-attempt');
    expect(tries.map((x) => x.dataset.id)).toEqual(['t2', 't1']);   // the latest first
    expect(tries[0].textContent).toContain('attempt 2');
    expect(tries[1].textContent).toContain('attempt 1');
    expect(tries[1].textContent).toContain('elastic');
  });

  it('counts the attempt from the runs when the plan is not read', async () => {
    plansFn.mockImplementation(() => new Promise(() => {}));
    board([run('t1', 'closed', { plan: 'pl_00000001', wp: 'W1', sent_at: at(120) }),
      run('t2', 'running', { plan: 'pl_00000001', wp: 'W1', sent_at: at(20) })]);
    expect(cardIds()).toEqual(['t2']);
    expect(screen.getByTestId('so-now-line').textContent).toContain(' · attempt 2');
  });
});

describe('I8: what waits on you comes first, said by its card, never by the frame', () => {
  it('orders the group waiting on you first, the agent-only group by its last change, and keeps the frame quiet', async () => {
    const rows = [
      // a group waiting on the agent only, changed long ago
      run('g1', 'awaiting', { plan: 'pl_0000000a', wp: 'W1', sent_at: at(300), result: { ended_at: at(290) } as never }),
      // a loose run that changed a minute ago
      run('l1', 'running', { sent_at: at(1) }),
      // a group with a run that waits on the person, older than both
      run('y1', 'running', { plan: 'pl_0000000b', wp: 'W1', sent_at: at(400) }),
      youRun('y2', { plan: 'pl_0000000b', wp: 'W2', sent_at: at(500) }),
    ];
    board(rows);
    const order = screen.getAllByTestId('so-run-card').map((c) => c.dataset.id);
    expect(order).toEqual(['y2', 'y1', 'l1', 'g1']);               // the you group, its you card first
    const you = groups().find((g) => g.dataset.group === 'plan:pl_0000000b')!;
    expect(you.dataset.you).toBe('true');
    for (const id of ['so-group-head', 'so-group-rail']) {
      const el = within(you).getByTestId(id);
      expect(el.outerHTML.replace(/<div[^>]*so-run-card[\s\S]*$/, '')).not.toMatch(/status-warning|attention/);
    }
    expect(within(you).getByTestId('so-group-head').outerHTML).not.toMatch(/status-warning/);
    // the card says it: its amber bar and decide strip
    const card = within(you).getAllByTestId('so-run-card')[0];
    expect(card.className).toContain('so-card--you');
    // a group waiting on you is not folded away
    expect(within(you).queryByTestId('so-group-fold')).toBeNull();
  });

  it('a loose run waiting on you comes before a group that waits on nobody', () => {
    board([run('g1', 'running', { plan: 'pl_0000000a', wp: 'W1', sent_at: at(1) }),
      run('g2', 'running', { plan: 'pl_0000000a', wp: 'W2', sent_at: at(1) }), youRun('y1', { sent_at: at(300) })]);
    expect(screen.getAllByTestId('so-run-card').map((c) => c.dataset.id)).toEqual(['y1', 'g1', 'g2']);
  });

  it('the line under the head says only what the rail does not, never in amber', async () => {
    plansFn.mockResolvedValue([plan('pl_00000001', [
      pkg('W1', { dispatch_id: 'a1' }),
      pkg('W2', { layer: 1, after: ['W1'], sent: false, state: 'waiting', waits_for: ['W1'], dispatches: 0, seconds: null }),
      pkg('W3', { sent: false, state: 'ready', dispatches: 0, seconds: null })])]);
    board([run('a1', 'running', { plan: 'pl_00000001', wp: 'W1' })]);
    const says = await screen.findByTestId('so-group-line-says');
    expect(says.textContent).toBe('W3 ready · for the agent to send · W2 waits for W1');
    expect(says.getAttribute('style') ?? '').not.toMatch(/warning/);
    const ghosts = screen.getAllByTestId('so-group-ghost');
    expect(ghosts.map((g) => g.dataset.wp)).toEqual(['W3', 'W2']);      // layer, then package id
    expect(within(ghosts[1]).getByTestId('so-after').textContent).toBe('← W1');
    fireEvent.click(ghosts[1]);
    expect(screen.getByTestId('so-group-ghost-detail')).toBeTruthy();
  });
});

describe('I9: counted in pieces of work', () => {
  it('a group and a loose run are one each; a piece waiting on you is counted once', () => {
    const rows = [youRun('y1', { plan: 'pl_0000000a', wp: 'W1' }), youRun('y2', { plan: 'pl_0000000a', wp: 'W2' }),
      run('a1', 'running', { plan: 'pl_0000000b', wp: 'W1' }), run('a2', 'running', { plan: 'pl_0000000b', wp: 'W2' }),
      run('l1', 'running')];
    board(rows);
    const v = screen.getByTestId('so-session-verdict');
    expect([v.dataset.you, v.dataset.follows, v.dataset.others]).toEqual(['1', '2', '0']);
    expect(v.textContent).toBe('1 piece of work needs your decision · Swarm follows the other 2');
    const head = screen.getByTestId('so-running').querySelector('span.inline-block')!;
    expect(head.textContent).toBe('3');
    const parts = boardParts(rows, [], NOW);
    expect(boardPieces({ ...parts, all: rows, plans: null }).counts).toEqual({ running: 3, you: 1, follows: 2, others: 0, recent: 0 });
  });
});

describe('I9: a plan with nothing running is not "followed"', () => {
  it('an open plan whose packages are not sent yet is not under Running: it is on the folded line', () => {
    const doc = plan('pl_00000001', [pkg('W1', { sent: false, state: 'ready', dispatches: 0, seconds: null })]);
    const rows = [run('l1', 'running')];
    const parts = boardParts(rows, [], NOW);
    const p = boardPieces({ ...parts, all: rows, plans: [doc] });
    expect(p.counts).toEqual({ running: 1, you: 0, follows: 1, others: 0, recent: 0 });
    expect(p.unsent.map((u) => u.key)).toEqual(['plan:pl_00000001']);
  });
});

describe('the card, the walk and the sections', () => {
  it('draws today\'s RunningCard unchanged inside a group', () => {
    const loose = run('c1', 'running', { title: 'parser' });
    const { unmount } = board([loose]);
    const strip = (el: HTMLElement) => {
      const copy = el.cloneNode(true) as HTMLElement;
      const title = copy.querySelector('[data-testid="so-run-title"]')!;
      title.textContent = '';
      title.removeAttribute('title');            // the run's own title differs: it names the package
      return copy.outerHTML;
    };
    const alone = strip(screen.getByTestId('so-run-card'));
    unmount();
    board([run('c1', 'running', { title: 'W1 · parser', plan: 'pl_00000001', wp: 'W1' }),
      run('c2', 'running', { title: 'W2 · docs', plan: 'pl_00000001', wp: 'W2' })]);
    const inGroup = screen.getAllByTestId('so-run-card').find((c) => c.dataset.id === 'c1')!;
    expect(within(screen.getByTestId('so-group')).getAllByTestId('so-run-card')[0]).toBe(inGroup);
    expect(strip(inGroup)).toBe(alone);
    expect(within(inGroup).getByTestId('so-wp').textContent).toBe('W1');
    expect(within(inGroup).getByTestId('so-run-title').textContent).toBe('W1 parser');
    // the five stations, the still partial fill after the current one, the now line
    expect(within(inGroup).getAllByTestId('so-station')).toHaveLength(5);
    expect(inGroup.querySelectorAll('.so-flow')).toHaveLength(1);
    expect(within(inGroup).getByTestId('so-now-line').textContent).toContain('backend/x.py');
  });

  it('J walks the runs in the order shown: the groups as sorted, then the loose runs', async () => {
    plansFn.mockResolvedValue([plan('pl_00000001', [pkg('W1', { dispatch_id: 'a1' }), pkg('W2', { dispatch_id: 'a2' })])]);
    board([run('l1', 'running', { sent_at: at(90) }),
      run('a1', 'running', { plan: 'pl_00000001', wp: 'W1', title: 'W1 · parser', sent_at: at(5) }),
      run('a2', 'running', { plan: 'pl_00000001', wp: 'W2', title: 'W2 · docs', sent_at: at(5) })]);
    await waitFor(() => expect(screen.getByTestId('so-group').textContent).toContain('Plan pl_00000001'));
    fireEvent.click(within(screen.getByTestId('so-group')).getAllByTestId('so-run-title')[0]);
    const pos = await screen.findByTestId('swarm-out-review-position');
    expect(pos.textContent).toBe('Plan pl_00000001 · W1 · 1 / 3');
    expect(screen.getByTestId('swarm-out-review-plan').textContent).toBe('Plan pl_00000001');
    await act(async () => { fireEvent.keyDown(window, { key: 'j' }); });
    expect(screen.getByTestId('swarm-out-review-position').textContent).toBe('Plan pl_00000001 · W2 · 2 / 3');
    await act(async () => { fireEvent.keyDown(window, { key: 'j' }); });
    expect(screen.getByTestId('swarm-out-review-position').textContent).toBe('Run 3 / 3');
    await act(async () => { fireEvent.keyDown(window, { key: 'k' }); });
    expect(screen.getByTestId('swarm-out-review-title').textContent).toContain('docs');
  });

  it('has no separate plan section, and a done plan of one package is its run\'s row in Recently done', async () => {
    plansFn.mockResolvedValue([plan('pl_00000001', [pkg('W1', { state: 'done', dispatch_id: 'd1' })], { done: true })]);
    board([run('d1', 'accepted', { plan: 'pl_00000001', wp: 'W1' })]);
    await waitFor(() => expect(plansFn).toHaveBeenCalled());
    fireEvent.click(await screen.findByTestId('so-done-accepted'));       // the day's accepted, folded
    expect(screen.getAllByTestId('so-done-line')).toHaveLength(1);
    expect(screen.queryByTestId('so-plans')).toBeNull();
    expect(screen.queryByTestId('so-plan-done-row')).toBeNull();
    expect(screen.queryAllByTestId('so-group')).toHaveLength(0);
  });

  it('the Swarm Out panel reads every plan of this person, and names where each came from on hover', async () => {
    plansFn.mockResolvedValue([plan('pl_00000001', [pkg('W1', { dispatch_id: 'a1' }), pkg('W2', { dispatch_id: 'a2' })], { owner_title: 'Pollinate 发版阻断项' })]);
    render(<RunBoard source={source([run('a1', 'running', { plan: 'pl_00000001', wp: 'W1' }), run('a2', 'running', { plan: 'pl_00000001', wp: 'W2' })])} now={NOW} />);
    await waitFor(() => expect(screen.getByTestId('so-group-head').getAttribute('title')).toBe('from “Pollinate 发版阻断项”'));
    // not as visible text: only its hover title, and a copy for screen readers
    const head = screen.getByTestId('so-group-head');
    expect(head.querySelector('[data-testid="so-group-from"]')).toBeNull();
    expect([...head.querySelectorAll('span')].filter((x) => x.textContent?.includes('Pollinate')).map((x) => x.className)).toEqual(['sr-only']);
    expect(plansFn).toHaveBeenCalledWith({ scope: 'all' });
  });

  it('folds a long group and keeps the fold', async () => {
    const pk = ['W1', 'W2', 'W3'].map((w, i) => pkg(w, { state: 'done', dispatch_id: `d${i}` }));
    plansFn.mockResolvedValue([plan('pl_00000001', [...pk, pkg('W4', { dispatch_id: 'r1', layer: 1, after: ['W3'] }),
      ...['W5', 'W6', 'W7'].map((w) => pkg(w, { layer: 2, after: ['W4'], sent: false, state: 'waiting', waits_for: ['W4'], dispatches: 0, seconds: null }))])]);
    const rows = [...pk.map((p, i) => run(`d${i}`, 'accepted', { plan: 'pl_00000001', wp: p.wp })),
      run('r1', 'running', { plan: 'pl_00000001', wp: 'W4' })];
    board(rows);
    expect((await screen.findByTestId('so-group-more-done')).textContent).toBe('✓ 3 landed · W1, W2, W3');
    expect(screen.getByTestId('so-group-more-ghost').textContent).toBe('3 waiting for upstream · W5, W6, W7');
    fireEvent.click(screen.getByTestId('so-group-fold'));
    expect(screen.queryByTestId('so-group-rail')).toBeNull();
    // folded: the plan's DAG (PlanGraph, V16), its edges, no layered labels
    const graph = await within(screen.getByTestId('so-group-layers')).findByTestId('so-plan-graph');
    expect(within(graph).getAllByTestId('so-plan-pkg')).toHaveLength(7);
    expect(within(graph).getAllByTestId('so-pg-edge').map((e) => `${e.dataset.u}>${e.dataset.v}`))
      .toEqual(['W3>W4', 'W4>W5', 'W4>W6', 'W4>W7']);
    expect(screen.queryAllByTestId('so-plan-layer')).toHaveLength(0);
    expect(screen.getByTestId('so-group-line-says').textContent).toBe('1 running · 3 wait for W4');
    cleanup();
    board(rows);                                                    // the fold is kept
    await waitFor(() => expect(screen.getByTestId('so-group').dataset.folded).toBe('true'));
  });
});

describe('a dropped package', () => {
  it('its line says it was discarded, with the reason the plan carries', async () => {
    plansFn.mockResolvedValue([plan('pl_00000001', [
      pkg('W1', { state: 'closed', stage: 'closed', dispatch_id: 'x1', dropped: true, dropped_why: 'the person said stop' }),
      pkg('W2', { dispatch_id: 'x2' })])]);
    board([run('x1', 'closed', { plan: 'pl_00000001', wp: 'W1', title: 'W1 · parser', why: 'discarded' }),
      run('x2', 'running', { plan: 'pl_00000001', wp: 'W2', title: 'W2 · docs' })]);
    const g = (await screen.findAllByTestId('so-group'))[0];
    const line = await within(g).findByTestId('so-group-line');
    expect(line.dataset.wp).toBe('W1');
    await waitFor(() => expect(line.textContent).toContain(`${i18n.t('swarmOut.review.closed.discarded')}: the person said stop`));
  });

  // a plan done by drops but open for another package: W1 discarded, W2 behind it never
  // went out, W3 still runs. Nothing about W1 or W2 is for anyone to decide.
  const W1 = pkg('W1', { state: 'closed', stage: 'closed', dispatch_id: 'x1', dropped: true, dropped_why: 'the person said stop' });
  const W2 = pkg('W2', { after: ['W1'], layer: 1, sent: false, state: 'upstream_closed', closed_upstream: ['W1'], dispatches: 0,
    seconds: null, dropped: true, dropped_why: 'upstream W1 dropped' });
  const W3 = pkg('W3', { dispatch_id: 'x3' });
  const dropRows = () => [run('x1', 'closed', { plan: 'pl_00000001', wp: 'W1', title: 'W1 · parser', why: 'discarded' }),
    run('x3', 'running', { plan: 'pl_00000001', wp: 'W3', title: 'W3 · docs' })];

  it('an upstream-dropped package that never went out is drawn ended, grey, with its reason, and asks nothing', async () => {
    plansFn.mockResolvedValue([plan('pl_00000001', [W1, W2, W3])]);
    board(dropRows());
    const g = (await screen.findAllByTestId('so-group'))[0];
    const ghost = await within(g).findByTestId('so-group-ghost');
    expect(ghost.dataset.wp).toBe('W2');
    expect(ghost.dataset.dropped).toBe('true');
    expect(ghost.textContent).toContain('upstream W1 discarded');
    expect(ghost.textContent).not.toContain('closed');
    expect(ghost.innerHTML).not.toContain('--color-status-error');
    // opened, it does not say it is still to go out
    fireEvent.click(ghost);
    const detail = within(g).getByTestId('so-group-ghost-detail');
    expect(detail.textContent).toContain('upstream W1 discarded');
    expect(detail.textContent).not.toContain(i18n.t('swarmOut.plan.notSent'));
    // the progress counts what can still end, the dropped ones apart
    expect(within(g).getByTestId('so-group-progress').textContent).toMatch(/^0\/1 done · 2 dropped/);
    const line = within(g).getByTestId('so-group-line');
    expect(line.dataset.dropped).toBe('true');
    expect(line.textContent).toContain('⊘');
    expect(line.innerHTML).not.toContain('--color-status-error');
    // the group's line has nothing to add: no "W1 closed", no "W2's upstream closed"
    expect(within(g).queryByTestId('so-group-line-says')).toBeNull();
  });

  it('groupLine names no dropped package; a closed one not dropped still is', () => {
    const live = dropRows()[1];
    const groupOf = (pk: DispatchPlanPackage[]) => boardPieces({ live: [live], recent: [dropRows()[0]], you: new Set(),
      all: dropRows(), plans: [plan('pl_00000001', pk)] }).running[0];
    const dropped = groupOf([W1, W2, W3]);
    expect(dropped.kind).toBe('group');
    expect(dropped.kind === 'group' && groupLine(dropped.group)).toEqual([]);
    const shut = { ...W1, dropped: false, dropped_why: null };
    const open2 = { ...W2, dropped: false, dropped_why: null };
    const closed = groupOf([shut, open2, W3]);
    expect(closed.kind === 'group' && groupLine(closed.group).map((p) => p.key)).toEqual(['upstreamClosed']);
    const closedSent = groupOf([shut, W3]);
    expect(closedSent.kind === 'group' && groupLine(closedSent.group).map((p) => p.key)).toEqual(['closed']);
    // the plan says dropped but the row says stopped (the plan is behind it): not dropped
    const stoppedRows = [run('x1', 'stopped', { plan: 'pl_00000001', wp: 'W1' }), live];
    const behind = boardPieces({ live: [live], recent: [stoppedRows[0]], you: new Set(), all: stoppedRows,
      plans: [plan('pl_00000001', [W1, W3])] }).running[0];
    expect(behind.kind === 'group' && [groupLine(behind.group).map((p) => p.key), behind.group.dropped]).toEqual([['closed'], 0]);
    // a later attempt after the discard that closed another way is not the discard
    const again = [run('x9', 'closed', { plan: 'pl_00000001', wp: 'W1', why: 'expired', sent_at: at(10) }), live];
    const later = boardPieces({ live: [live], recent: [again[0]], you: new Set(), all: again,
      plans: [plan('pl_00000001', [W1, W3])] }).running[0];
    expect(later.kind === 'group' && [groupLine(later.group).map((p) => p.key), later.group.dropped]).toEqual([['closed'], 0]);
    // the plan calls W2 not sent but its row closed: it went out, the row decides
    const went = [run('x2', 'closed', { plan: 'pl_00000001', wp: 'W2', why: 'expired' }), live];
    const ahead = boardPieces({ live: [live], recent: [went[0]], you: new Set(), all: went,
      plans: [plan('pl_00000001', [W1, W2, W3])] }).running[0];
    expect(ahead.kind === 'group' && groupLine(ahead.group).map((p) => p.key)).toEqual(['closed']);
  });

  it('the plan graph draws a dropped package neutral, its reason as the word, never on the person', () => {
    const t = i18n.t.bind(i18n);
    const rows = new Map(dropRows().map((r) => [r.dispatch_id, r]));
    const sent = nodeLook(t, W1, rows);
    expect(sent).toMatchObject({ dot: 'unknown', tone: null, you: false, glyph: '⊘',
      word: `${i18n.t('swarmOut.review.closed.discarded')}: the person said stop` });
    const ghost = nodeLook(t, W2, rows);
    expect(ghost).toMatchObject({ dot: 'hollow', tone: null, you: false, ghost: true, glyph: '⊘', word: 'upstream W1 discarded' });
    // an old "did not go out" of this call does not outrank the drop; "not sure" does
    expect(nodeLook(t, W2, rows, { wp: 'W2', maybeSent: false })).toMatchObject({ tone: null, glyph: '⊘' });
    expect(nodeLook(t, W2, rows, { wp: 'W2', maybeSent: true })).toMatchObject({ tone: 'attention', glyph: '?' });
    // a row that is not closed wins over a plan view that is behind it
    const ahead = new Map([['x1', run('x1', 'running', { plan: 'pl_00000001', wp: 'W1' })]]);
    expect(nodeLook(t, W1, ahead)).toMatchObject({ dot: 'busy' });
    // a closed one not dropped stays red, its downstream "upstream closed"
    expect(nodeLook(t, { ...W1, dropped: false }, rows)).toMatchObject({ dot: 'error', tone: 'error' });
    expect(nodeLook(t, { ...W2, dropped: false }, rows)).toMatchObject({ tone: 'error', glyph: '✕' });
    // the plan card's verdict does not call the dropped package a closed upstream
    expect(planVerdict(plan('pl_00000001', [W1, W2, W3]), rows)).toEqual({ kind: 'sent', dropped: ['W2'] });
    expect(i18n.t('swarmOut.plan.allSentDropped', { wps: 'W2' })).toBe('Every package left is out · W2 will not go out');
    expect(planVerdict(plan('pl_00000001', [W1, { ...W2, dropped: false }, W3]), rows).kind).toBe('closed');
  });

  it('three dropped packages not sent fold into one line that says they were dropped', async () => {
    const behind = ['W2', 'W4', 'W5'].map((w) => ({ ...W2, wp: w }));
    plansFn.mockResolvedValue([plan('pl_00000001', [W1, ...behind, W3])]);
    board(dropRows());
    expect((await screen.findByTestId('so-group-more-ghost')).textContent).toBe('3 dropped · W2, W4, W5');
  });
});
