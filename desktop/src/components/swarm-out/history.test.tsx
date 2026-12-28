/**
 * The Swarm Out history view (design Knowledge/Mockups/2026-11-23-swarm-out-dashboard-
 * redesign-v6.html, the History view) and its numbers (./historyStats).
 *
 * Questions, one per invariant: (1) is a run "accepted with no one stepping in" only when
 * it was accepted and nobody stepped in, a discarded one never; (2) does one time range,
 * 7 days by default, drive every number (the four, the split, bars, groups, records); (3) past
 * a month are the bars weeks; (4) is the share next to the same length of time before;
 * (5) does a group row filter the records, and the group's button undo it; (6) does a record open the
 * run's big card, J walking the list; (7) does a group by "where it ran" name EC2 or
 * AgentCore; (8) one screen: the numbers (the unattended share as a percentage) with its change
 * in points, a cost card whose table is behind 明细, the top five groups with their
 * accepted share, at most five runs that need a look, one spend total everywhere, and every
 * chart in the quiet --so-data-* colours.
 */
process.env.TZ = 'Asia/Shanghai';
import { describe, it, expect, vi, beforeAll, afterAll, beforeEach } from 'vitest';
import { useState } from 'react';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { swarmOutService, type SwarmOutResult, type SwarmOutRun } from '../../services/swarmOut';
import { Week } from './home/Week';
import { readRunPage, resetRunPage, useRunPage } from './run/openRunPage';
import { RunPage } from './run/RunPage';
import { useRuns } from './live';
import { _resetSharedPolls } from './runsPoll';
import { bars, groups, inRange, matches, outcomeOf, previousRange, shownTitle, summarize, unattended } from './historyStats';
import { TONE_VAR } from './tone';
import i18n from '../../i18n';

beforeAll(async () => { await i18n.changeLanguage('zh'); });
afterAll(async () => { await i18n.changeLanguage('en'); });

vi.mock('../../services/swarmOut', () => ({
  swarmOutService: { runs: vi.fn(), fleet: vi.fn(), result: vi.fn(), refresh: vi.fn(), answer: vi.fn() },
}));

const NOW = new Date(2026, 9, 29, 22, 0).getTime();
beforeEach(() => { _resetSharedPolls(); });
/** The 7 days of the Runs view, opened (``shut``: as they are before a click). */
function Page({ shut = false }: { shut?: boolean }) {
  const { data } = useRuns(false);
  const [open, setOpen] = useState(!shut);
  const page = useRunPage().open;
  return data && <>{page && <RunPage open={page} asking={false} now={NOW} />}<Week data={data} now={NOW} compact={false} fleet={null} open={open} onOpen={setOpen} pipelines={[]} bar={null} onOpenPipeline={() => {}} /></>;
}
const ago = (h: number) => new Date(NOW - h * 3600_000).toISOString();
const human = (o: Partial<SwarmOutResult['work']['human']> = {}) => ({ approved: 0, denied: 0, unanswered: 0, answered_questions: 0, said: 0, ...o });
const result = (o: Partial<SwarmOutResult> = {}, h = human()): SwarmOutResult => ({
  ended: 'completed', provisional: false, outcome_recorded: true, hive_records_outcomes: true, error: null,
  ended_at: ago(0.5), turns: 1, older_turns_not_read: false, active_s: 60,
  tokens: { input: 10, output: 90, cache_read: 900, cache_write: 0 }, cost_usd: 1, cost_partial: false,
  report_chars: 0, kinds: ['answer'], pipeline: null, dropped: 0, ...o,
  work: { repos: null, changes: [], files: [], files_omitted: 0, steps: { total: 1, failed: 0, agents: 0, by_tool: {} }, human: h },
});
const run = (id: string, res: SwarmOutResult | null, o: Partial<SwarmOutRun> = {}): SwarmOutRun => ({
  dispatch_id: `so_${id.padEnd(12, '0')}`, hive_id: 'h1', hive: 'explorer', session_id: `s-${id}`, title: `task ${id}`,
  origin: 'swarm-out', sent_at: ago(1), state: 'stopped', state_reason: 'idle',
  result: res, result_status: res ? 'fetched' : 'pending', ...o,
});
const GENERAL = { brain: 'General', mode: 'research', revision: 'r', profile: 'research', delivery: 'bundle', acceptance: 'x' };

// the view's runs: each with the stage the backend gives it
const at = (d: number, h = 2) => new Date(NOW - d * 86400_000 - h * 3600_000).toISOString();
const V: SwarmOutRun[] = [
  run('va', result({ active_s: 600, cost_usd: 2 }), { stage: 'accepted', sent_at: at(0), project_agent: GENERAL }),
  run('vb', result({ active_s: 1200, cost_usd: 4 }), { stage: 'accepted', sent_at: at(1), person_decisions: 2 }),
  run('vc', result({ active_s: 300, cost_usd: 1 }), { stage: 'closed', why: 'discarded', sent_at: at(2) }),
  run('vd', result({ ended: 'stopped', active_s: 60 }), { stage: 'stopped', sent_at: at(3) }),
  run('ve', null, { stage: 'running', state: 'running', sent_at: at(0, 1) }),
  run('vf', result({ active_s: 900 }), { stage: 'accepted', sent_at: at(10), rounds: [{ carrier: 'agentcore' }], hive: 'elastic' }),
  run('vg', result({ active_s: 900 }), { stage: 'accepted', sent_at: at(12) }),
  run('vh', result({ active_s: 900 }), { stage: 'accepted', sent_at: at(70) }),
];

describe('the numbers (historyStats)', () => {
  it('(1) accepted with no one stepping in: a discarded or stepped-into run never counts', () => {
    expect(V.map(outcomeOf)).toEqual(['ok', 'ok', 'off', 'warn', 'open', 'ok', 'ok', 'ok']);
    expect(V.map(unattended)).toEqual([true, false, false, false, false, true, true, true]);
    const s = summarize(V.slice(0, 5));
    expect([s.n, s.unattended, s.by]).toEqual([5, 1, { ok: 2, off: 1, warn: 1, open: 1 }]);
    expect(s.medianMin).toBe(8);              // the ended runs only: 1, 5, 10, 20 minutes (7.5)
    expect([s.cost, s.costMissing]).toEqual([8, 1]);    // vd recorded no cost; ve has no result
  });

  it('(3) a range past a month is drawn by week, the last week ending today', () => {
    expect(bars(V, NOW, 7).bars).toHaveLength(7);
    expect(bars(V, NOW, 7).weekly).toBe(false);
    const w = bars(V, NOW, 90);
    expect([w.weekly, w.bars.length]).toEqual([true, 13]);
    expect(w.bars.reduce((n, b) => n + b.by.ok + b.by.off + b.by.warn + b.by.open, 0)).toBe(8);
  });

  it('(2) "all" counts the runs the bars count: a start that cannot be read or lies ahead is left out', () => {
    const odd = [...V, run('vx', null, { sent_at: 'not a time' }), run('vy', null, { sent_at: new Date(NOW + 3600_000).toISOString() })];
    expect(inRange(odd, NOW, null).map((r) => r.title)).toEqual(V.map((r) => r.title));
  });

  it('(4) the time before is the same length, just before the range', () => {
    expect(previousRange(V, NOW, 7).map((r) => r.title)).toEqual(['task vf', 'task vg']);
    expect(previousRange(V, NOW, null)).toEqual([]);
  });

  it('(7) grouped by where it ran: EC2 or AgentCore and the name', () => {
    expect(groups(V, 'where', null).map((g) => [g.key, g.sum.n])).toEqual([['EC2 · explorer', 7], ['AgentCore · Elastic Workers', 1]]);
    expect(V.filter((r) => matches(r, 'human')).map((r) => r.title)).toEqual(['task vb']);
    // 丢弃 includes the stopped runs, as the view counts them; 已停止 is those alone
    expect(V.filter((r) => matches(r, 'off')).map((r) => r.title)).toEqual(['task vc', 'task vd']);
    expect(V.filter((r) => matches(r, 'warn')).map((r) => r.title)).toEqual(['task vd']);
  });

  it('a title is shown without its taskei#<uuid> prefix', () => {
    expect(shownTitle('taskei#0b6f9c1e-2d4a-4e8b-9f3a-1c2d3e4f5a6b Fix the login')).toBe('Fix the login');
    expect(shownTitle('taskei#0b6f9c1e-2d4a-4e8b-9f3a-1c2d3e4f5a6b: Fix the login')).toBe('Fix the login');
    expect(shownTitle('Fix taskei#x in the parser')).toBe('Fix taskei#x in the parser');
    // only the uuid and its separator go: a word of hex letters after it stays
    expect(shownTitle('taskei#0b6f9c1e-2d4a-4e8b-9f3a-1c2d3e4f5a6b-add cache')).toBe('add cache');
    expect(shownTitle('taskei#ab- decode')).toBe('taskei#ab- decode');
  });
});

// the machines the view prices its EC2 runs with: h1 on for the last 100 days at $0.2 an hour
const MACHINES = {
  ec2: [{ hive_id: 'h1', name: 'explorer', instance_type: 'm7g.xlarge', hourly_usd: 0.2, recorded_since: ago(24 * 100), on: [[ago(24 * 100), ago(0)]] as [string, string][] }],
  agentcore: { vcpu: 2, memory_gib: 8, idle_timeout_s: 900, usd_per_vcpu_hour: 0.0895, usd_per_gib_hour: 0.00945 }, estimate: true,
};
const costParts = () => screen.getAllByTestId('cost-part').map((e) => e.textContent);
const showAll = () => fireEvent.click(screen.getByTestId('history-show-all'));

describe('the view', () => {
  beforeEach(() => {
    resetRunPage();
    vi.mocked(swarmOutService.fleet).mockResolvedValue({ hives: [], running: 0 });
    vi.mocked(swarmOutService.runs).mockResolvedValue({ runs: V, asks: [], errors: [], machines: MACHINES });
    vi.mocked(swarmOutService.result).mockResolvedValue({ dispatch_id: V[0].dispatch_id, record: { result: { ...V[0].result!, report: 'the reply' },
      fetch_error: null, checked_at: ago(0), fetched_at: ago(0) } });
  });

  it('is four numbers until it is opened, and says the 7 days again once closed', async () => {
    render(<Page shut />);
    const line = await screen.findByTestId('sh-week-line');
    expect(line.getAttribute('aria-expanded')).toBe('false');
    expect(screen.queryByTestId('swarm-out-history')).toBeNull();
    fireEvent.click(line);
    fireEvent.click(within(screen.getByTestId('history-window')).getByText('30 天'));
    expect(screen.getByTestId('sh-week-runs').textContent).toBe('7 件');
    fireEvent.click(line);
    expect(screen.queryByTestId('swarm-out-history')).toBeNull();
    expect(screen.getByTestId('sh-week-runs').textContent).toBe('5 件');
  });

  it('(2) 7 days by default; the range drives the hero, the bars, the groups and the records', async () => {
    render(<Page />);
    const v = await screen.findByTestId('sh-week-share');
    // 1 of the 4 runs that ended was accepted with no one stepping in (ve still runs)
    expect(v.getAttribute('data-value')).toBe('1');
    expect(v.textContent).toBe('25% 接受了、没人插手');
    expect(screen.getByTestId('sh-week').textContent).toContain('近 7 天');
    expect(v.getAttribute('title')).toBe('1 / 4');
    expect(screen.getByTestId('history-window').querySelector('[aria-pressed="true"]')!.textContent).toBe('7 天');
    expect(screen.getByTestId('sh-week-runs').textContent).toBe('5 件');
    // the median is of the Hive's work time, and says so
    expect(screen.getByTestId('sh-week-median').title).toBe('Hive 工作中位数');
    expect(screen.getAllByTestId('history-bar')).toHaveLength(7);
    expect(screen.getAllByTestId('history-group').map((g) => g.dataset.group)).toEqual(['无', '通用']);
    // the whole list is one click away
    expect(screen.queryAllByTestId('so-done-row')).toHaveLength(0);
    expect(screen.getByTestId('history-show-all').textContent).toContain('查看全部 5 件');
    showAll();
    expect(screen.getAllByTestId('so-done-row')).toHaveLength(5);
    fireEvent.click(within(screen.getByTestId('history-window')).getByText('30 天'));
    expect(screen.getByTestId('sh-week-share').getAttribute('data-value')).toBe('3');
    expect(screen.getByTestId('sh-week-share').title).toBe('3 / 6');
    expect(screen.getByTestId('sh-week').textContent).toContain('近 30 天');
    expect(screen.getAllByTestId('history-bar')).toHaveLength(30);
    expect(screen.getAllByTestId('so-done-row')).toHaveLength(7);
    fireEvent.click(within(screen.getByTestId('history-window')).getByText('90 天'));
    expect(screen.getByTestId('history-bars').dataset.weekly).toBe('true');
    expect(screen.getAllByTestId('so-done-row')).toHaveLength(8);
  });

  it('(4) the hero gives the change in points against the same length of time before, and nothing for "all"', async () => {
    render(<Page />);
    // 25% now, 2 of 2 the 7 days before
    expect((await screen.findByTestId('history-hero-change')).textContent).toBe('↓ 75 个点，上期 100%（2 / 2）');
    expect(screen.getByTestId('history-hero-change').dataset.dir).toBe('down');
    expect(screen.getByTestId('history-prev-tasks').textContent).toContain('2');
    fireEvent.click(within(screen.getByTestId('history-window')).getByText('全部'));
    expect(screen.queryByTestId('history-hero-change')).toBeNull();
    expect(screen.queryByTestId('history-prev-tasks')).toBeNull();
  });

  it('(4) a rise reads as one', async () => {
    const up = [
      run('u1', result(), { stage: 'accepted', sent_at: at(0) }),
      run('u2', result(), { stage: 'accepted', sent_at: at(1) }),
      run('u3', result(), { stage: 'accepted', sent_at: at(8) }),
      run('u4', result(), { stage: 'closed', why: 'discarded', sent_at: at(9) }),
    ];
    vi.mocked(swarmOutService.runs).mockResolvedValue({ runs: up, asks: [], errors: [] });
    render(<Page />);
    const c = await screen.findByTestId('history-hero-change');
    expect(c.textContent).toBe('↑ 50 个点，上期 50%（1 / 2）');
    expect(c.dataset.dir).toBe('up');
  });

  it('one spend number: the comparison line, the cost card and its detail say the same total', async () => {
    render(<Page />);
    const hero = await screen.findByTestId('history-spend');
    const card = screen.getByTestId('history-cost-card');
    fireEvent.click(screen.getByTestId('history-cost-detail-toggle'));
    const detail = screen.getByTestId('cost-facts');
    const usd = hero.dataset.usd;
    expect(Number(usd)).toBeGreaterThan(8);           // model $8 plus the machine
    expect(card.dataset.usd).toBe(usd);
    expect(detail.dataset.usd).toBe(usd);
    // ve has no result yet: its cost is unknown, so the total is "at least"
    expect(hero.textContent).toContain('≥');
    expect(screen.getByTestId('sh-week-each').textContent).toMatch(/^≥ \$/);
    // the parts of the same total say "at least" too
    expect(costParts().slice(0, 2)).toEqual([expect.stringMatching(/^模型≥ \$[\d.,]+$/), expect.stringMatching(/^机器≥ \$[\d.,]+$/)]);
    expect(detail.textContent).toContain('总花费 ≥ $');
  });

  it('a range with no ended run yet does not blame the period before', async () => {
    vi.mocked(swarmOutService.runs).mockResolvedValue({ runs: [
      run('r1', null, { stage: 'running', state: 'running', sent_at: at(0) }),
      run('p1', result(), { stage: 'accepted', sent_at: at(9) }),
    ], asks: [], errors: [] });
    render(<Page />);
    expect((await screen.findByTestId('sh-week-share')).textContent).toMatch(/^—/);
    expect(screen.queryByTestId('history-hero-change')).toBeNull();
  });

  it('a day says what it holds: accepted, discarded and still running', async () => {
    render(<Page />);
    await screen.findByTestId('sh-week-share');
    const today = screen.getAllByTestId('history-bar').at(-1)!;
    expect(today.getAttribute('title')).toBe('10/29 · 接受 1 · 丢弃 0 · 在跑 1');
  });

  it('a picked group brings the filtered list into view', async () => {
    const seen = vi.fn();
    Element.prototype.scrollIntoView = seen;
    render(<Page />);
    await screen.findByTestId('sh-week-share');
    fireEvent.click(screen.getAllByTestId('history-group').find((g) => g.dataset.group === '通用')!);
    expect(seen).toHaveBeenCalled();
    expect(seen.mock.contexts[0]).toBe(screen.getByTestId('history-records'));
  });

  it('counts the tasks refused at intake, and how many needed a private network', async () => {
    vi.mocked(swarmOutService.runs).mockResolvedValue({ runs: V, asks: [], errors: [], refusals: { total: 4, private: 3 } });
    render(<Page />);
    expect((await screen.findByTestId('history-refusals')).textContent).toBe('拒收 4 次 · 其中需要私有网络的 3 次');
  });

  it('(5) a group row opens the records filtered, the filters on top; its button undoes it', async () => {
    render(<Page />);
    await screen.findByTestId('sh-week-share');
    expect(screen.queryByTestId('history-records')).toBeNull();
    fireEvent.click(screen.getAllByTestId('history-group').find((g) => g.dataset.group === '通用')!);
    expect(screen.getByTestId('history-records')).toBeTruthy();
    expect(screen.getAllByTestId('so-done-row')).toHaveLength(1);
    expect(screen.getByTestId('history-group-chip').textContent).toContain('通用');
    fireEvent.click(screen.getByTestId('history-group-chip'));
    fireEvent.click(screen.getAllByTestId('history-filter').find((c) => c.dataset.filter === 'human')!);
    expect(screen.getAllByTestId('so-done-row').map((r) => r.dataset.title)).toEqual(['task vb']);
    expect(screen.getByTestId('history-record-count').textContent).toBe('1');
  });

  it('(6) a record opens the run\'s page; J walks the records', async () => {
    render(<Page />);
    await screen.findByTestId('sh-week-share');
    showAll();
    const rows = screen.getAllByTestId('so-done-row');
    fireEvent.click(rows[0]);
    const page = await screen.findByTestId('run-page');
    expect((await within(page).findByTestId('swarm-out-review-report')).textContent).toContain('the reply');
    expect(within(page).getByTestId('run-page-position').textContent).toBe(`记录 1 / ${rows.length}`);
    fireEvent.keyDown(page, { key: 'j' });
    expect(page.getAttribute('aria-label')).toContain(rows[1].dataset.title!);
    fireEvent.click(within(page).getByTestId('run-page-back'));
    expect(screen.queryByTestId('run-page')).toBeNull();
    expect(screen.getAllByTestId('so-done-row')).toHaveLength(rows.length);   // the list as it was left
  });

  it('a run of a plan is said by its name, never its package id, in the list and among those that need a look', async () => {
    vi.mocked(swarmOutService.runs).mockResolvedValue({ runs: [run('w', result(), { stage: 'closed', why: 'discarded', sent_at: at(0), plan: 'pl', wp: 'W7', title: 'W7 · Read the store' })], asks: [], errors: [] });
    render(<Page />);
    await screen.findByTestId('sh-week-share');
    showAll();
    for (const id of ['history-look-row', 'so-done-row']) {
      expect(screen.getByTestId(id).textContent).toContain('Read the store');
      expect(screen.getByTestId(id).innerHTML.replace(/data-title="[^"]*"/, '')).not.toContain('W7');
      // the row is the button, named by the run (the list of all says first how it ended)
      expect(screen.getByTestId(id)).toHaveAccessibleName(id === 'so-done-row' ? '已丢弃 Read the store' : 'Read the store');
      expect(screen.getByTestId(id).querySelector('button, a')).toBeNull();
    }
  });

  it('stopped runs count as 丢弃 in the bars and the legend: two outcome colours, no amber', async () => {
    render(<Page />);
    await screen.findByTestId('sh-week-share');
    const legend = screen.getByTestId('history-legend');
    expect(legend.textContent).toBe('接受 2丢弃 2在跑 1');     // vc discarded + vd stopped
    const segs = [...screen.getByTestId('history-bars').querySelectorAll('[data-outcome]')].map((s) => s.getAttribute('data-outcome'));
    expect(segs.filter((o) => o === 'off')).toHaveLength(2);
    expect(segs.every((o) => o === 'ok' || o === 'off')).toBe(true);
    // a day with none is a 2 px track
    expect(screen.getAllByTestId('history-bar').filter((b) => b.dataset.count === '0').every((b) => b.querySelector('[data-track]'))).toBe(true);
  });

  it('every chart is drawn in the quiet data colours, never a status colour', async () => {
    render(<Page />);
    await screen.findByTestId('sh-week-share');
    fireEvent.click(screen.getByTestId('history-cost-detail-toggle'));
    const charts = [...document.querySelectorAll('[data-chart]')];
    expect([...new Set(charts.map((c) => c.getAttribute('data-chart')))].sort()).toEqual(['busy', 'cost', 'days', 'groups', 'split']);
    const fills = charts.flatMap((c) => [c, ...c.querySelectorAll('*')]).map((e) => (e as HTMLElement).style.background).filter(Boolean);
    expect(fills.length).toBeGreaterThan(5);
    for (const f of fills) {
      expect(f).toContain('--so-data-');
      for (const tone of Object.values(TONE_VAR)) expect(f).not.toContain(tone);
    }
  });
});

describe('the cost card', () => {
  const T = NOW - 3600_000;
  let seq = 0;
  const crun = (ac: boolean, cost: number): SwarmOutRun => {
    seq += 1;
    return {
      ...run(`c${seq}`, result({ active_s: 600, cost_usd: cost })), sent_at: new Date(T).toISOString(),
      hive_id: ac ? 'el' : 'h1', hive: ac ? 'elastic' : 'explorer', stage: 'accepted', rounds: [{ carrier: ac ? 'agentcore' : 'ec2' }],
      project_agent: { brain: 'SwarmAI', mode: 'code-change', revision: 'r', profile: 'p', acceptance: 'a', execution: 'native' },
      ...(ac ? { machine: { seconds: 600, usd: 0.1 } } : {}),
    } as SwarmOutRun;
  };
  const five = (ac: boolean, cost: number) => Array.from({ length: 5 }, () => crun(ac, cost));

  it('says the comparison in one sentence with the model / machine split; 明细 opens the whole table', async () => {
    vi.mocked(swarmOutService.runs).mockResolvedValue({ runs: [...five(false, 4), ...five(true, 3)], asks: [], errors: [], machines: MACHINES });
    render(<Page />);
    const s = await screen.findByTestId('cost-sentence');
    expect(s.textContent).toMatch(/^同类工作，AgentCore 每件接受的比 EC2 省 \d+%$/);
    expect(s.querySelector('[data-figure]')!.getAttribute('style')).toContain('--so-data-ok-ink');
    const split = screen.getByTestId('cost-split');
    expect(split.querySelectorAll('[data-seg]').length).toBeGreaterThanOrEqual(2);
    expect(costParts()).toEqual([expect.stringMatching(/^模型\$[\d.,]+$/), expect.stringMatching(/^机器\$[\d.,]+$/), expect.stringMatching(/^其中 EC2 空闲\$[\d.,]+$/)]);
    // the table is behind 明细
    expect(screen.queryByTestId('history-cost')).toBeNull();
    expect(screen.queryByTestId('cost-busy')).toBeNull();
    fireEvent.click(screen.getByTestId('history-cost-detail-toggle'));
    expect(screen.getByTestId('history-cost')).toBeTruthy();
    expect(screen.getByTestId('cost-layer')).toBeTruthy();
    expect(screen.getAllByTestId('cost-side').map((x) => x.dataset.carrier)).toEqual(['ec2', 'agentcore']);
    expect(screen.getByTestId('cost-busy').textContent).toContain('常驻 Hive 忙碌');
  });

  it('with nothing to compare, the sentence is the total per accepted task', async () => {
    vi.mocked(swarmOutService.runs).mockResolvedValue({ runs: five(false, 4), asks: [], errors: [], machines: MACHINES });
    render(<Page />);
    expect((await screen.findByTestId('cost-sentence')).textContent).toMatch(/^每件接受的 \$[\d.]+（模型 \+ 机器）$/);
  });
});

describe('the group card', () => {
  it('shows the five largest groups with their accepted share, then 其余 N 个', async () => {
    const brains = ['A', 'B', 'C', 'D', 'E', 'F', 'G'];
    const rs = brains.flatMap((b, i) => Array.from({ length: 8 - i }, (_, j) => run(`${b}${j}`, result(), {
      sent_at: at(0), stage: j === 0 ? 'closed' : j === 1 ? 'stopped' : 'accepted', why: j === 0 ? 'discarded' : undefined,
      project_agent: { ...GENERAL, brain: b },
    })));
    vi.mocked(swarmOutService.runs).mockResolvedValue({ runs: rs, asks: [], errors: [] });
    render(<Page />);
    await screen.findByTestId('sh-week-share');
    const lines = screen.getAllByTestId('history-group');
    expect(lines.map((g) => g.dataset.group)).toEqual(['A', 'B', 'C', 'D', 'E']);
    // A: 8 runs, 6 accepted, 1 discarded, 1 stopped (counted as discarded)
    expect(within(lines[0]).getByTestId('history-group-share').textContent).toBe('75%');
    expect(lines[0].textContent).toContain('8');
    const more = screen.getByTestId('history-groups-more');
    expect(more.textContent).toContain('其余 2 个');
    fireEvent.click(more);
    expect(screen.getAllByTestId('history-group')).toHaveLength(7);
    // a new range starts with the five again
    fireEvent.click(within(screen.getByTestId('history-window')).getByText('30 天'));
    expect(screen.getAllByTestId('history-group')).toHaveLength(5);
  });
});

describe('需要看一眼的', () => {
  it('lists at most five discarded-or-stepped-in runs, newest first, the title without its taskei prefix', async () => {
    const rs = [
      run('n0', result(), { stage: 'accepted', sent_at: at(0, 1) }),                                     // fine: not listed
      run('n1', result(), { stage: 'accepted', sent_at: at(0, 2), person_decisions: 1, title: 'taskei#0b6f9c1e-2d4a-4e8b-9f3a-1c2d3e4f5a6b Fix the login' }),
      ...Array.from({ length: 6 }, (_, i) => run(`d${i}`, result(), { stage: i % 2 ? 'stopped' : 'closed', why: i % 2 ? undefined : 'discarded', sent_at: at(1 + i) })),
    ];
    vi.mocked(swarmOutService.runs).mockResolvedValue({ runs: rs, asks: [], errors: [] });
    render(<Page />);
    await screen.findByTestId('sh-week-share');
    const rows = screen.getAllByTestId('history-look-row');
    expect(rows.map((r) => r.dataset.id)).toEqual([rs[1], ...rs.slice(2, 6)].map((r) => r.dispatch_id));
    expect(rows[0].textContent).toContain('Fix the login');
    expect(rows[0].textContent).not.toContain('taskei#');
    expect(rows[0].textContent).toContain('介入 1 次');
    expect(rows[1].textContent).toContain('已丢弃');
    expect(rows[2].textContent).toContain('已停止');
    expect(rows[0].textContent).toContain('explorer');
    // a row opens the run's page
    fireEvent.click(rows[0]);
    expect(readRunPage().open?.id).toBe(rs[1].dispatch_id);
  });

  it('its count is of all that need a look, also while only five are listed', async () => {
    vi.mocked(swarmOutService.runs).mockResolvedValue({ runs: Array.from({ length: 7 }, (_, i) => run(`x${i}`, result(), { stage: 'closed', why: 'discarded', sent_at: at(0, 1 + i) })), asks: [], errors: [] });
    render(<Page />);
    expect(await screen.findAllByTestId('history-look-row')).toHaveLength(5);
    expect(screen.getByTestId('history-look').querySelector('.lk-count')!.textContent).toBe('7');
  });

  it('with nothing to look at: one muted line and the same link', async () => {
    vi.mocked(swarmOutService.runs).mockResolvedValue({ runs: [run('ok', result(), { stage: 'accepted', sent_at: at(0) })], asks: [], errors: [] });
    render(<Page />);
    expect((await screen.findByTestId('history-look-none')).textContent).toBe('没有需要看一眼的');
    expect(screen.getByTestId('history-show-all').textContent).toContain('查看全部 1 件');
  });
});
