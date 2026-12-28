/**
 * The Runs view of Swarm Out drawn (../../RunBoard inside ../../SwarmOutDashboard). Questions:
 *  - does the first line say first whether the person has to do anything, with the numbers the
 *    lists have and the nav's key shows, and never "nothing" of what was not read;
 *  - is what waits first, the first one large, answered in place and on the page once;
 *  - is the first moving task whole and are the later ones only what moves;
 *  - do the pipelines in chats show their stage, open their card and lead to their chat;
 *  - while nothing runs, are the machines there (a cell opens the settings) with what finished
 *    last; is a machine that cannot take work named with the way to fix it;
 *  - is what was done by day, searchable, with what is older on demand;
 *  - does every old way in land on what it names: history, pipelines, a run, a Brain, settings;
 *  - without an AWS account, does the setup guide come first and nothing of this machine hide?
 */
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import i18n from '../../../../i18n';
import { ApiError } from '../../../../services/api';
import { swarmOutService, type SwarmOutFleet, type SwarmOutRuns } from '../../../../services/swarmOut';
import { goSwarmOut, publishSwarmOutAsks } from '../../../../stores/mainPlaceStore';
import { BRAIN_TARGET, setOverlayTarget } from '../../../../utils/overlayTarget';
import { useSwarmOutCounts } from '../../../layout/navBadges';
import { NOW, at, ghost, pkg, plan, run } from '../../list/__tests__/testRuns';
import { resetRunPage } from '../../run/openRunPage';
import { _resetSharedPolls } from '../../runsPoll';
import { SwarmOutDashboard } from '../../SwarmOutDashboard';
import { AGAIN_MS } from '../ReadNote';
import { analytics, answer, ask, asking, ended, fleet, local, localAsks, localDone, localStopped, machine, one, result, words } from './homeRuns';

const get = vi.hoisted(() => ({ analytics: vi.fn(), account: vi.fn(), going: vi.fn() }));
vi.mock('../../../../services/swarmOut', () => {
  const never = () => new Promise(() => {});
  const svc: Record<string, unknown> = { runs: vi.fn(), plans: vi.fn(), fleet: vi.fn(), answer: vi.fn(async () => undefined) };
  return { swarmOutService: new Proxy(svc, { get: (o, k: string) => (k in o ? o[k] : (o[k] = vi.fn(never))) }) };
});
vi.mock('../../../../services/pipelines', () => ({ pipelinesService: { fetchAnalytics: () => get.analytics() } }));
vi.mock('../../../../services/awsAccount', () => ({
  awsAccountService: { get: () => get.account(), elasticStatus: () => new Promise(() => {}) }, problemOf: () => ({ kind: 'error', message: '' }) }));
vi.mock('../../../../services/chat', () => ({ chatService: { shortTitles: async (ids: string[]) => Object.fromEntries(ids.map((i) => [i, `chat of ${i}`])) } }));
vi.mock('../../../layout/continueInSession', () => ({ continueInSession: (...a: unknown[]) => get.going(...a) }));
vi.mock('../../../awsAccount/ConnectAccount', () => ({ default: ({ onConnected }: { onConnected: (v: unknown) => void }) => (
  <button type="button" data-testid="connect-flow" onClick={() => onConnected({ state: 'connected' })} />) }));
vi.mock('../../run/RunPage', () => ({ RunPage: ({ open }: { open: { id: string; order: string[] } }) => <div data-testid="pop" data-order={open.order.join()}>{open.id}</div> }));
vi.mock('../../../layout/PipelineRunCard', () => ({ PipelineRunCard: ({ id }: { id: string }) => <div data-testid="pop-local">{id}</div> }));

const svc = vi.mocked(swarmOutService);
beforeAll(async () => { await i18n.changeLanguage('en'); });
beforeEach(() => {
  _resetSharedPolls(); resetRunPage();
  svc.plans.mockResolvedValue([]);
  svc.fleet.mockResolvedValue(fleet());
  get.analytics.mockResolvedValue(analytics({}));
  get.account.mockResolvedValue({ state: 'connected' });
  get.going.mockResolvedValue(true);
});
afterEach(() => { cleanup(); publishSwarmOutAsks(false); vi.clearAllMocks(); });

let lastClient: QueryClient;
const client = () => (lastClient = new QueryClient({ defaultOptions: { queries: { retry: false } } }));
async function show(data: SwarmOutRuns | Error | null, rows: ReturnType<typeof analytics> | Error | null = analytics({}), at_: SwarmOutFleet = fleet(machine('explorer'))) {
  if (data instanceof Error) svc.runs.mockRejectedValue(data); else svc.runs.mockImplementation(() => (data ? Promise.resolve(data) : new Promise(() => {})));
  if (rows instanceof Error) get.analytics.mockRejectedValue(rows); else get.analytics.mockImplementation(() => (rows ? Promise.resolve(rows) : new Promise(() => {})));
  svc.fleet.mockResolvedValue(at_);
  const qc = client();
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
  render(<SwarmOutDashboard now={NOW} />, { wrapper });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return wrapper;
}
const first = () => words(screen.getByTestId('sh-first'));
const waits = () => screen.queryAllByTestId('sh-wait').map((e) => `${e.dataset.kind}:${e.dataset.key}`);
const rows = (el: HTMLElement = document.body) => within(el).queryAllByTestId('rl-run').map((e) => e.dataset.id ?? `#${e.dataset.n}`);
const done = () => screen.queryAllByTestId('rl-done').map((e) => e.dataset.id);

describe('the first line', () => {
  it('says the numbers the lists have and the nav shows, pipelines in chats and its own chat counted', async () => {
    publishSwarmOutAsks(true);
    const r = asking('a');
    const wrapper = await show(answer([r, one('go', 'running'), run('W1', 'running'), run('W2', 'awaiting')], [ask(r)]), analytics({ P: [local('l1'), localAsks('l2')] }));
    const nav = renderHook(() => useSwarmOutCounts(), { wrapper });
    await waitFor(() => expect(nav.result.current).toMatchObject({ waiting: 3, running: 3 }));
    expect(first()).toBe('3 wait for you3 others are running1 in your chats1 done, Swarm reviews and merges it');
    expect(waits()).toEqual(['run:a', 'local:l2', 'chat:chat']);
    expect(screen.getAllByTestId('rl-run').filter((e) => e.dataset.state === 'run').length + screen.getAllByTestId('sh-chat-run').length).toBe(3);
    // the other part of its number is one press away
    const seen = vi.spyOn(screen.getByTestId('sh-chats'), 'focus');
    fireEvent.click(screen.getByTestId('sh-to-chats'));
    expect(seen).toHaveBeenCalled();
  });

  it.each([
    ['nothing waits', [one('a', 'running')], '1 running, nothing for you to do1 on a Hive'],
    ['only what is back', [one('a', 'awaiting')], '1 with Swarm, nothing for you to do1 done, Swarm reviews and merges it'],
    ['nothing at all', [], 'Nothing is running1 machine can take workto send something out, say it in the chat beside this'],
  ] as const)('%s', async (_what, runs, said) => {
    await show(answer([...runs]));
    expect(first()).toBe(said);
  });

  it('never says nothing of what was not read: reading, failed, or half of it', async () => {
    await show(null, null);
    expect(first()).toBe('Reading what runs…');
    expect(screen.queryByTestId('so-idle-hero')).toBeNull();
    cleanup(); _resetSharedPolls();
    await show(new Error('down'), new Error('down'));
    expect(first()).toBe("Can't read what runs now");
    expect(within(screen.getByTestId('sh-runs-failed')).getByRole('button', { name: /try again/i })).toBeTruthy();
    cleanup(); _resetSharedPolls();
    await show(answer([one('a', 'running')]), new ApiError({ code: 'X', message: 'bad window' } as never, 400));
    expect(first()).toBe('1 running1 on a Hivethe rest could not be read');
    expect(screen.getByTestId('sh-rows-failed').textContent).toContain('(HTTP 400)');
    cleanup(); _resetSharedPolls();
    await show(answer([]), null);
    expect(first()).not.toContain('Nothing');
    expect(screen.queryByTestId('sh-done-none')).toBeNull();
  });

  it('says which machines\' questions could not be read', async () => {
    await show(answer([], [], { errors: ["could not read the questions of: Hive demo; elastic's run so_e76103ced4fa"] }));
    expect(screen.getByText(/^Can't read the questions of Hive demo, elastic's run/)).toBeTruthy();
  });

  it('a pipeline read that fails after it once answered: the numbers stay, said to be the last ones, and claim nothing', async () => {
    await show(answer([]), analytics({}));
    expect(first()).toContain('Nothing is running');
    get.analytics.mockRejectedValue(new Error('down'));
    await act(async () => { await lastClient.refetchQueries(); });
    await waitFor(() => expect(first()).toBe("Can't read what runs now"));
    expect(screen.getByTestId('sh-rows-failed').textContent).toContain('these are as last read');
    expect(screen.getByTestId('so-idle-hero')).toBeTruthy();            // what was read stays on the page
  });

  it('a read that fails after it once answered claims no "nothing was done", and a refusal then keeps "as last read"', async () => {
    await show(answer([]), analytics({}));
    expect(screen.getByTestId('sh-done-none').textContent).toBe('Nothing has finished yet.');
    get.analytics.mockRejectedValue(new ApiError({ code: 'X', message: 'bad window' } as never, 400));
    await act(async () => { await lastClient.refetchQueries(); });
    await waitFor(() => expect(screen.getByTestId('sh-rows-failed').textContent).toContain('these are as last read'));
    expect(screen.queryByTestId('sh-done-none')).toBeNull();
  });

  it('plans that cannot be read are said, with a way to ask again, and the rest stands', async () => {
    svc.plans.mockRejectedValue(new Error('down'));
    await show(answer([one('a', 'running')]));
    expect(first()).toBe('1 running, nothing for you to do1 on a Hive');
    svc.plans.mockResolvedValue([]);
    await act(async () => { fireEvent.click(within(screen.getByTestId('sh-plans-failed')).getByRole('button')); });
    expect(screen.queryByTestId('sh-plans-failed')).toBeNull();
  });

  it('a failed read is read again on demand', async () => {
    await show(answer([]), new Error('down'));
    const again = within(screen.getByTestId('sh-rows-failed')).getByRole('button');
    again.focus();
    // it says it reads, also when that fails again
    await act(async () => { fireEvent.click(again); });
    expect([words(again), again.getAttribute('aria-busy')]).toEqual(['Loading…', 'true']);
    await waitFor(() => expect(words(again)).toBe('Try again'), { timeout: AGAIN_MS + 1000 });
    get.analytics.mockResolvedValue(analytics({ P: [local('l1')] }));
    await act(async () => { fireEvent.click(again); });
    expect(await screen.findByTestId('sh-chat-run')).toBeTruthy();
    expect(screen.queryByTestId('sh-rows-failed')).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(screen.getByTestId('place-title')));
  });
});

describe('the one tinted card', () => {
  const tinted = () => [...document.querySelectorAll<HTMLElement>('.lk-focus')].map((e) => [e.dataset.testid, e.dataset.hue]);

  it('is what waits first; else the task shown whole; else the machines; never two', async () => {
    const r = asking('a');
    await show(answer([r, one('b', 'running'), asking('c')], [ask(r)]), analytics({ P: [localAsks('q')] }));
    expect(tinted()).toEqual([['sh-wait', 'soon']]);
    cleanup(); _resetSharedPolls();
    await show(answer([one('back', 'awaiting'), one('go', 'running')]));
    expect(tinted()).toEqual([['rl-card', 'run']]);
    expect(document.querySelector('.lk-focus')!.textContent).toContain('job go');
    cleanup(); _resetSharedPolls();
    await show(answer([ended('e', 20)]));
    expect(tinted()).toEqual([['so-idle-hero', 'good']]);
    cleanup(); _resetSharedPolls();
    // Swarm Out's own chat asks while nothing runs: what waits, not the machines beside it
    publishSwarmOutAsks(true);
    await show(answer([ended('e', 20)]));
    expect(screen.getByTestId('so-idle-hero')).toBeTruthy();
    expect(tinted()).toEqual([['sh-wait', 'soon']]);
  });

  it('without an AWS account it is the setup guide', async () => {
    get.account.mockResolvedValue({ state: 'unconnected' });
    const r = asking('a');
    await show(answer([r, one('b', 'running')], [ask(r)]), analytics({ P: [localAsks('q')] }), fleet());
    expect(waits()).toEqual(['run:a', 'local:q']);
    expect(tinted()).toEqual([['swarm-out-hive-guide', '0']]);
  });
});

describe('what waits on the person', () => {
  it('says of which Brain, on which machine and since when', async () => {
    const r = asking('a', { hive: 'dev-1' });
    await show(answer([r], [ask(r)]), analytics({ P: [localAsks('q')] }), fleet(machine('dev-1', { alias: 'CloudDesk-1' })));
    const top = screen.getAllByTestId('sh-wait').map((c) => words(c.querySelector('.sh-wait-top')!));
    expect(top).toEqual(['Asks youBCloudDesk-110 min ago', 'Asks youPThis machine2 min ago']);
    expect(document.querySelector('[title="dev-1"]')).toBeTruthy();
  });

  it('is first and large, with its question, which is on the page once; an answer goes to its Hive', async () => {
    const r = asking('a'), q = ask(r);
    await show(answer([r, one('b', 'running'), asking('c')], [q]));
    // the longest waiting first
    expect(screen.getAllByTestId('sh-wait').map((c) => [c.dataset.key, c.dataset.first])).toEqual([['c', 'true'], ['a', undefined]]);
    const c = screen.getAllByTestId('sh-wait')[0];
    expect(screen.getByTestId('sh-waits').compareDocumentPosition(screen.getAllByTestId('rl-card')[0]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getAllByText('Which way for job a?')).toHaveLength(1);
    expect(screen.queryByTestId('rl-asks')).toBeNull();
    fireEvent.click(screen.getByText('left'));
    fireEvent.click(screen.getByRole('button', { name: 'Submit Answer' }));
    await waitFor(() => expect(svc.answer).toHaveBeenCalledWith(q, { answers: { 'Which way for job a?': 'left' } }));
    // its Hive says it waits and no question came: where to answer it
    expect(within(c).getByTestId('sh-wait-unasked')).toBeTruthy();
    fireEvent.click(within(c).getByTestId('sh-wait-open'));
    expect(screen.getByTestId('pop').textContent).toBe('c');
  });

  it('a decision on a run says what it is and leads there; a stuck one says Swarm tried', async () => {
    await show(answer([one('a', 'awaiting', { needs_person: true }), one('s', 'awaiting', { needs_person: true, stuck: true })]));
    const card = (id: string) => screen.getAllByTestId('sh-wait').find((e) => e.dataset.key === id)!;
    expect(within(card('a')).queryByTestId('sh-wait-stuck')).toBeNull();
    expect(within(card('s')).getByTestId('sh-wait-stuck').textContent).toBe(i18n.t('swarmOut.board.stuck'));
    fireEvent.click(within(card('a')).getByRole('button', { name: 'Decide' }));
    expect(screen.getByTestId('pop').textContent).toBe('a');
  });

  it('a pipeline of this machine leads to its card; one Swarm carries on is a line, not a wait', async () => {
    await show(answer([]), analytics({ P: [localAsks('q'), localStopped('s'), localStopped('lost', 'session_lost')] }));
    expect(waits()).toEqual(['local:q', 'local:s']);
    fireEvent.click(screen.getByRole('button', { name: 'See the question and answer' }));
    expect((await screen.findByTestId('pop-local')).textContent).toBe('q');
    expect(screen.queryByTestId('sh-still-run')).toBeNull();
    fireEvent.click(screen.getByTestId('sh-still'));
    expect(screen.getAllByTestId('sh-still-run').map((e) => e.dataset.id)).toEqual(['lost']);
  });

  it('questions of no listed run: which run, from where, what was left out, and no approve for a cut command', async () => {
    const a = (id: string, over: object) => ask(one(id, 'running', { session_id: `else-${id}` }), { kind: 'approval', command: 'rm -rf x <img src=x>', reason: 'clean', tool_name: 'Bash', ...over } as never);
    await show(answer([], [a('n', { dispatch_title: 'Fix login', truncated: true }), a('m', { dispatch_title: null, possible_dispatch_title: 'Maybe this' }), a('o', { dispatch_title: null })]));
    expect(screen.getAllByTestId('swarm-out-ask-source').map((e) => e.textContent)).toEqual(['Fix login', i18n.t('swarmOut.ask.maybe', { title: 'Maybe this' }), i18n.t('swarmOut.ask.otherSession')]);
    expect(document.querySelector('img')).toBeNull();                       // what a Hive wrote is text
    expect(within(screen.getAllByTestId('sh-wait')[0]).getByTestId('swarm-out-ask-truncated')).toBeTruthy();
    expect(within(screen.getAllByTestId('sh-wait')[0]).queryByText('Approve')).toBeNull();
    fireEvent.click(within(screen.getAllByTestId('sh-wait')[1]).getByText('Approve'));
    await waitFor(() => expect(svc.answer.mock.calls[0][1]).toEqual({ decision: 'approve' }));
  });

  it('a refused answer is shown with its reason and no controls, and is not counted', async () => {
    await show(answer([], [ask(one('x', 'running', { session_id: 'else' }), { refused: true, phase: 'refused', refused_reason: 'changed', chosen: 'left' } as never)]));
    expect(waits()).toEqual([]);
    const box = screen.getByTestId('so-on-hive-page');
    expect(within(box).getByTestId('swarm-out-ask-refused')).toBeTruthy();
    expect(within(box).queryByTestId('swarm-out-wait-submit')).toBeNull();
    expect(first()).not.toContain('wait');
  });
});

describe('the tasks with something going', () => {
  const runs = [run('W1', 'accepted'), run('W2', 'running'), run('W3', 'awaiting'), one('x', 'running', { sent_at: at(500), parent_run: 'run_p', wp: 'A' }), one('y', 'accepted', { parent_run: 'run_p', wp: 'B' })];
  const doc = { ...plan([pkg('W1', { state: 'done' }), pkg('W2'), pkg('W3'), ghost('W4', ['W2'])]), owner_title: 'Ship the parser' };

  it('the first is whole, the later ones only what moves; the first names the chat it came from', async () => {
    svc.plans.mockResolvedValue([doc] as never);
    await show(answer(runs));
    await waitFor(() => expect(screen.getAllByTestId('rl-card')[0].textContent).toContain('The work'));
    expect(svc.plans).toHaveBeenCalledWith({ scope: 'all' });
    const [a, b] = screen.getAllByTestId('rl-card');
    expect(rows(a)).toEqual(['so_W1', 'so_W2', 'so_W3', '#4']);
    expect(rows(b)).toEqual(['x']);
    expect(within(b).getByTestId('rl-fold')).toBeTruthy();
    expect(within(a).getByRole('heading', { level: 3 }).getAttribute('title')).toBe('from “Ship the parser”');
    // previous and next walk what moves, in the order shown
    fireEvent.click(within(a).getByText('job W2'));
    expect(screen.getByTestId('pop').dataset.order).toBe('so_W2,so_W3,x');
  });

  it('a row says what it does now from its Hive\'s own line, its whole name with no "taskei" token', async () => {
    await show(answer([one('a', 'running', { title: `taskei#0f8fad5b-d9cb-469f-a165-70867728950e ${'A very long name '.repeat(12)}`,
      live_stage: { run_id: 'r', stage: 'build', stages: ['plan', 'build', 'review'], at: null } as never, live_now: { text: null, tool: 'Edit', object: 'backend/x.py', checked_at: at(1) } as never })]));
    const row = screen.getByTestId('rl-run');
    expect(within(row).getByTestId('rl-now').textContent).toBe('Build 2/3 · editing x.py');
    expect(row.querySelector('.rl-name')!.textContent).toBe('A very long name '.repeat(12));
  });

  it('a package sent again is one row that says which try', async () => {
    const p = plan([pkg('W1', { dispatches: 2, dispatch_id: 'so_2', attempts: [{ dispatch_id: 'so_1' }, { dispatch_id: 'so_2' }] as never }), pkg('W2')]);
    svc.plans.mockResolvedValue([p]);
    await show(answer([run('W1', 'closed', { dispatch_id: 'so_1', sent_at: at(200) }), run('W1', 'running', { dispatch_id: 'so_2', sent_at: at(9) }), run('W2', 'running')]));
    expect(rows()).toEqual(['so_2', 'so_W2']);
    expect(screen.getByTestId('rl-try').textContent).toBe('try 2');
  });

  it('what was discarded says why; the one behind it will not run, and nobody is asked about it', async () => {
    svc.plans.mockResolvedValue([plan([pkg('W1', { state: 'closed', dropped: true, dropped_why: 'the parser covers it' }), pkg('W2'),
      ghost('W3', ['W1'], { state: 'upstream_closed', dropped: true, closed_upstream: ['W1'] })])]);
    await show(answer([run('W1', 'closed'), run('W2', 'running')]));
    await waitFor(() => expect(screen.getAllByTestId('rl-run').map((e) => e.dataset.state)).toEqual(['dropped', 'run', 'never']));
    expect(screen.getByTestId('rl-why').textContent).toBe('Discarded: the parser covers it');
    expect(first()).toBe('1 running, nothing for you to do1 on a Hive');
  });

  it('a plan with nothing running is one muted line that opens', async () => {
    svc.plans.mockResolvedValue([plan([pkg('W1', { state: 'done' }), ghost('W2', ['W1'], { state: 'ready' })])]);
    await show(answer([run('W1', 'accepted')]));
    fireEvent.click(within(await screen.findByTestId('rl-unsent')).getByRole('button'));
    expect(rows(screen.getByTestId('rl-unsent'))).toEqual(['#2']);
    expect(first()).toContain('Nothing is running');
  });
});

describe('in your chats', () => {
  it('its own stages, where it stands and for how long, its card, and the way to its chat', async () => {
    await show(answer([]), analytics({ P: [local('l1', { stages: [{ name: 'plan', status: 'completed', attempts: 1 }, { name: 'build', status: 'open', attempts: 2 }, { name: 'review', status: 'pending', attempts: null }] as never })] }));
    const row = screen.getByTestId('sh-chat-run');
    expect(within(row).getByTestId('rl-way').dataset.at).toBe('Build');
    expect([...row.querySelectorAll('.rl-step')].map((e) => `${e.textContent}:${(e as HTMLElement).dataset.step}`)).toEqual(['Plan:past', 'Build:here', 'Review:ahead']);
    expect(within(row).getByTestId('sh-chat-now').textContent).toBe('Build for 12 min · round 2');
    await waitFor(() => expect(row.textContent).toContain('In the chat “chat of chat-l1”'));
    fireEvent.click(within(row).getByTestId('sh-chat-go'));
    expect(get.going.mock.calls[0].slice(0, 2)).toEqual(['chat-l1', '']);
    expect(screen.queryByTestId('pop-local')).toBeNull();
    // the chat is gone: its card instead
    get.going.mockResolvedValue(false);
    await act(async () => { fireEvent.click(within(row).getByTestId('sh-chat-go')); });
    expect((await screen.findByTestId('pop-local')).textContent).toBe('l1');
  });

  it('a stage that is not recorded is not guessed', async () => {
    await show(answer([]), analytics({ P: [local('l1', { stage: null, stageTimeline: null } as never)] }));
    expect(screen.queryByTestId('sh-chat-now')).toBeNull();
    expect(document.querySelector('.rl-step[data-step="here"], .rl-bee')).toBeNull();
  });
});

describe('while nothing runs', () => {
  const FLEET = fleet(machine('hive-1', { alias: 'EC2' }), machine('dev-1', { carrier: 'ssh', alias: 'CloudDesk-1', saturated: true }), machine('off', { status: 'stopped', reachable: null }), machine('elastic', { carrier: 'agentcore', status: 'ready' }));

  it('the machines say in words what they can do, and each opens the settings; beside them what finished last', async () => {
    await show(answer([ended('new', 20), ended('old', 90)]), analytics({}), FLEET);
    const cells = screen.getAllByTestId('so-hex');
    expect(cells.map((c) => [c.dataset.name, c.dataset.tone, c.querySelector('span')!.textContent])).toEqual(
      [['EC2', 'ok', 'Free'], ['CloudDesk-1', 'attention', 'Busy'], ['off', 'unknown', 'Off'], ['Elastic Workers', 'ok', 'Free']]);
    expect(cells.every((c) => c.tagName === 'BUTTON' && !!c.getAttribute('aria-label'))).toBe(true);
    expect(screen.getByTestId('so-idle-last').textContent).toContain('job new');
    fireEvent.click(screen.getByTestId('so-idle-open'));
    expect(screen.getByTestId('pop').textContent).toBe('new');
    fireEvent.click(cells[0]);
    expect(screen.getByTestId('swarm-out-view').dataset.view).toBe('settings');
  });

  it('past seven machines the last cell counts the rest', async () => {
    await show(answer([]), analytics({}), fleet(...Array.from({ length: 9 }, (_x, i) => machine(`m${i}`))));
    expect(screen.getAllByTestId('so-hex').map((c) => c.dataset.name)).toEqual(['m0', 'm1', 'm2', 'm3', 'm4', 'm5', '+3']);
  });

  it('gives way as soon as something goes, also in a chat', async () => {
    await show(answer([]), analytics({ P: [local('l1')] }), FLEET);
    expect(screen.queryByTestId('so-idle-hero')).toBeNull();
  });

  it('a machine that cannot take work is named, with why and the way to fix it; others are not', async () => {
    await show(answer([one('a', 'running')]), analytics({}), fleet(machine('good'), machine('bad', { reachable: false }), machine('off', { status: 'stopped', reachable: null })));
    const bad = screen.getAllByTestId('sh-blocked-place');
    expect(bad.map((e) => [e.dataset.name, e.dataset.tone])).toEqual([['bad', 'error']]);
    fireEvent.click(within(bad[0]).getByRole('button', { name: 'Settings: bad' }));
    expect(screen.getByTestId('swarm-out-view').dataset.view).toBe('settings');
  });

  it('a failed read of the machines says so', async () => {
    svc.fleet.mockRejectedValue(new Error('down'));
    svc.runs.mockResolvedValue(answer([]));
    render(<SwarmOutDashboard now={NOW} />, { wrapper: ({ children }) => <QueryClientProvider client={client()}>{children}</QueryClientProvider> });
    expect((await screen.findByTestId('so-fleet-failed')).textContent).toContain("Can't read");
    // with a way to ask again
    svc.fleet.mockResolvedValue(fleet(machine('m1')));
    await act(async () => { fireEvent.click(within(screen.getByTestId('so-fleet-failed')).getByRole('button', { name: 'Try again' })); });
    await waitFor(() => expect(screen.queryByTestId('so-fleet-failed')).toBeNull());
  });
});

describe('what was done', () => {
  const DAY = 60 * 24;
  it('by day, a pipeline of this machine among them; a click opens each; older ones on demand and by search', async () => {
    await show(answer([ended('a', 60), ended('y', DAY + 60), ended('w', DAY * 6), ended('v', DAY * 20, { title: 'an old parser too' }), ended('m', DAY * 40, { title: 'the old parser' })]), analytics({ P: [localDone('l1', 90)] }));
    expect(done()).toEqual(['a', 'l1', 'y']);
    expect([...document.querySelectorAll('.rl-day')].map((e) => e.textContent)).toEqual(['Today 2 tasks', 'Yesterday 1 task']);
    fireEvent.click(screen.getAllByTestId('rl-done')[1]);
    expect((await screen.findByTestId('pop-local')).textContent).toBe('l1');
    fireEvent.click(screen.getByTestId('sh-earlier'));
    expect(done()).toEqual(['a', 'l1', 'y', 'w', 'v', 'm']);
    expect(screen.queryByTestId('sh-earlier')).toBeNull();
    // the button is gone: focus is on the first of what it brought
    expect((document.activeElement as HTMLElement).dataset.id).toBe('w');
    // the search looks through everything, whatever its age
    // the days stand in the section's one card, not in a card inside it
    expect(screen.getByTestId('sh-done').querySelectorAll('.lk-card')).toHaveLength(1);
    fireEvent.change(within(screen.getByTestId('sh-done')).getByRole('searchbox'), { target: { value: 'OLD parser' } });
    expect(done()).toEqual(['v', 'm']);
    fireEvent.change(within(screen.getByTestId('sh-done')).getByRole('searchbox'), { target: { value: 'nope' } });
    expect(screen.getByTestId('sh-done-none').textContent).toBe('Nothing done has that name.');
  });

  it('a task of several runs opens in place to them; one with nothing taken says how it ended', async () => {
    svc.plans.mockResolvedValue([{ ...plan([pkg('W1', { state: 'done' }), pkg('W2', { state: 'done' })]), done: true }]);
    await show(answer([run('W1', 'accepted'), run('W2', 'accepted'), one('off', 'closed', { why: 'expired', result: result(9) })]));
    const row = (await screen.findAllByTestId('rl-done')).find((e) => e.textContent?.includes('The work'))!;
    expect(row.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(row);
    expect(rows()).toEqual(['so_W1', 'so_W2']);
    expect(screen.getAllByTestId('rl-done').find((e) => e.dataset.id === 'off')!.textContent).toContain('Expired');
  });
});

describe('the ways in', () => {
  const pipe = ended('hp', 120, { result: result(120, { pipeline: { run_id: 'run_hp' } }) });
  const go = async (view: Parameters<typeof goSwarmOut>[0]) => { await act(async () => { goSwarmOut(view); await new Promise((r) => setTimeout(r, 0)); }); };

  it('the bar has two views; history opens the last 7 days, settings the settings', async () => {
    await show(answer([ended('a', 60)]));
    expect(within(screen.getByTestId('swarm-out-views')).getAllByRole('button').map((b) => b.textContent)).toEqual(['Runs', 'Settings']);
    expect(screen.queryByTestId('swarm-out-history')).toBeNull();
    await go('history');
    expect(screen.getByTestId('swarm-out-history')).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByTestId('sh-week-line'));
    await go('settings');
    expect(screen.getByTestId('swarm-out-view').dataset.view).toBe('settings');
    // by hand the view opens as it is: no link is followed again
    fireEvent.click(screen.getByTestId('swarm-out-view-run'));
    expect(screen.queryByTestId('swarm-out-history')).toBeNull();
  });

  it('pipelines keeps the tasks and what was done to pipelines, says so, and never hides what waits', async () => {
    const r = asking('a');
    await show(answer([r, one('go', 'running'), ended('b', 60), pipe], [ask(r)]), analytics({ P: [localDone('l1', 90)] }));
    await go('pipelines');
    expect(screen.getByTestId('sh-only').textContent).toContain('Only pipelines are shown. 2 other tasks are hidden.');
    expect(done()).toEqual(['l1', 'hp']);
    expect(rows()).toEqual([]);
    expect(waits()).toEqual(['run:a']);
    expect(first()).toContain('1 waits for you');
    fireEvent.click(within(screen.getByTestId('sh-only')).getByRole('button'));
    expect(done()).toEqual(['b', 'l1', 'hp']);
    expect(rows()).toEqual(['go', 'a']);
  });

  it('what is kept out is counted, pipelines in chats too, and the way to them shows them again', async () => {
    await show(answer([pipe]), analytics({ P: [local('l1')] }));
    await go('pipelines');
    fireEvent.click(within(screen.getByTestId('sh-done')).getByTestId('pipeline-where-hive'));
    expect(screen.queryByTestId('sh-chats')).toBeNull();
    expect(screen.getByTestId('sh-only').textContent).toContain('1 other task is hidden.');
    fireEvent.click(screen.getByTestId('sh-to-chats'));
    expect(document.activeElement).toBe(screen.getByTestId('sh-chats'));
    expect(screen.queryByTestId('sh-only')).toBeNull();
  });

  it('the evaluation has its own choice while the page shows everything', async () => {
    await show(answer([ended('a', 60)]), analytics({ P: [localDone('l1', 90)] }));
    fireEvent.click(screen.getByTestId('sh-week-line'));
    fireEvent.click(screen.getByTestId('sh-week-tab-eval'));
    fireEvent.click(screen.getByTestId('pipeline-where-hive'));
    expect(screen.queryByTestId('sh-only')).toBeNull();
    expect(done()).toEqual(['a', 'l1']);
  });

  it('the evaluation counts its Brains over the runs it evaluates; one of longer ago is in neither', async () => {
    const old = localDone('l0', 50 * 24 * 60);
    await show(answer([]), analytics({ P: [localDone('l1', 90), old], Q: [localDone('l2', 95)] }));
    fireEvent.click(screen.getByTestId('sh-week-line'));
    fireEvent.click(screen.getByTestId('sh-week-tab-eval'));
    expect([...screen.getByTestId('pipeline-brain-filter').querySelectorAll('option')].map((o) => o.textContent)).toEqual(['Brain: all', 'P (1)', 'Q (1)']);
  });

  it('while the Hives\' runs cannot be read the pipeline evaluation still opens', async () => {
    await show(new Error('down'), analytics({ P: [localDone('l1', 90)] }));
    fireEvent.click(screen.getByTestId('sh-week-line'));
    expect(screen.getByTestId('sh-week-open').textContent).toContain("can't be read now");
    fireEvent.click(screen.getByTestId('sh-week-tab-eval'));
    expect(await screen.findByTestId('pipeline-eval')).toBeTruthy();
  });

  it('focus is where the person was led, never lost with the control they pressed', async () => {
    await show(answer([pipe]), analytics({}), fleet(machine('m1')));
    fireEvent.click(screen.getAllByTestId('so-hex')[0]);
    expect(document.activeElement).toBe(screen.getByTestId('place-title'));
    expect(screen.getByTestId('swarm-out-view').dataset.view).toBe('settings');
    const seen: unknown[] = [];
    Element.prototype.scrollIntoView = function into(this: Element) { seen.push(this.getAttribute('data-testid')); };
    await go('settings');
    expect(seen).toContain('place-title');
    await go('pipelines');
    expect(document.activeElement).toBe(screen.getByTestId('sh-only'));
    expect(seen).toContain('sh-only');
    delete (Element.prototype as { scrollIntoView?: unknown }).scrollIntoView;
    fireEvent.click(within(screen.getByTestId('sh-only')).getByRole('button'));
    expect(document.activeElement).toBe(screen.getByTestId('place-title'));
  });

  it('a link to a run opens it: a Hive\'s by its dispatch or its pipeline, else one of this machine', async () => {
    await show(answer([pipe]), analytics({ P: [localDone('run_l1', 90)] }));
    setOverlayTarget('pipeline', 'run_hp');
    await go('pipelines');
    expect(screen.getByTestId('pop').textContent).toBe('hp');
    setOverlayTarget('pipeline', 'run_l1');
    await go('pipelines');
    expect((await screen.findByTestId('pop-local')).textContent).toBe('run_l1');
  });

  it('a Brain\'s runs: only its pipelines, by where they ran too', async () => {
    await show(answer([pipe]), analytics({ P: [localDone('l1', 90)], Q: [localDone('l2', 95)] }));
    setOverlayTarget('pipeline', `${BRAIN_TARGET}Q`);
    await go('pipelines');
    expect(done()).toEqual(['l2']);
    expect(screen.getByTestId('sh-only').textContent).toContain('Only the pipelines of Q are shown.');
    fireEvent.change(screen.getByTestId('pipeline-brain-filter'), { target: { value: '' } });
    fireEvent.click(screen.getByTestId('pipeline-where-hive'));
    expect(done()).toEqual(['hp']);
  });
});

describe('without an AWS account', () => {
  it('the guide is first, and the pipelines of this machine stay reachable', async () => {
    get.account.mockResolvedValue({ state: 'unconnected' });
    await show(answer([]), analytics({ P: [localAsks('q')] }), fleet());
    const guide = screen.getByTestId('swarm-out-hive-guide');
    expect(guide.compareDocumentPosition(screen.getByTestId('sh-first')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(waits()).toEqual(['local:q']);
    expect(screen.queryByTestId('so-idle-hero')).toBeNull();
    cleanup(); _resetSharedPolls();
    // nothing of this machine either: only the guide
    await show(answer([]), analytics({}), fleet());
    expect(screen.getByTestId('swarm-out-hive-guide')).toBeTruthy();
    expect(screen.queryByTestId('sh-first')).toBeNull();
  });

  it('what waits in the chat beside is said under the guide too', async () => {
    get.account.mockResolvedValue({ state: 'unconnected' });
    publishSwarmOutAsks(true);
    await show(answer([]), analytics({}), fleet());
    expect(waits()).toEqual(['chat:chat']);
  });

  it('the account is connected right there, never in the App\'s Settings; then the page is whole', async () => {
    get.account.mockResolvedValue({ state: 'unconnected' });
    const left = vi.fn();
    window.addEventListener('swarm:open-settings', left);
    await show(answer([]), analytics({}), fleet());
    fireEvent.click(screen.getByTestId('swarm-out-connect-account'));
    fireEvent.click(screen.getByTestId('connect-flow'));
    window.removeEventListener('swarm:open-settings', left);
    expect(left).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.queryByTestId('swarm-out-hive-guide')).toBeNull());
    expect(first()).toContain('Nothing is running');
  });

  it('a failed account read is not "no account"', async () => {
    get.account.mockRejectedValue(new Error('down'));
    await show(answer([]));
    expect(screen.queryByTestId('swarm-out-hive-guide')).toBeNull();
  });
});
