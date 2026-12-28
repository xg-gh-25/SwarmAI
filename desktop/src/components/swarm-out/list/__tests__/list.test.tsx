/**
 * The shared list drawn (../TaskCard, ../DoneList, ../SessionRuns). Questions: is a way drawn for
 * every run that moves and for none that does not; does a click open the run, and on one not
 * sent its task; is the person's question under its run; does the brief card hide only what
 * stands still; does the Canvas list only this chat's runs; are ids never shown?
 */
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import type { SwarmOutRuns } from '../../../../services/swarmOut';
import { swarmOutService } from '../../../../services/swarmOut';
import i18n from '../../../../i18n';
import { TaskCard, TaskFrame } from '../TaskCard';
import { TaskList } from '../TaskCard';
import { SessionRuns } from '../SessionRuns';
import { taskOfPlan } from '../taskModel';
import { ghost, NOW, pkg, plan, run } from './testRuns';

vi.mock('../../../../services/swarmOut', () => {
  const never = () => new Promise(() => {});
  const svc: Record<string, unknown> = { plans: vi.fn(async () => []) };
  return { swarmOutService: new Proxy(svc, { get: (t, k: string) => (k in t ? t[k] : (t[k] = vi.fn(never))) }) };
});
vi.mock('../../RunOverlay', () => ({ RunOverlay: ({ id }: { id: string }) => <div data-testid="pop">{id}</div> }));

beforeAll(async () => { await i18n.changeLanguage('en'); });
afterEach(cleanup);

const PKGS = [pkg('W1', { state: 'done' }), pkg('W2'), pkg('W3'), pkg('W4'), ghost('W5', ['W2'])];
const RUNS = [run('W1', 'accepted'), run('W2', 'running'), run('W3', 'awaiting'), run('W4', 'running')];

function card(brief = false) {
  const onOpen = vi.fn();
  render(<TaskFrame><TaskCard task={taskOfPlan(plan(PKGS), RUNS, [], NOW)} brief={brief} now={NOW} onOpen={onOpen} onReload={() => {}} /></TaskFrame>);
  return onOpen;
}

describe('the shared list', () => {
  it('draws the way of every run that moves, and of no other', () => {
    card();
    const drawn = screen.getAllByTestId('rl-run').filter((e) => within(e).queryByTestId('rl-way')).map((e) => e.dataset.n);
    expect(drawn).toEqual(['2', '3', '4']);
  });

  it('says the steps and what they wait for, and shows no internal id', () => {
    card();
    expect(screen.getAllByTestId('rl-step-head').map((e) => e.textContent).join('|')).toBe(['Step 1 4 at the same time', 'Step 2 starts by itself once run 2 is finished'].join('|'));
    expect(document.body.textContent?.replace(/job W\d/g, '')).not.toMatch(/W\d|pl_1/);
  });

  it('a click opens the run; on one not sent, its task and acceptance', () => {
    const onOpen = card();
    fireEvent.click(screen.getByText('job W3'));
    expect(onOpen.mock.calls[0][0].dispatch_id).toBe('so_W3');
    expect(screen.queryByTestId('rl-task')).toBeNull();
    fireEvent.click(screen.getByText('job W5'));
    expect(screen.getByTestId('rl-task')).toHaveTextContent('do W5');
    expect(onOpen).toHaveBeenCalledTimes(1);
  });

  it('the brief card hides only what stands still, and shows it on demand', () => {
    card(true);
    const ns = () => screen.getAllByTestId('rl-run').map((e) => e.dataset.n);
    expect(ns()).toEqual(['2', '3', '4']);
    fireEvent.click(screen.getByTestId('rl-fold'));
    expect(ns()).toEqual(['1', '2', '3', '4', '5']);
  });
});

describe('what moved, said once', () => {
  const played: { key?: string; first: Keyframe }[] = [];
  const animate = Element.prototype.animate;
  beforeEach(() => {
    played.length = 0;
    Element.prototype.animate = function (this: HTMLElement, frames: Keyframe[]) {
      played.push({ key: this.closest<HTMLElement>('[data-k]')?.dataset.k, first: frames[0] });
      return { onfinish: null, oncancel: null } as unknown as Animation;
    } as typeof animate;
    Object.defineProperty(HTMLElement.prototype, 'offsetParent', { configurable: true, get: () => document.body });
  });
  afterEach(() => {
    Element.prototype.animate = animate;
    delete (HTMLElement.prototype as { offsetParent?: unknown }).offsetParent;
  });
  const list = (rows: typeof RUNS, settling = false) => (
    <TaskList task={taskOfPlan(plan(PKGS), rows, [], NOW)} settling={settling} now={NOW} onOpen={() => {}} onReload={() => {}} />);
  const merged = RUNS.map((r) => (r.wp === 'W3' ? run('W3', 'accepted') : r));

  it('a run that was merged flashes; an answer that says the same again does not', () => {
    const v = render(list(RUNS));
    v.rerender(list(RUNS));
    expect(played).toEqual([]);
    v.rerender(list(merged));
    expect(played.filter((p) => 'opacity' in p.first).map((p) => p.key)).toEqual(['W3']);
    played.length = 0;
    v.rerender(list(merged));
    expect(played).toEqual([]);
  });

  it('nothing is news while the plan is still being read', () => {
    const v = render(list(RUNS, true));
    v.rerender(list(merged, true));
    v.rerender(list(merged));
    expect(played).toEqual([]);
    expect(document.querySelector('[data-fresh]')).toBeNull();
  });
});

describe('Hive Runs in the Canvas', () => {
  const ask = { hive_id: 'h1', hive: 'elastic', session_id: 'hs-W2', request_id: 'q1', kind: 'question', phase: 'waiting', asked_at: null,
    questions: [{ question: 'Which colour?', header: 'Colour', options: [{ label: 'Blue' }, { label: 'Red' }], multiSelect: false }] };
  const answer = (over: Partial<SwarmOutRuns> = {}) => ({ runs: RUNS, asks: [], answered: [], errors: [], ...over }) as unknown as SwarmOutRuns;
  const show = (data: SwarmOutRuns | null, sid = 'S1', failed = false) => render(
    <SessionRuns sessionId={sid} data={data} failed={failed} reload={() => {}} now={NOW} onShowAll={() => {}} />);

  it('lists this chat\'s runs under their task and opens one in the pop-up', async () => {
    vi.mocked(swarmOutService.plans).mockResolvedValueOnce([plan(PKGS)]);
    show(answer({ runs: [...RUNS, run('W9', 'running', { dispatch_id: 'so_other', plan: null, title: 'not mine', owner_session: 'S2', dispatched_from: 'S2' })] }));
    await waitFor(() => expect(screen.getByText('The work')).toBeInTheDocument());
    expect(screen.queryByText('not mine')).toBeNull();
    fireEvent.click(screen.getByText('job W2'));
    expect(screen.getByTestId('pop')).toHaveTextContent('so_W2');
  });

  it('the person\'s question is under its run', () => {
    show(answer({ runs: [run('W2', 'needs_answer', { state: 'waiting', needs_person: true, plan: null })], asks: [ask] as never }));
    expect(within(screen.getByTestId('rl-run')).getByTestId('rl-asks')).toHaveTextContent('Which colour?');
  });

  it('a row is read as its number, name and state', () => {
    show(answer({ runs: [run('W2', 'running', { plan: null })] }));
    expect(screen.getByRole('button', { name: /^Run 1 job W2 .*Running/ })).toBeInTheDocument();
  });

  it('what ended without a result says how, not only that it ended', () => {
    show(answer({ runs: [run('W2', 'closed', { plan: null, why: 'expired', result: { ended_at: new Date(NOW - 600_000).toISOString() } as never })] }));
    expect(screen.getByTestId('rl-done')).toHaveTextContent('Expired');
  });

  it('says when nothing runs, when it is loading and when it cannot be read', () => {
    show(answer({ runs: [] }));
    expect(screen.getByTestId('so-session-none')).toBeInTheDocument();
    cleanup();
    show(null);
    expect(screen.getByRole('status')).toBeInTheDocument();
    expect(screen.queryByTestId('so-session-none')).toBeNull();
    cleanup();
    show(null, 'S1', true);
    expect(screen.getByRole('button', { name: /try again/i })).toBeInTheDocument();
  });
});
