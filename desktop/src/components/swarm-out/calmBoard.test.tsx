/**
 * The calm run view (task "Swarm Out run view: calm redesign"): what Running counts,
 * titles, Recently done by day, the running card, the idle hero, the header's places and
 * the two outcome words.
 *
 * Questions:
 *  - does Running hold only pieces with a live run: a plan whose packages all ended is
 *    done (finished or not), a plan with only unsent packages is one folded muted line,
 *    and the head count, the verdict and ``counts`` agree (12 pieces / 1 live -> 1)?
 *  - is a one-package plan drawn as its run's card, never in a group frame?
 *  - does the title helper strip a leading ``taskei#<uuid> `` and nothing else?
 *  - are Recently done's pieces grouped by the local day they ended, discarded ones a row
 *    each with their reason, accepted ones folded into one line with their count, a
 *    package sent again one row with ×N?
 *  - does a running card say what is happening once, with no "agent holds it" pill, and
 *    is it amber only when it waits on the person?
 *  - does the idle hero show when nothing runs, one cell per place in its tone and the
 *    72-hour numbers from Recently done's data, and give way when a run appears?
 *  - does the header show one summary when every place is ready, and a blocked place as
 *    its own pill before a summary of the rest?
 *  - does no run-outcome label in zh.json still read 已通过 or 已关闭?
 *  - (review round 1) does each run and plan land in exactly one place: a plan on the
 *    folded line keeps its ended runs in Recently done, a package sent with no run here
 *    keeps its plan out of Recently done, a package whose upstream closed or a finished
 *    plan never holds a plan on the folded line, a row-less plan counts only in its 72
 *    hours, a live attempt is never hidden behind a newer one; does the sentence name who
 *    has a run for every chip; does the header's list close on Escape?
 *  - (review round 2) does a stopped run's package, still "sent" in its plan, keep the
 *    plan out of the folded line after its window; are two live attempts both shown?
 *  - (the person's correction: the card says what the task is, at a glance) does a running
 *    card show its whole title with no clamp, its brief once under it, and one meta line
 *    Brain · where · elapsed, with no mode, no profile, no carrier chip a name already
 *    says, no package chip outside a group and no end line?
 *  - (dropped packages) is a package its agent discarded, and one behind it, drawn muted
 *    as discarded with its reason on the rail, in the plan's graph and in the group line,
 *    never red and never "for the agent to handle"?
 */
import { describe, it, expect, vi, beforeAll, beforeEach, afterEach } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import type { DispatchPlanPackage, DispatchPlanView, SwarmOutFleet, SwarmOutFleetHive, SwarmOutRun, SwarmOutRuns } from '../../services/swarmOut';
import { swarmOutService } from '../../services/swarmOut';
import i18n from '../../i18n';
import zh from '../../i18n/locales/zh.json';
import en from '../../i18n/locales/en.json';
import { RunBoard } from './RunBoard';
import { FleetPills } from './FleetPills';
import { boardPieces, doneDays, groupLine, type RunGroup } from './runGroups';
import { planVerdict } from './PlanView';
import { boardParts } from './runReview';
import { _resetSharedPolls } from './runsPoll';
import { displayTitle } from './title';
import { nowSentence } from './runNow';
import { PlanGraph } from './PlanGraph';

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

// local noon, so "today" and "yesterday" are the machine's own calendar days
const NOW = new Date(2026, 11, 24, 12, 0, 0).getTime();
const at = (min: number) => new Date(NOW - min * 60_000).toISOString();
const UUID = '0f8fad5b-d9cb-469f-a165-70867728950e';

function run(id: string, stage: NonNullable<SwarmOutRun['stage']>, over: Partial<SwarmOutRun> = {}): SwarmOutRun {
  const ended = stage === 'accepted' || stage === 'closed';
  return {
    dispatch_id: id, hive_id: 'h1', hive: 'explorer', session_id: `hs-${id}`, title: `task ${id}`,
    origin: 'swarm-out', sent_at: at(60),
    state: stage === 'running' ? 'running' : stage === 'needs_answer' ? 'waiting' : 'stopped', state_reason: 'idle',
    project_agent: { brain: 'SwarmAI', mode: 'code-change', revision: 'r1', profile: 'full', acceptance: 'tests', returns: 'commits' },
    result: null, stage, actions: stage === 'running' ? [{ key: 'stop', primary: true }] : [], why: null,
    settle: { code: 'none', why_not: ended ? [] : ['verdict'], settled: ended ? { at: at(30), outcome: 'passed', released: true } : null },
    dispatched_from: 'S1', owner_session: 'S1', needs_person: ended ? null : false,
    live_stage: stage === 'running' ? { run_id: `run_${id}`, stage: 'build', stages: ['plan', 'build', 'review', 'test', 'deliver'], at: null } : null,
    live_now: stage === 'running' ? { text: null, tool: 'Edit', object: 'backend/x.py', checked_at: at(1) } : null,
    ...over,
  } as SwarmOutRun;
}
/** A run that ended *min* minutes ago. */
const ended = (id: string, stage: 'accepted' | 'closed', min: number, over: Partial<SwarmOutRun> = {}) => run(id, stage, {
  sent_at: at(min + 40), end: { reason: 'completed', at: at(min) },
  result: { ended_at: at(min), active_s: 25 * 60 } as never,
  settle: { code: 'none', why_not: [], settled: { at: at(min), outcome: stage === 'accepted' ? 'passed' : 'abandoned', released: true } },
  ...over,
});
function pkg(wp: string, over: Partial<DispatchPlanPackage> = {}): DispatchPlanPackage {
  return { wp, title: `${wp} work`, after: [], layer: 0, dispatches: 1, sent: true, state: 'sent', seconds: 600, ...over };
}
function plan(id: string, packages: DispatchPlanPackage[], over: Partial<DispatchPlanView> = {}): DispatchPlanView {
  return { kind: 'plan', plan: id, title: `Plan ${id}`, owner: 'S1', packages, layers: [packages.map((p) => p.wp)], ready: [],
    done: false, longest: { chain: [], seconds: 600 }, notes: [], text: '', updated_at: at(3 * 24 * 60 - 120), ...over };
}
const unsentPkg = (wp: string) => pkg(wp, { sent: false, state: 'ready', dispatches: 0, seconds: null });
const data = (runs: SwarmOutRun[]): SwarmOutRuns => ({ runs, asks: [], answered: [], errors: [] }) as SwarmOutRuns;
const source = (runs: SwarmOutRun[]) => ({ data: data(runs), failed: false, reload: () => undefined });
const pieces = (rows: SwarmOutRun[], plans: DispatchPlanView[] | null) =>
  boardPieces({ ...boardParts(rows, [], NOW), all: rows, plans, now: NOW });
const fh = (name: string, over: Partial<SwarmOutFleetHive> = {}): SwarmOutFleetHive => ({
  name, status: 'running', region: 'us-east-1', version: '2.7.0', instance_type: null, reachable: true,
  streaming: 0, saturated: false, memory_percent: 10, carrier: 'ec2', cert_valid_until: null, blocked: null, ...over });
const FLEET: SwarmOutFleet = { running: 2, hives: [fh('hive-11d9', { alias: 'EC2' }), fh('dev-dsk-a', { carrier: 'ssh', alias: 'CloudDesk-1' }),
  fh('elastic', { carrier: 'agentcore', status: 'ready' })] };

/** The case measured on the person's machine: one live run, eleven plans with nothing live. */
function twelve(): { rows: SwarmOutRun[]; plans: DispatchPlanView[] } {
  const rows: SwarmOutRun[] = [run('live', 'running', { sent_at: at(101) })];
  const plans: DispatchPlanView[] = [];
  for (let i = 0; i < 6; i += 1) {                       // every package ended, the plan never finished
    const id = `pl_ended0${i}`;
    rows.push(ended(`e${i}`, 'closed', 60 + i, { plan: id, wp: 'W1', why: 'discarded' }));
    plans.push(plan(id, [pkg('W1', { state: 'closed', dispatch_id: `e${i}` })]));
  }
  for (let i = 0; i < 5; i += 1) plans.push(plan(`pl_unsent0${i}`, [unsentPkg('W1'), unsentPkg('W2')]));
  return { rows, plans };
}

describe('what counts as running', () => {
  it('a plan whose packages all ended and was not finished is done, not running', () => {
    const rows = [ended('a', 'accepted', 20, { plan: 'pl_00000001', wp: 'W1' }),
      ended('b', 'closed', 10, { plan: 'pl_00000001', wp: 'W2', why: 'discarded' })];
    const p = pieces(rows, [plan('pl_00000001', [pkg('W1', { state: 'done', dispatch_id: 'a' }), pkg('W2', { state: 'closed', dispatch_id: 'b' })])]);
    expect(p.running).toHaveLength(0);
    expect(p.done.map((x) => [x.kind, x.key])).toEqual([['plan', 'plan:pl_00000001']]);
    expect(p.unsent).toHaveLength(0);
    expect(p.counts.running).toBe(0);
  });

  it('a plan with only unsent packages and no live run is on the folded line, not running', () => {
    const p = pieces([], [plan('pl_00000002', [unsentPkg('W1'), unsentPkg('W2')])]);
    expect(p.running).toHaveLength(0);
    expect(p.done).toHaveLength(0);
    expect(p.unsent.map((u) => [u.plan.plan, u.wps])).toEqual([['pl_00000002', ['W1', 'W2']]]);
  });

  it('12 pieces with one live run: Running 1, and the head and the verdict agree', async () => {
    const { rows, plans } = twelve();
    expect(pieces(rows, plans).counts).toMatchObject({ running: 1, you: 0, follows: 1, others: 0 });
    plansFn.mockResolvedValue(plans);
    render(<RunBoard source={source(rows)} now={NOW} fleet={FLEET} />);
    const line = await screen.findByTestId('so-unsent');
    expect(screen.getByTestId('so-running-count').textContent).toBe('1');
    expect(screen.getByTestId('so-session-verdict').dataset.follows).toBe('1');
    expect(screen.getAllByTestId('so-run-card')).toHaveLength(1);
    expect(screen.queryAllByTestId('so-group')).toHaveLength(0);
    // the plans never sent: one muted line, opened in place, nothing amber
    expect(within(line).getByTestId('so-unsent-toggle').textContent).toContain('5 plans have packages never sent; their dispatching agent handles them');
    expect(line.outerHTML).not.toMatch(/status-warning/);
    fireEvent.click(within(line).getByTestId('so-unsent-toggle'));
    const plansShown = within(line).getAllByTestId('so-unsent-line');
    expect(plansShown).toHaveLength(5);
    expect(plansShown[0].textContent).toContain('W1, W2');
    // the six ended plans are in Recently done
    expect(screen.getByTestId('so-recent-count').textContent).toBe('6');
  });

  it('a one-package plan is its run\'s card, never a group frame', () => {
    const rows = [run('o1', 'running', { plan: 'pl_00000003', wp: 'W1', title: 'W1 · parser' })];
    const p = pieces(rows, null);
    expect(p.running.map((x) => x.kind)).toEqual(['loose']);
    render(<RunBoard scope="session" sessionId="S1" source={source(rows)} now={NOW} />);
    expect(screen.queryByTestId('so-group')).toBeNull();
    expect(screen.getByTestId('so-run-title').textContent).toBe('parser');
    // the big card still knows its plan and package
    expect(p.places.get('o1')).toEqual({ plan: 'pl_00000003', wp: 'W1' });
  });
});

describe('the title helper', () => {
  it('strips a leading taskei#<uuid> token and the space after it, nothing else', () => {
    expect(displayTitle(`taskei#${UUID} Fix the login`)).toBe('Fix the login');
    expect(displayTitle('Fix the login')).toBe('Fix the login');
    expect(displayTitle(`Fix taskei#${UUID} later`)).toBe(`Fix taskei#${UUID} later`);
    expect(displayTitle('taskei#1234 Fix')).toBe('taskei#1234 Fix');
    expect(displayTitle(`taskei#${UUID}Fix`)).toBe(`taskei#${UUID}Fix`);
    expect(displayTitle(`taskei#${UUID}`)).toBe(`taskei#${UUID}`);
    expect(displayTitle(`taskei#${UUID}  two spaces`)).toBe(' two spaces');
  });

  it('is applied on the card, in Recently done, and the full title stays on hover', () => {
    const title = `taskei#${UUID} Ship the parser`;
    render(<RunBoard scope="session" sessionId="S1" source={source([run('t1', 'running', { title }), ended('t2', 'closed', 10, { title, why: 'expired' })])} now={NOW} />);
    const button = screen.getByTestId('so-run-title');
    expect(button.textContent).toBe('Ship the parser');
    expect(button.getAttribute('title')).toBe(title);
    const row = screen.getByTestId('so-done-line');
    expect(row.textContent).not.toContain('taskei#');
    expect(row.dataset.title).toBe(title);
  });
});

describe('Recently done, grouped by day', () => {
  const today = new Date(NOW); today.setHours(0, 0, 0, 0);
  const minsAgo = (d: Date) => Math.round((NOW - d.getTime()) / 60000);
  const local = (daysBack: number, h: number, m = 0) => { const d = new Date(today); d.setDate(d.getDate() - daysBack); d.setHours(h, m); return minsAgo(d); };
  const rows = [
    ended('a1', 'accepted', local(0, 10)), ended('a2', 'accepted', local(0, 9)),
    ended('d1', 'closed', local(0, 8), { why: 'reverted', title: 'Revert me' }),
    // no result: the big card these open reads only the row
    ended('r1', 'closed', local(0, 7), { why: 'discarded', title: 'Same task', result: null }),
    ended('r2', 'closed', local(0, 6), { why: 'discarded', title: 'Same task', result: null }),
    ended('y1', 'accepted', local(1, 23, 30)),
    ended('o1', 'closed', local(2, 1), { why: 'expired' }),
  ];

  it('lands each piece on its local day, counts it, merges a package sent again', () => {
    const days = doneDays(pieces(rows, null).done, NOW);
    expect(days.map((d) => d.day)).toEqual([0, 1, 2].map((b) => { const d = new Date(today); d.setDate(d.getDate() - b); return d.getTime(); }));
    const [t0, t1, t2] = days;
    expect([t0.n, t0.accepted, t0.discarded]).toEqual([5, 2, 3]);
    expect(t0.off.map((x) => [x.title, x.count])).toEqual([['Revert me', 1], ['Same task', 2]]);
    expect(t0.off[1].run?.dispatch_id).toBe('r1');                   // the latest of the two
    expect(t0.ok.map((x) => x.title)).toEqual(['task a1', 'task a2']);
    expect([t1.accepted, t1.discarded, t2.accepted, t2.discarded]).toEqual([1, 0, 0, 1]);
  });

  it('draws a day head, discarded rows with their reason, and the accepted folded', () => {
    render(<RunBoard scope="session" sessionId="S1" source={source(rows)} now={NOW} />);
    const days = screen.getAllByTestId('so-done-day');
    expect(days).toHaveLength(3);
    const head = within(days[0]).getByTestId('so-done-day-head');
    expect(head.textContent).toContain('Today');
    expect(head.textContent).toContain('5 done · 2 accepted · 3 discarded');
    expect(within(days[1]).getByTestId('so-done-day-head').textContent).toContain('Yesterday');
    const off = within(days[0]).getAllByTestId('so-done-line').filter((r) => r.dataset.outcome === 'off');
    expect(off.map((r) => r.textContent)).toEqual([expect.stringContaining('Revert me · Reverted'), expect.stringContaining('Same task ×2 · Discarded')]);
    // the accepted ones: one line, opened in place
    const fold = within(days[0]).getByTestId('so-done-accepted');
    expect(fold.textContent).toContain('2 accepted');
    expect(fold.getAttribute('aria-expanded')).toBe('false');
    expect(within(days[0]).queryAllByTestId('so-done-line').filter((r) => r.dataset.outcome === 'ok')).toHaveLength(0);
    fireEvent.click(fold);
    const ok = within(days[0]).getAllByTestId('so-done-line').filter((r) => r.dataset.outcome === 'ok');
    expect(ok.map((r) => r.dataset.title)).toEqual(['task a1', 'task a2']);
    expect(ok[0].textContent).toContain('25 min');
    // a merged row opens the latest one's big card
    fireEvent.click(off[1]);
    return screen.findByTestId('swarm-out-review-overlay').then((o) => expect(o.textContent).toContain('Same task'));
  });
});

describe('the running card', () => {
  it('says what happens now once, with no "agent holds it" pill, and is never amber for the agent', () => {
    const back = run('j1', 'awaiting', {
      sent_at: at(100), needs_person: false, funnel: { current: 'land', gates: [{ key: 'review', state: 'done', by: 'agent' }, { key: 'land', state: 'now', by: null }] } as never,
      result: { ended_at: at(9), final_at: at(9), active_s: 91 * 60, turns: 1 } as never, end: { reason: 'completed', at: at(9) },
    });
    render(<RunBoard scope="session" sessionId="S1" source={source([back])} now={NOW} />);
    const card = screen.getByTestId('so-run-card');
    expect(card.dataset.kind).toBe('judge');
    const now = within(card).getAllByTestId('so-now-line');
    expect(now).toHaveLength(1);
    expect(now[0].textContent).toBe('The Hive worked 91 min and handed it back · Landing (9 min)');
    expect(card.textContent).not.toMatch(/Agent on it|agent on it|waiting on agent|Not settled yet|Ended: completed/);
    expect(within(card).queryAllByTestId('so-station-sub')).toHaveLength(0);
    expect(card.outerHTML).not.toMatch(/status-warning/);
    expect(within(card).getByTestId('so-when').textContent).toBe('1 h 40 min so far');
    expect(within(card).getByTestId('so-when').getAttribute('title')).toMatch(/^since \d\d:\d\d · 1 h 40 min$/);
  });

  it('a running one names its stage and its tool line', () => {
    render(<RunBoard scope="session" sessionId="S1" source={source([run('r1', 'running')])} now={NOW} />);
    const now = screen.getByTestId('so-now-line');
    expect(now.textContent).toBe('On the Hive · BUILD 2/5 · editing x.py');
    expect(now.title).toContain('Edit backend/x.py');       // the raw call on hover
    expect(screen.getByTestId('so-run-card').outerHTML).not.toMatch(/status-warning/);
  });

  it('is amber when, and only when, it waits on the person', () => {
    const you = run('y1', 'awaiting', { needs_person: true, actions: [{ key: 'accept', primary: true, variant: 'verdict' }] });
    render(<RunBoard scope="session" sessionId="S1" source={source([you])} now={NOW} />);
    const card = screen.getByTestId('so-run-card');
    expect(card.className).toContain('so-card--you');
    expect(card.outerHTML).toMatch(/status-warning/);
    expect(within(card).getByTestId('so-you-pill')).toBeTruthy();
  });
});

describe('the idle hero', () => {
  const doneRows = [ended('a1', 'accepted', 30, { title: 'Accepted one with a long title here' }), ended('a2', 'accepted', 90),
    ended('d1', 'closed', 60, { why: 'discarded' })];

  it('shows when nothing runs: one cell per place in its tone, and the 72-hour numbers', () => {
    const fleet: SwarmOutFleet = { running: 1, hives: [...FLEET.hives.slice(0, 2), fh('busy-one', { saturated: true }), FLEET.hives[2]] };
    const { rerender } = render(<RunBoard source={source(doneRows)} now={NOW} fleet={fleet} />);
    const hero = screen.getByTestId('so-idle-hero');
    expect(screen.queryByTestId('so-session-verdict')).toBeNull();
    expect(screen.queryByTestId('so-running-empty')).toBeNull();
    const cells = within(hero).getAllByTestId('so-hex');
    expect(cells.map((c) => [c.dataset.name, c.dataset.tone])).toEqual([['EC2', 'ok'], ['CloudDesk-1', 'ok'], ['busy-one', 'attention'], ['Elastic Workers', 'ok']]);
    expect(within(hero).getByTestId('so-idle-places').textContent).toContain('busy-one');
    expect(within(hero).getByTestId('so-idle-accepted').textContent).toBe('2');
    expect(within(hero).getByTestId('so-idle-discarded').textContent).toBe('1');
    const last = new Date(Date.parse(at(30)));
    expect(within(hero).getByTestId('so-idle-last').textContent).toBe(`${String(last.getHours()).padStart(2, '0')}:${String(last.getMinutes()).padStart(2, '0')}`);
    expect(hero.textContent).toContain('Accepted one with');
    // as soon as a piece runs, the hero gives way
    rerender(<RunBoard source={source([...doneRows, run('r1', 'running')])} now={NOW} fleet={fleet} />);
    expect(screen.queryByTestId('so-idle-hero')).toBeNull();
    expect(screen.getByTestId('so-run-card')).toBeTruthy();
  });

  it('says all places are free, and shows six cells and +N past six', () => {
    const many: SwarmOutFleet = { running: 8, hives: Array.from({ length: 8 }, (_x, i) => fh(`h${i}`)) };
    render(<RunBoard source={source([])} now={NOW} fleet={many} />);
    expect(screen.getAllByTestId('so-hex')).toHaveLength(6);
    expect(screen.getByTestId('so-hex-more').textContent).toBe('+2');
    expect(screen.getByTestId('so-idle-places').textContent).toBe('All 8 places free, ready to take a task');
  });
});

describe('the header\'s places', () => {
  it('every place ready: one summary with N dots', () => {
    render(<FleetPills fleet={FLEET} failed={false} />);
    expect(screen.queryAllByTestId('so-fleet-pill')).toHaveLength(0);
    const sum = screen.getByTestId('so-fleet-summary');
    expect(sum.textContent).toContain('3 places ready');
    expect(within(sum).getAllByTestId('so-fleet-dot')).toHaveLength(3);
    // its popover names each place, the raw name where an alias is shown
    const places = screen.getAllByTestId('so-fleet-place');
    expect(places.map((p) => p.dataset.name)).toEqual(['EC2', 'CloudDesk-1', 'Elastic Workers']);
    expect(places[1].textContent).toContain('dev-dsk-a');
  });

  it('one blocked: its own pill, then a summary of the rest', () => {
    const fleet: SwarmOutFleet = { running: 3, hives: [fh('a'), fh('b', { blocked: 'pid_exhaustion' }), fh('c')] };
    render(<FleetPills fleet={fleet} failed={false} />);
    const pills = screen.getAllByTestId('so-fleet-pill');
    expect(pills.map((p) => [p.textContent?.includes('b'), p.dataset.tone])).toEqual([[true, 'error']]);
    expect(screen.getByTestId('so-fleet-summary').textContent).toContain('2 places ready');
    expect(within(screen.getByTestId('so-fleet-summary')).getAllByTestId('so-fleet-dot')).toHaveLength(2);
  });
});

describe('two outcomes, named the same everywhere', () => {
  /** every string under the given paths of a locale file */
  const strings = (loc: Record<string, unknown>, paths: string[]): [string, string][] => {
    const out: [string, string][] = [];
    const walk = (v: unknown, p: string) => {
      if (typeof v === 'string') out.push([p, v]);
      else if (v && typeof v === 'object') for (const [k, x] of Object.entries(v)) walk(x, `${p}.${k}`);
    };
    for (const p of paths) walk(p.split('.').reduce<unknown>((o, k) => (o as Record<string, unknown> | undefined)?.[k], loc), p);
    return out;
  };
  const OUTCOME_PATHS = ['swarmOut.review.stage', 'swarmOut.review.closed', 'swarmOut.review.cmd.accept', 'swarmOut.review.manualConfirm',
    'swarmOut.funnel.decision', 'swarmOut.group', 'swarmOut.plan', 'swarmOut.hist', 'swarmOut.cost', 'swarmOut.board',
    'swarmOut.hiveTab.readOnly', 'chat.swarmOut.plan.node'];

  it('no run-outcome label in zh.json reads 已通过 or 已关闭 (nor 通过 / 关了 for an outcome)', () => {
    const zhs = strings(zh as Record<string, unknown>, OUTCOME_PATHS);
    expect(zhs.length).toBeGreaterThan(50);
    expect(zhs.filter(([, v]) => /已通过|已关闭|关了|通过/.test(v))).toEqual([]);
    expect(zh.swarmOut.review.stage.accepted).toBe('已接受');
    expect(zh.swarmOut.review.stage.closed).toBe('已丢弃');
  });

  it('English says Accepted / Discarded, never Closed or Passed, for an outcome', () => {
    const ens = strings(en as Record<string, unknown>, OUTCOME_PATHS);
    expect(ens.filter(([, v]) => /\b[Cc]losed\b|\bPassed\b/.test(v))).toEqual([]);
    expect(en.swarmOut.review.stage.closed).toBe('Discarded');
  });
});

describe('review round 1: every run and plan in exactly one place', () => {
  it('a plan on the folded line keeps its ended runs in Recently done', () => {
    const rows = [ended('w1', 'accepted', 20, { plan: 'pl_0000000c', wp: 'W1' })];
    const p = pieces(rows, [plan('pl_0000000c', [pkg('W1', { state: 'done', dispatch_id: 'w1' }), unsentPkg('W2')])]);
    expect(p.unsent.map((u) => [u.key, u.wps, u.out])).toEqual([['plan:pl_0000000c', ['W2'], []]]);
    expect(p.done.map((x) => [x.kind, x.key])).toEqual([['run', 'w1']]);
  });

  it('a package sent whose run is not here keeps its plan out of Recently done', () => {
    const p = pieces([], [plan('pl_0000000d', [pkg('W1', { state: 'sent', dispatch_id: 'gone', stage: 'running' })], { updated_at: at(30) })]);
    expect(p.done).toHaveLength(0);
    expect(p.unsent.map((u) => [u.wps, u.out])).toEqual([[[], ['W1']]]);
  });

  it('a package whose upstream closed, or a finished plan, never holds a plan on the folded line', () => {
    const rows = [ended('u1', 'closed', 15, { plan: 'pl_0000000e', wp: 'W1', why: 'discarded' }),
      ended('f1', 'accepted', 25, { plan: 'pl_0000000f', wp: 'W1' })];
    const p = pieces(rows, [
      plan('pl_0000000e', [pkg('W1', { state: 'closed', dispatch_id: 'u1' }),
        pkg('W2', { sent: false, state: 'upstream_closed', closed_upstream: ['W1'], dispatches: 0, seconds: null, after: ['W1'] })]),
      plan('pl_0000000f', [pkg('W1', { state: 'done', dispatch_id: 'f1' }), unsentPkg('W2')], { done: true })]);
    expect(p.unsent).toHaveLength(0);
    const byKey = Object.fromEntries(p.done.map((x) => [x.key, x]));
    const marks = (k: string) => { const x = byKey[k]; return x.kind === 'plan' ? x.lines.map((l) => `${l.wp}:${l.mark}`) : []; };
    expect(marks('plan:pl_0000000e')).toEqual(['W1:off', 'W2:off']);
    expect(marks('plan:pl_0000000f')).toEqual(['W1:ok', 'W2:off']);
    const days = doneDays(p.done, NOW);
    expect([days[0].accepted, days[0].discarded]).toEqual([1, 1]);
  });

  it('a plan with none of its runs here counts only in its 72 hours, and one with no known end not at all', () => {
    const done1 = (id: string, doneAt: string | null) => plan(id, [pkg('W1', { state: 'done', dispatch_id: `x${id}`, done_at: doneAt })], { done: true, updated_at: null });
    const p = pieces([], [done1('pl_young001', at(60)), done1('pl_old00001', at(73 * 60)), done1('pl_noend001', null)]);
    expect(p.done.map((x) => x.key)).toEqual(['plan:pl_young001']);
  });

  it('a live attempt is shown over a newer one that ended', () => {
    const older = run('a1', 'running', { plan: 'pl_00000010', wp: 'W1', sent_at: at(90) });
    const newer = ended('a2', 'closed', 10, { plan: 'pl_00000010', wp: 'W1', sent_at: at(40), why: 'discarded' });
    const p = pieces([older, newer], null);
    expect(p.running.map((x) => (x.kind === 'loose' ? x.run.dispatch_id : x.key))).toEqual(['a1']);
    expect(p.done).toHaveLength(0);
  });
});

describe('review round 2: a package\'s own state never outlives its run', () => {
  it('a stopped run past the window keeps its plan done (here: dropped with it), never on the folded line', () => {
    const old = run('s9', 'stopped', { plan: 'pl_00000011', wp: 'W1', needs_person: null, sent_at: at(80 * 60), result: { ended_at: at(79 * 60) } as never });
    const doc = plan('pl_00000011', [pkg('W1', { state: 'sent', dispatch_id: 's9' })], { updated_at: at(79 * 60) });
    expect(boardParts([old], [], NOW).live).toHaveLength(0);            // ended, past the window
    const p = boardPieces({ ...boardParts([old], [], NOW), all: [old], plans: [doc], now: NOW });
    expect(p.running).toHaveLength(0);
    expect(p.unsent).toHaveLength(0);
    expect(p.done).toHaveLength(0);
    const young = plan('pl_00000011', [pkg('W1', { state: 'sent', dispatch_id: 's9' })], { updated_at: at(60) });
    const q = boardPieces({ ...boardParts([old], [], NOW), all: [old], plans: [young], now: NOW });
    expect(q.done.map((x) => [x.kind, x.kind === 'line' ? x.item.mark : null])).toEqual([['line', 'off']]);
  });

  it('two live attempts of one package are both on the board', () => {
    const a1 = run('l1', 'awaiting', { plan: 'pl_00000012', wp: 'W1', sent_at: at(90), needs_person: true, actions: [{ key: 'accept', primary: true, variant: 'verdict' }] });
    const a2 = run('l2', 'running', { plan: 'pl_00000012', wp: 'W1', sent_at: at(20) });
    const p = pieces([a1, a2], null);
    expect(p.walk.sort()).toEqual(['l1', 'l2']);
    expect(p.counts).toMatchObject({ running: 1, you: 1 });
  });

  it('the folded line reads neutral when a plan only has a package sent and not here', () => {
    plansFn.mockResolvedValue([plan('pl_00000013', [pkg('W1', { state: 'sent', dispatch_id: 'gone' })], { updated_at: at(30) })]);
    render(<RunBoard source={source([])} now={NOW} fleet={null} />);
    return screen.findByTestId('so-unsent-toggle').then((el) => expect(el.textContent).toContain('1 plan is not finished; its dispatching agent handles it'));
  });
});

describe('review round 1: the sentence names who has the run', () => {
  const t = (k: string, o?: Record<string, unknown>) => i18n.t(k, o) as string;
  it('the agent on a stopped run, nobody on an older one, the Hive not started for one never named', () => {
    const judged = run('s1', 'stopped', { needs_person: false, result: { ended_at: at(5), active_s: 600, turns: 1 } as never, end: { reason: 'crashed', at: at(5) } });
    expect(nowSentence(t, judged, NOW)).toBe('The Hive stopped · Ended: it crashed · Agent reviewing (5 min)');
    const older = run('o1', 'awaiting', { needs_person: null, actions: [{ key: 'open_session', primary: false }], result: { ended_at: at(30), active_s: 1200, turns: 1 } as never });
    expect(nowSentence(t, older, NOW)).toBe('The Hive worked 20 min and handed it back · no session follows it; act on its card (30 min)');
    const unnamed = run('n1', 'stopped', { stage: undefined, state: 'unknown', session_id: null, session_unknown: true, needs_person: null, sent_at: at(45) });
    expect(nowSentence(t, unnamed, NOW)).toBe('Sent; its session is not known · no session follows it; act on its card (45 min)');
    expect(nowSentence(t, run('n2', 'running', { session_id: null, state: 'unknown', stage: 'running' }), NOW)).toBe('Sent, waiting for the Hive to take it');
  });
});

describe('review round 1: the header list and the hero', () => {
  it('the places list closes on Escape and keeps to the left edge in the compact layout', () => {
    render(<FleetPills fleet={FLEET} failed={false} align="left" />);
    const pop = screen.getByTestId('so-fleet-popover');
    expect(pop.className).toContain('left-0');
    fireEvent.mouseEnter(screen.getByTestId('so-fleet-summary').parentElement!);
    expect(pop.dataset.open).toBe('true');
    fireEvent.keyDown(screen.getByTestId('so-fleet-summary'), { key: 'Escape' });
    expect(pop.dataset.open).toBeUndefined();
  });

  it('a question on a Hive\'s own page keeps the hero away; the last end of another day says its day', () => {
    const refused = { kind: 'approval', hive: 'explorer', hive_id: 'h9', session_id: 'other', request_id: 'r1', asked_at: at(5), refused: true } as never;
    const { unmount } = render(<RunBoard source={{ data: { runs: [], asks: [refused], answered: [], errors: [] } as SwarmOutRuns, failed: false, reload: () => undefined }} now={NOW} fleet={FLEET} />);
    expect(screen.queryByTestId('so-idle-hero')).toBeNull();
    expect(screen.getByTestId('so-on-hive-page')).toBeTruthy();
    unmount();
    render(<RunBoard source={source([ended('y1', 'accepted', 20 * 60)])} now={NOW} fleet={FLEET} />);
    const hero = screen.getByTestId('so-idle-hero');
    expect(within(hero).getByTestId('so-idle-last').textContent).toMatch(/^\d\d:\d\d$/);
    expect(hero.textContent).toContain('Yesterday · last done');
  });
});

describe('the running card says what the task is, at a glance', () => {
  const long = 'Swarm Out run view: the running card shows the whole title of a task even when it is long enough to need three lines in a narrow panel';
  const brief = 'Rebuild the running card so the person sees what the task is at a glance.';

  it('shows the whole title with no clamp, the brief once, and Brain · where · elapsed only', () => {
    const r = run('g1', 'running', { title: `taskei#${UUID} W1 · ${long}`, plan: 'pl_00000009', wp: 'W1', brief, sent_at: at(100),
      hive: 'dev-dsk-a', rounds: [{ carrier: 'ssh' }] as never });
    render(<RunBoard scope="session" sessionId="S1" source={source([r])} now={NOW} fleet={FLEET} />);
    const card = screen.getByTestId('so-run-card');
    const title = within(card).getByTestId('so-run-title');
    expect(title.textContent).toBe(long);
    expect(title.className).not.toMatch(/line-clamp|truncate/);
    expect(within(card).queryByTestId('so-wp')).toBeNull();              // a one-package plan: no package chip
    const shown = within(card).getAllByTestId('so-card-brief');
    expect(shown).toHaveLength(1);
    expect(shown[0].textContent).toBe(brief);
    expect(card.textContent?.split(brief)).toHaveLength(2);              // said once
    expect(within(card).getByTestId('so-brain').textContent).toBe('SwarmAI');
    expect(within(card).getByTestId('so-where').textContent).toBe('CloudDesk-1 SSH');
    expect(within(card).getByTestId('so-where-name').getAttribute('title')).toBe('dev-dsk-a');
    const when = within(card).getByTestId('so-when');
    expect(when.textContent).toBe('1 h 40 min so far');
    expect(when.getAttribute('title')).toMatch(/^since \d\d:\d\d · 1 h 40 min$/);
    expect(card.textContent).not.toMatch(/code-change|full|Ended/);
    expect(within(card).queryAllByTestId('so-station-sub')).toHaveLength(0);
  });

  it('names Elastic Workers once, with no carrier chip, and shows no brief line when there is none', () => {
    const r = run('g2', 'running', { hive: 'elastic', rounds: [{ carrier: 'agentcore' }] as never, brief: null });
    render(<RunBoard scope="session" sessionId="S1" source={source([r])} now={NOW} fleet={FLEET} />);
    const card = screen.getByTestId('so-run-card');
    expect(within(card).getByTestId('so-where').textContent).toBe('Elastic Workers');
    expect(within(card).queryByTestId('so-where-carrier')).toBeNull();
    expect(within(card).queryByTestId('so-card-brief')).toBeNull();
  });

  it('an EC2 alias that already says EC2 gets no second carrier word', () => {
    render(<RunBoard scope="session" sessionId="S1" source={source([run('g3', 'running', { hive: 'hive-11d9' })])} now={NOW} fleet={FLEET} />);
    expect(within(screen.getByTestId('so-run-card')).getByTestId('so-where').textContent).toBe('EC2');
  });
});

describe('a dropped package is discarded, not failed', () => {
  const dropPlan = () => plan('pl_0000000d', [
    pkg('W1', { dispatch_id: 'w1', state: 'sent' }),
    pkg('W2', { dispatch_id: 'w2', state: 'closed', stage: 'closed', dropped: true, dropped_why: 'the person said stop', layer: 0 }),
    pkg('W3', { sent: false, state: 'upstream_closed', dispatches: 0, seconds: null, after: ['W2'], layer: 1,
      closed_upstream: ['W2'], dropped: true, dropped_why: 'upstream W2 dropped' }),
  ]);
  const rows = () => [run('w1', 'running', { plan: 'pl_0000000d', wp: 'W1', title: 'W1 · parser' }),
    ended('w2', 'closed', 10, { plan: 'pl_0000000d', wp: 'W2', title: 'W2 · docs', why: 'discarded' })];

  it('the rail draws W2 and W3 muted with their reasons, and the group line does not hand them to the agent', async () => {
    plansFn.mockResolvedValue([dropPlan()]);
    render(<RunBoard source={source(rows())} now={NOW} fleet={FLEET} />);
    const g = await screen.findByTestId('so-group');
    await waitFor(() => expect(within(g).getByTestId('so-group-ghost').dataset.wp).toBe('W3'));
    const line = within(g).getByTestId('so-group-line');
    expect(line.dataset.wp).toBe('W2');
    expect(line.textContent).toContain('Discarded: the person said stop');
    const ghost = within(g).getByTestId('so-group-ghost');
    expect(ghost.textContent).toContain('upstream W2 discarded');
    expect(ghost.dataset.dropped).toBe('true');
    for (const el of [line, ghost]) expect(el.outerHTML).not.toMatch(/status-error/);   // the live card's stop button is red, not these
    expect(within(g).queryByTestId('so-group-line-says')?.textContent ?? '').not.toMatch(/for the agent to handle|upstream/);
  });

  it('the plan graph draws both muted, as discarded with their reasons', () => {
    render(<PlanGraph plan={dropPlan()} runs={rows()} onPick={() => undefined} width={640} />);
    const words = screen.getAllByTestId('so-pg-word');
    const by = new Map(screen.getAllByTestId('so-plan-pkg').map((n, i) => [n.dataset.wp, words[i]]));
    expect(by.get('W2')!.textContent).toBe('Discarded: the person said stop');
    expect(by.get('W3')!.textContent).toBe('upstream W2 discarded');
    for (const wp of ['W2', 'W3']) expect(by.get(wp)!.dataset.tone).toBe('muted');
    expect(screen.getByTestId('so-plan-graph').outerHTML).not.toMatch(/status-error/);
  });
});

describe('review: a dropped package is told apart the same way everywhere', () => {
  const groupOf = (rows: SwarmOutRun[], plans: DispatchPlanView[] | null): RunGroup => {
    const g = pieces(rows, plans).running.find((x) => x.kind === 'group');
    if (!g || g.kind !== 'group') throw new Error('no group');
    return g.group;
  };
  const live = () => run('w1', 'running', { plan: 'pl_0000000e', wp: 'W1', title: 'W1 · parser' });

  it('a dropped package with nothing behind it is not "for the agent to handle"', () => {
    const g = groupOf([live(), ended('w2', 'closed', 10, { plan: 'pl_0000000e', wp: 'W2', why: 'discarded' })],
      [plan('pl_0000000e', [pkg('W1', { dispatch_id: 'w1' }), pkg('W2', { dispatch_id: 'w2', state: 'closed', dropped: true, dropped_why: 'not needed' })])]);
    expect(groupLine(g).map((x) => x.key)).toEqual([]);
  });

  it('the row wins over a plan that has not caught up: a newer attempt that expired is closed, for the agent', async () => {
    const rows = [live(), ended('w2', 'closed', 50, { plan: 'pl_0000000e', wp: 'W2', why: 'discarded' }),
      ended('w2b', 'closed', 10, { plan: 'pl_0000000e', wp: 'W2', why: 'expired', sent_at: at(30) })];
    const plans = [plan('pl_0000000e', [pkg('W1', { dispatch_id: 'w1' }), pkg('W2', { dispatch_id: 'w2', state: 'closed', dropped: true, dropped_why: 'not needed' })])];
    expect(groupLine(groupOf(rows, plans))).toEqual([{ key: 'closed', values: { wp: 'W2' } }]);
    plansFn.mockResolvedValue(plans);
    render(<RunBoard source={source(rows)} now={NOW} fleet={FLEET} />);
    const g = await screen.findByTestId('so-group');
    await waitFor(() => expect(within(g).getByTestId('so-group-line').textContent).toContain('Expired'));
    expect(within(g).getByTestId('so-group-line').textContent).not.toContain('not needed');
  });

  it('a discarded run in a group with no plan document is not "for the agent to handle" either', () => {
    const g = groupOf([live(), ended('w2', 'closed', 10, { plan: 'pl_0000000e', wp: 'W2', why: 'discarded' })], null);
    expect(groupLine(g).map((x) => x.key)).toEqual([]);
  });

  it('the plan headline does not lead with a dropped package, and a done plan says how many were discarded', () => {
    const rows = new Map([['w1', live()]]);
    const open = plan('pl_0000000e', [pkg('W1', { dispatch_id: 'w1' }),
      pkg('W2', { dispatch_id: 'w2', state: 'closed', dropped: true, dropped_why: 'x' }),
      pkg('W3', { sent: false, state: 'upstream_closed', dispatches: 0, seconds: null, closed_upstream: ['W2'], dropped: true, dropped_why: 'upstream W2 dropped' })]);
    expect(planVerdict(open, rows).kind).toBe('sent');
    const done = plan('pl_0000000f', [pkg('W1', { state: 'done' }), pkg('W2', { state: 'closed', dropped: true })], { done: true });
    expect(planVerdict(done, new Map())).toEqual({ kind: 'done', dropped: 1 });
    expect(i18n.t('swarmOut.plan.allEnded', { count: 2, dropped: 1 })).toBe('All 2 packages ended (1 discarded)');
  });

  it('a long reason is cut on its line, whole on hover, never pushing the title out', async () => {
    const why = 'the person decided this package is not needed after all because the parser already covers it in full';
    plansFn.mockResolvedValue([plan('pl_0000000e', [pkg('W1', { dispatch_id: 'w1' }),
      pkg('W2', { dispatch_id: 'w2', state: 'closed', dropped: true, dropped_why: why }),
      pkg('W3', { sent: false, state: 'upstream_closed', dispatches: 0, seconds: null, after: ['W2'], layer: 1, closed_upstream: ['W2'], dropped: true })])]);
    render(<RunBoard source={source([live(), ended('w2', 'closed', 10, { plan: 'pl_0000000e', wp: 'W2', why: 'discarded' })])} now={NOW} fleet={FLEET} />);
    const g = await screen.findByTestId('so-group');
    await waitFor(() => expect(within(g).getByTestId('so-group-ghost')).toBeTruthy());
    for (const el of [within(g).getByTestId('so-group-line'), within(g).getByTestId('so-group-ghost')]) {
      const right = el.querySelector('[data-testid="so-group-right"]')!;
      expect(right.className).toContain('truncate');
      expect(right.getAttribute('title')).toBe(right.textContent);
    }
  });
});

describe('review: the running card\'s meta line', () => {
  it('keeps the carrier word when the name only has it inside a word, reads with separators, and says no time it does not know', () => {
    const fleet: SwarmOutFleet = { running: 1, hives: [fh('sec2-box')] };
    render(<RunBoard scope="session" sessionId="S1" source={source([run('m1', 'running', { hive: 'sec2-box', sent_at: 'not a time' })])} now={NOW} fleet={fleet} />);
    const card = screen.getByTestId('so-run-card');
    expect(within(card).getByTestId('so-where').textContent).toBe('sec2-box EC2');
    expect(within(card).queryByTestId('so-when')).toBeNull();
    expect(within(card).getByTestId('so-card-meta').textContent).toBe('SwarmAI·, sec2-box EC2');   // a dot to the eye, a comma read aloud
  });
});
