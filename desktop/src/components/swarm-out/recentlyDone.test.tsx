/**
 * Recently done is one list of pieces of work, the latest to end first (design
 * docs/design/2026-11-30-runs-grouped-by-plan.md §4.3; runGroups ``done``), drawn by day
 * with a day's accepted pieces folded into one line (calmBoard.test.tsx asks about the
 * days themselves).
 *
 * Questions:
 *  - does boardPieces mix done plans and loose runs in one list by end time (a plan's end
 *    the latest of its runs', or when it was written when none is on the board), each
 *    counted once?
 *  - is a done plan of one package drawn as its run's done row (which opens the big card),
 *    and as a line with its end when that row is not on the board?
 *  - is a done plan of two packages or more one row "✓ <plan> · N runs · <end>" that opens
 *    in place to its packages' lines, each opening its big card?
 *  - does the count read "1 run" (an _one form, in zh too)?
 *  - does a discarded run's done row say Discarded and never "Ended: completed"?
 */
import { describe, it, expect, vi, beforeAll, beforeEach, afterEach } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import type { DispatchPlanPackage, DispatchPlanView, SwarmOutRun, SwarmOutRuns } from '../../services/swarmOut';
import { swarmOutService } from '../../services/swarmOut';
import i18n from '../../i18n';
import { DoneRow, RunBoard } from './RunBoard';
import { DonePlanRow } from './RunGroup';
import { boardPieces } from './runGroups';
import { boardParts } from './runReview';
import { _resetSharedPolls } from './runsPoll';
import { isDiscarded } from './stage';
import en from '../../i18n/locales/en.json';
import zh from '../../i18n/locales/zh.json';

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

const NOW = Date.parse('2026-12-01T12:00:00Z');
const at = (min: number) => new Date(NOW - min * 60_000).toISOString();

/** A run that is done, ended *ended* minutes ago. */
function done(id: string, ended: number, over: Partial<SwarmOutRun> = {}): SwarmOutRun {
  return {
    dispatch_id: id, hive_id: 'h1', hive: 'explorer', session_id: `hs-${id}`, title: `task ${id}`,
    origin: 'swarm-out', sent_at: at(ended + 30), state: 'stopped', state_reason: 'idle',
    project_agent: { brain: 'SwarmAI', mode: 'code-change', revision: 'r1', profile: 'full', acceptance: 'tests', returns: 'commits' },
    result: null, stage: 'accepted', actions: [{ key: 'open_session', primary: false, variant: 'read_only' }], why: null,
    settle: { code: 'none', why_not: [], settled: { at: at(ended), outcome: 'passed', released: true } },
    end: { reason: 'completed', at: at(ended) },
    dispatched_from: 'S1', owner_session: 'S1', needs_person: null, live_stage: null, live_now: null,
    ...over,
  } as SwarmOutRun;
}
function pkg(wp: string, over: Partial<DispatchPlanPackage> = {}): DispatchPlanPackage {
  return { wp, title: `${wp} work`, after: [], layer: 0, dispatches: 1, sent: true, state: 'done', seconds: 600, ...over };
}
function plan(id: string, packages: DispatchPlanPackage[], over: Partial<DispatchPlanView> = {}): DispatchPlanView {
  return { kind: 'plan', plan: id, title: `Plan ${id}`, owner: 'S1', packages, layers: [packages.map((p) => p.wp)],
    ready: [], done: true, longest: { chain: [], seconds: 600 }, notes: [], text: '', ...over };
}
const data = (runs: SwarmOutRun[]): SwarmOutRuns => ({ runs, asks: [], answered: [], errors: [] }) as SwarmOutRuns;
const board = (runs: SwarmOutRun[]) =>
  render(<RunBoard scope="session" sessionId="S1" source={{ data: data(runs), failed: false, reload: () => undefined }} now={NOW} />);
const pieces = (rows: SwarmOutRun[], plans: DispatchPlanView[]) =>
  boardPieces({ ...boardParts(rows, [], NOW), all: rows, plans });

describe('one list, the latest to end first', () => {
  it('mixes done plans and loose runs by end time, each piece once', () => {
    const rows = [
      done('l1', 10),                                                                   // loose
      done('l2', 30),                                                                   // loose
      done('p1a', 20, { plan: 'pl_00000001', wp: 'W1', title: 'W1 · design' }),        // a one-package plan
      done('p2a', 50, { plan: 'pl_00000002', wp: 'W1', title: 'W1 · ledger' }),        // a two-package plan,
      done('p2b', 5, { plan: 'pl_00000002', wp: 'W2', title: 'W2 · CI reader' }),      // its last end the newest
    ];
    const docs = [plan('pl_00000001', [pkg('W1', { dispatch_id: 'p1a' })]),
      plan('pl_00000002', [pkg('W1', { dispatch_id: 'p2a' }), pkg('W2', { dispatch_id: 'p2b' })]),
      // done, none of its runs on the board: ended when it was last written
      plan('pl_00000003', [pkg('W1', { dispatch_id: 'gone1' }), pkg('W2', { dispatch_id: 'gone2' })], { updated_at: at(25) })];
    const p = pieces(rows, docs);
    expect(p.done.map((x) => [x.kind, x.key])).toEqual([
      ['plan', 'plan:pl_00000002'], ['run', 'l1'], ['run', 'plan:pl_00000001'], ['plan', 'plan:pl_00000003'], ['run', 'l2']]);
    expect(p.done[0].endAt).toBe(Date.parse(at(5)));
    expect(p.counts.recent).toBe(5);
    expect(p.recent.map((r) => r.dispatch_id)).toEqual(['l1', 'p1a', 'l2']);        // the rows, in the list's order
  });

  it('draws the list in that order, one row each', async () => {
    plansFn.mockResolvedValue([plan('pl_00000002', [pkg('W1', { dispatch_id: 'p2a' }), pkg('W2', { dispatch_id: 'p2b' })])]);
    board([done('l1', 10), done('p2a', 50, { plan: 'pl_00000002', wp: 'W1' }), done('p2b', 5, { plan: 'pl_00000002', wp: 'W2' })]);
    await waitFor(() => expect(screen.getByTestId('so-recent-count').textContent).toBe('2'));
    fireEvent.click(screen.getByTestId('so-done-accepted'));            // both accepted, folded
    const rows = screen.getByTestId('so-done-accepted-rows');
    const order = [...rows.children].map((c) => (c as HTMLElement).dataset.plan ?? (c as HTMLElement).dataset.title);
    expect(order).toEqual(['pl_00000002', 'task l1']);
  });
});

describe('a done plan of one package', () => {
  it('is its run\'s done row, and the row opens the big card', async () => {
    plansFn.mockResolvedValue([plan('pl_00000001', [pkg('W1', { dispatch_id: 'd1' })])]);
    board([done('d1', 20, { plan: 'pl_00000001', wp: 'W1', title: 'W1 · design', hive: 'explorer' })]);
    await waitFor(() => expect(plansFn).toHaveBeenCalled());
    fireEvent.click(await screen.findByTestId('so-done-accepted'));
    const [row] = screen.getAllByTestId('so-done-line');
    expect(row.dataset.title).toBe('W1 · design');
    expect(row.textContent).toContain('design');
    expect(row.textContent).not.toContain('W1');                     // the package id is not repeated
    expect(screen.queryByTestId('so-plan-done-row')).toBeNull();
    fireEvent.click(row);
    expect((await screen.findByTestId('swarm-out-review-title')).textContent).toContain('design');
  });

  it('is a line with its end when its run is not on the board', async () => {
    plansFn.mockResolvedValue([plan('pl_00000001', [pkg('W1', { dispatch_id: 'gone', done_at: at(120) })], { updated_at: at(120) })]);
    board([]);
    fireEvent.click(await screen.findByTestId('so-done-accepted'));
    const [line] = screen.getAllByTestId('so-done-line');
    expect(line.dataset.title).toBe('W1 work');
    const end = new Date(Date.parse(at(120)));
    expect(line.textContent).toContain(`${String(end.getHours()).padStart(2, '0')}:${String(end.getMinutes()).padStart(2, '0')}`);   // when it ended
    expect(line.getAttribute('role')).toBeNull();                                   // no run here to open
  });
});

describe('a done plan of two packages or more', () => {
  it('is one row that opens in place to its packages, each opening its big card', async () => {
    plansFn.mockResolvedValue([plan('pl_00000002', [pkg('W1', { dispatch_id: 'p2a' }), pkg('W2', { dispatch_id: 'p2b' })],
      { title: 'Ship loop' })]);
    board([done('p2a', 50, { plan: 'pl_00000002', wp: 'W1', title: 'W1 · ledger' }),
      done('p2b', 5, { plan: 'pl_00000002', wp: 'W2', title: 'W2 · CI reader' })]);
    await waitFor(() => expect(plansFn).toHaveBeenCalled());
    fireEvent.click(await screen.findByTestId('so-done-accepted'));
    const row = await screen.findByTestId('so-plan-done-row');
    expect(within(row).getByTestId('so-plan-done-text').textContent).toBe('Ship loop · 2 runs');
    expect(within(row).getByTestId('so-plan-done-end').textContent).toBe(`· ${new Date(Date.parse(at(5))).getHours().toString().padStart(2, '0')}:${new Date(Date.parse(at(5))).getMinutes().toString().padStart(2, '0')}`);
    expect(row.textContent?.startsWith('✓')).toBe(true);
    expect(row.getAttribute('aria-expanded')).toBe('false');
    expect(screen.queryAllByTestId('so-group-line')).toHaveLength(0);
    expect(screen.queryAllByTestId('so-done-line')).toHaveLength(0);                 // its runs are not rows of their own
    fireEvent.click(row);
    const lines = screen.getAllByTestId('so-group-line');
    expect(lines.map((l) => l.dataset.wp)).toEqual(['W1', 'W2']);
    expect(lines.map((l) => l.dataset.mark)).toEqual(['ok', 'ok']);
    expect(row.getAttribute('aria-expanded')).toBe('true');
    fireEvent.click(lines[1]);
    expect((await screen.findByTestId('swarm-out-review-title')).textContent).toContain('CI reader');
  });

  it('keeps each plan\'s open state on its own, and closes again', async () => {
    plansFn.mockResolvedValue([
      plan('pl_00000002', [pkg('W1', { dispatch_id: 'a1' }), pkg('W2', { dispatch_id: 'a2' })]),
      plan('pl_00000003', [pkg('W1', { dispatch_id: 'b1' }), pkg('W2', { dispatch_id: 'b2' })])]);
    board([done('a1', 10, { plan: 'pl_00000002', wp: 'W1' }), done('a2', 10, { plan: 'pl_00000002', wp: 'W2' }),
      done('b1', 40, { plan: 'pl_00000003', wp: 'W1' }), done('b2', 40, { plan: 'pl_00000003', wp: 'W2' })]);
    await waitFor(() => expect(screen.getByTestId('so-recent-count').textContent).toBe('2'));
    fireEvent.click(screen.getByTestId('so-done-accepted'));
    await waitFor(() => expect(screen.getAllByTestId('so-plan-done-row')).toHaveLength(2));
    const [first, second] = screen.getAllByTestId('so-plan-done-row');
    fireEvent.click(second);
    expect(screen.getAllByTestId('so-group-line')).toHaveLength(2);
    expect(first.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(second);
    expect(screen.queryAllByTestId('so-group-line')).toHaveLength(0);
  });
});

describe('the count', () => {
  it('reads "1 run" and "2 runs", with an _one form in both locales', () => {
    const one = plan('pl_00000001', [pkg('W1')], { title: 'Design' });
    render(<DonePlanRow plan={one} lines={[]} endAt={0} now={NOW} open={false} onToggle={() => undefined} onOpenRun={() => undefined} />);
    expect(screen.getByTestId('so-plan-done-text').textContent).toBe('Design · 1 run');
    expect(i18n.t('swarmOut.plan.doneLine', { title: 'T', count: 2 })).toBe('T · 2 runs');
    const keys = (o: Record<string, unknown>) => Object.keys((o.swarmOut as { plan: Record<string, string> }).plan);
    for (const loc of [en, zh] as Record<string, unknown>[]) {
      expect(keys(loc)).toEqual(expect.arrayContaining(['doneLine_one', 'doneLine_other']));
      expect(keys(loc)).not.toContain('doneLine');
    }
  });
});

describe('a discarded run', () => {
  it('says Discarded and never "Ended: completed" on its done row', () => {
    const r = done('x1', 10, { stage: 'closed', why: 'discarded',
      settle: { code: 'none', why_not: [], settled: { at: at(10), outcome: 'abandoned', released: true } } });
    expect(isDiscarded(r)).toBe(true);
    render(<DoneRow r={r} fleet={null} now={NOW} compact={false} onOpen={() => undefined} />);
    const row = screen.getByTestId('so-done-row');
    expect(row.textContent).toContain('Discarded');
    expect(row.textContent).not.toMatch(/completed/i);
    expect(screen.queryByTestId('so-done-end')).toBeNull();
  });

  it('only a discarded run loses its end line: an expired one keeps it', () => {
    const r = done('x2', 10, { stage: 'closed', why: 'expired' });
    expect(isDiscarded(r)).toBe(false);
    render(<DoneRow r={r} fleet={null} now={NOW} compact={false} onOpen={() => undefined} />);
    expect(screen.getByTestId('so-done-end').textContent).toMatch(/completed/i);
  });
});
