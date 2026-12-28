/**
 * A run's page (docs/design/2026-12-28-swarm-out-and-settings.md "A run's page, and its session
 * beside it"), the store that says which is open, and what both frames of a run share.
 *
 * Questions:
 *  - is a run opened from the board a page in the list's place, and the list as it was after?
 *  - does the page say its task, which run of it, and its way (without Merge for a document)?
 *  - in which order is a running, a waiting and an ended run read; does each try say why it was
 *    sent back?
 *  - are words not sent and an answer half given never left without the question?
 *  - does a letter pressed outside the page (a chat beside it) give no command?
 *  - what does it say while loading, when the read failed, when the run is gone?
 *  - does the pop-up still close for a file opened from it when the browser runs microtasks
 *    between the listeners of one click?
 */
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { swarmOutService, type DispatchPlanView, type SwarmOutAction, type SwarmOutAsk, type SwarmOutRun } from '../../../services/swarmOut';
import i18n from '../../../i18n';
import { OpenSessionContext } from '../openSession';
import { clearDrafts } from '../runDrafts';
import { RunOverlay } from '../RunOverlay';
import { _resetSharedPolls } from '../runsPoll';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ComponentProps } from 'react';
import { SwarmOutDashboard } from '../SwarmOutDashboard';
import { setOverlayTarget, takeOverlayTarget } from '../../../utils/overlayTarget';
import { goSwarmOut } from '../../../stores/mainPlaceStore';
import type { RunSession } from './runSession';
import { closeRunPage, holdRunPage, leaveRunPage, openRunPage, readRunPage, resetRunPage } from './openRunPage';

vi.mock('../../../services/swarmOut', () => ({
  swarmOutService: {
    runs: vi.fn(), fleet: vi.fn(), plans: vi.fn(), result: vi.fn(), owner: vi.fn(), swarmRun: vi.fn(), refresh: vi.fn(), stop: vi.fn(), discard: vi.fn(),
    accept: vi.fn(), rerun: vi.fn(), rerunSending: vi.fn(), answer: vi.fn(), returnFile: vi.fn(), returnPrepare: vi.fn(),
  },
}));
vi.mock('../../../services/pipelines', () => ({ pipelinesService: { fetchAnalytics: async () => ({ runs: [] }) } }));
vi.mock('../../../services/awsAccount', () => ({ awsAccountService: { get: () => new Promise(() => {}), elasticStatus: () => new Promise(() => {}) }, problemOf: () => ({}) }));
const svc = vi.mocked(swarmOutService);

const NOW = Date.parse('2026-12-28T05:00:00Z');
const at = (min: number) => new Date(NOW - min * 60_000).toISOString();
const A = (key: SwarmOutAction['key'], primary = false, variant?: SwarmOutAction['variant']): SwarmOutAction => ({ key, primary, ...(variant ? { variant } : {}) });
const run = (id: string, over: Partial<SwarmOutRun> = {}): SwarmOutRun => ({
  dispatch_id: id, hive_id: 'h', hive: 'explorer', session_id: `s-${id}`, title: `W${id.slice(1)} · part ${id}`, origin: 'swarm-out', sent_at: at(60), state: 'running', state_reason: 'streaming',
  stage: 'running', why: null, needs_person: false, actions: [A('stop', true), A('open_session'), A('discard')], owner_session: 'app-1', plan: 'pl_1', wp: `W${id.slice(1)}`, brief: 'Do the part.',
  project_agent: { brain: 'Widget', mode: 'code-change', revision: 'r1', profile: 'full', acceptance: 'tests pass', returns: 'commits' },
  result: null, settle: { code: 'none', why_not: ['verdict'], settled: null },
  live_stage: { run_id: 'run_x', stage: 'build', stages: ['evaluate', 'build', 'test'], at: null }, live_now: null, ...over,
}) as SwarmOutRun;
const RESULT = { ended: 'completed', provisional: false, ended_at: at(10), turns: 1, active_s: 600, tokens: null, cost_usd: 3, cost_partial: false, checks: null, pipeline: null, report: 'It is done.', report_chars: 11, kinds: ['code'],
  work: { repos: [], files: [], changes: [], files_omitted: 0, human: { approved: 0, denied: 0, unanswered: 0, answered_questions: 0, said: 0 }, steps: { total: 3, failed: 0, agents: 0, by_tool: {} } } } as unknown as NonNullable<SwarmOutRun['result']>;
const ENDED: Partial<SwarmOutRun> = { state: 'stopped', state_reason: 'idle', stage: 'awaiting', live_stage: null, result: RESULT, actions: [A('accept', true, 'verdict'), A('rerun'), A('open_session'), A('discard')], settle: { code: 'waiting', why_not: ['verdict'], settled: null } };
const ask = { kind: 'question', hive: 'explorer', hive_id: 'h', session_id: 's-d2', request_id: 'q1', asked_at: at(5), phase: 'waiting',
  questions: [{ question: 'Which port?', header: 'p', multiSelect: false, options: [{ label: '80', description: '' }, { label: '81', description: '' }] }] } as unknown as SwarmOutAsk;
const pkg = (n: number, id: string | null, over: object = {}) => ({ wp: `W${n}`, title: `part d${n}`, after: [], layer: 0, dispatches: 1, sent: !!id, state: id ? 'sent' : 'waiting', dispatch_id: id, seconds: null,
  attempts: id ? [{ dispatch_id: id, sent_at: at(60), hive: 'explorer', stage: 'running', ended: null }] : [], ...over });
const PLAN = { kind: 'plan', plan: 'pl_1', title: 'The whole task', owner: 'app-1', done: false, ready: [], notes: [], text: '', layers: [], longest: { chain: [], seconds: 0 },
  packages: [pkg(1, 'd1'), pkg(2, 'd2'), pkg(3, null)] } as unknown as DispatchPlanView;

let runs: SwarmOutRun[] = [];
const queries = new QueryClient({ defaultOptions: { queries: { retry: false } } });
const Page = (p: ComponentProps<typeof SwarmOutDashboard>) => <QueryClientProvider client={queries}><SwarmOutDashboard {...p} /></QueryClientProvider>;
const open = async (id: string, order?: string[]) => {
  render(<Page now={NOW} onOpenSession={vi.fn()} />);
  await screen.findAllByTestId('rl-run');
  await act(async () => { openRunPage(id, order); });
  const page = screen.getByTestId('run-page');
  await waitFor(() => expect(svc.result).toHaveBeenCalled());
  await act(async () => { await Promise.resolve(); });
  return page;
};
/** the page's parts, top to bottom, by their test id */
const order = (page: HTMLElement, ids: string[]) => {
  const all = [...page.querySelectorAll<HTMLElement>('[data-testid]')].map((x) => x.dataset.testid!);
  return ids.map((x) => all.indexOf(x));
};
const ascending = (ns: number[]) => { expect(ns.every((n) => n >= 0), String(ns)).toBe(true); expect([...ns].sort((a, b) => a - b)).toEqual(ns); };

beforeAll(async () => { await i18n.changeLanguage('en'); });
beforeEach(() => {
  vi.resetAllMocks(); resetRunPage(); clearDrafts(); _resetSharedPolls();
  runs = [run('d1'), run('d2')];
  svc.runs.mockImplementation(async () => ({ runs, asks: [ask], errors: [] }));
  svc.fleet.mockResolvedValue({ hives: [], running: 0 });
  svc.plans.mockResolvedValue([PLAN]);
  svc.owner.mockResolvedValue(null);
  svc.result.mockImplementation(async (id) => ({ dispatch_id: id, record: { result: runs.find((r) => r.dispatch_id === id)?.result ?? null }, host_answers: [], decisions: [] }) as never);
});
afterEach(cleanup);

describe('the store', () => {
  it('keeps the order a run is walked in, when it is opened again without one', () => {
    openRunPage('a', ['a', 'b'], 'records');
    openRunPage('b');
    expect(readRunPage().open).toEqual({ id: 'b', order: ['a', 'b'], walk: 'records' });
    openRunPage('z');
    expect(readRunPage().open?.order).toEqual(['z']);
  });

  it('while something is not sent, nothing replaces or closes it before the person says so', () => {
    openRunPage('a', ['a', 'b']);
    holdRunPage(true);
    expect(openRunPage('b')).toBe(false);
    expect(closeRunPage()).toBe(false);
    const went = vi.fn();
    expect(leaveRunPage(went)).toBe(false);
    expect(readRunPage().open?.id).toBe('a');
    expect(went).not.toHaveBeenCalled();
    holdRunPage(false);
    expect(closeRunPage()).toBe(true);
    // nothing open: nothing to ask about
    holdRunPage(true);
    expect(openRunPage('b')).toBe(true);
  });
});

describe('the page', () => {
  it('opens from the board in the list\'s place, with its task and its number in the plan; back gives the list as it was', async () => {
    render(<Page now={NOW} />);
    const title = (await screen.findAllByTestId('rl-row')).find((x) => x.textContent!.includes('part d2'))!;
    title.focus();
    await act(async () => { fireEvent.click(title); });
    const page = screen.getByTestId('run-page');
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(screen.getByTestId('so-run-board').closest('.hidden')).not.toBeNull();
    expect(document.activeElement).toBe(page);
    await waitFor(() => expect(within(page).getByTestId('run-page-task').textContent).toBe('The whole task'));
    expect(within(page).getByTestId('run-page-position').textContent).toBe('Run 2 of 3');
    expect(within(page).getByTestId('run-page-title').textContent).toBe('part d2');       // never the plan's id
    expect(page.textContent).not.toContain('W2');
    fireEvent.click(within(page).getByTestId('run-page-back'));
    expect(screen.queryByTestId('run-page')).toBeNull();
    expect(screen.getByTestId('so-run-board').closest('.hidden')).toBeNull();
    expect(document.activeElement).toBe(title);
  });

  it('opened from the history, settling a record closes the page, never on to the next record', async () => {
    runs = [run('d1', { ...ENDED, plan: null, wp: null }), run('d2', { ...ENDED, plan: null, wp: null })];
    svc.plans.mockResolvedValue([]);
    svc.accept.mockResolvedValue({} as never);
    render(<Page now={NOW} onOpenSession={vi.fn()} />);
    await act(async () => { openRunPage('d1', ['d1', 'd2'], 'records'); });
    await waitFor(() => expect((screen.getByTestId('swarm-out-cmd-accept') as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByTestId('swarm-out-cmd-accept'));
    await waitFor(() => expect(readRunPage().open).toBeNull());
    expect(svc.accept).toHaveBeenCalledTimes(1);
  });

  it('a run opened with no order is walked with the runs of its task', async () => {
    const page = await open('d1');
    fireEvent.click(await within(page).findByTestId('run-page-next'));
    expect(readRunPage().open?.id).toBe('d2');
    // the task ends here: no way round to its first, and the button says so
    expect(within(page).getByTestId('run-page-next').getAttribute('aria-disabled')).toBe('true');
    fireEvent.click(within(page).getByTestId('run-page-next'));
    fireEvent.keyDown(page, { key: 'j' });
    expect(readRunPage().open?.id).toBe('d2');
    fireEvent.keyDown(page, { key: 'k' });
    expect(readRunPage().open?.id).toBe('d1');
  });

  it('previous and next go by the number shown, whatever list it was opened from; settled, that list goes on', async () => {
    runs = [run('d1', ENDED), run('d2', ENDED), run('d7', { ...ENDED, plan: undefined, wp: undefined, title: 'alone' })];
    svc.discard.mockResolvedValue(undefined as never);
    const page = await open('d1', ['d7', 'd1']);
    await waitFor(() => expect(within(page).getByTestId('run-page-position').textContent).toBe('Run 1 of 3'));
    expect(within(page).getByTestId('run-page-previous').getAttribute('aria-disabled')).toBe('true');
    fireEvent.click(within(page).getByTestId('run-page-next'));
    expect(within(page).getByTestId('run-page-position').textContent).toBe('Run 2 of 3');
    fireEvent.click(within(page).getByTestId('swarm-out-cmd-discard'));
    await act(async () => { fireEvent.click(within(page).getByTestId('swarm-out-review-submit')); });
    expect(readRunPage().open).toMatchObject({ id: 'd7', order: ['d7', 'd1'] });
  });

  it('opened with no order, a settled run is followed by an open one of its task, never by one that is done', async () => {
    runs = [run('d1', { ...ENDED, stage: 'accepted', settle: { code: 'landed', why_not: [], settled: { at: at(1), outcome: 'passed', released: true } } }), run('d2', ENDED)];
    svc.discard.mockResolvedValue(undefined as never);
    const page = await open('d2');
    await within(page).findByTestId('run-page-previous');
    fireEvent.click(within(page).getByTestId('swarm-out-cmd-discard'));
    await act(async () => { fireEvent.click(within(page).getByTestId('swarm-out-review-submit')); });
    expect(readRunPage().open).toBeNull();
  });

  it('a running run: its state and commands on one card, what it was asked, how far it is', async () => {
    const page = await open('d1');
    ascending(order(page, ['run-page-way', 'swarm-out-review-stage', 'swarm-out-command-panel', 'swarm-out-card-ask', 'swarm-out-card-stages', 'swarm-out-card-track']));
    expect(within(page).getByTestId('swarm-out-review-stage').contains(within(page).getByTestId('swarm-out-command-panel'))).toBe(true);
    expect(within(page).getByTestId('swarm-out-review-stage').dataset.hue).toBe('run');
    expect(within(page).queryByTestId('swarm-out-cmd-open_session')).toBeNull();            // in the head
    expect(within(page).getByTestId('run-page-session')).toBeTruthy();
  });

  it('one that waits: the question on that card, before its commands and anything else', async () => {
    runs = [run('d1'), run('d2', { state: 'waiting', stage: 'needs_answer', needs_person: true, live_stage: null, actions: [A('answer', false, 'hint'), A('stop'), A('open_session')] })];
    const page = await open('d2');
    ascending(order(page, ['swarm-out-review-stage', 'swarm-out-review-waits', 'swarm-out-command-panel', 'swarm-out-card-ask', 'swarm-out-card-track']));
    expect(within(page).getByTestId('swarm-out-review-stage').contains(within(page).getByTestId('swarm-out-review-waits'))).toBe(true);
    // its answer is the page's main button then, not the way to its session
    expect(within(page).getByTestId('run-page-session').dataset.main).toBeUndefined();
  });

  it('one that ended: its result, then every try and why it was sent back; what it was asked at the side', async () => {
    runs = [run('d1'), run('d2', ENDED)];
    svc.result.mockResolvedValue({ dispatch_id: 'd2', record: { result: RESULT }, host_answers: [], decisions: [
      { at: at(40), by: 'agent', decision: 'rerun', why: 'the search says nothing when it fails' }, { at: at(35), by: 'agent', decision: 'rerun', why: 'x', failed: true },
      { at: at(30), by: 'person', decision: 'rerun', why: '' }] } as never);
    const page = await open('d2');
    await within(page).findByTestId('run-page-tries');
    ascending(order(page, ['swarm-out-review-stage', 'swarm-out-command-panel', 'swarm-out-review-report', 'run-page-tries', 'swarm-out-card-track', 'swarm-out-card-ask']));
    expect(within(page).getByTestId('run-page-session').dataset.main).toBe('true');
    expect(within(page).getAllByTestId('run-page-try').map((x) => x.textContent)).toEqual([
      expect.stringContaining('Swarm sent it back: the search says nothing when it fails'), expect.stringContaining('You sent it back'), expect.stringContaining('Awaiting acceptance')]);
  });

  it('a piece of work sent again: the earlier run is a try of it', async () => {
    runs = [run('d1'), run('d2', ENDED), run('d0', { ...ENDED, stage: 'closed', why: 'discarded', wp: 'W2', sent_at: at(200) })];
    svc.plans.mockResolvedValue([{ ...PLAN, packages: [pkg(1, 'd1'), pkg(2, 'd2', { attempts: [{ dispatch_id: 'd0', sent_at: at(200), hive: 'explorer', stage: 'closed', ended: at(100) }, { dispatch_id: 'd2', sent_at: at(60), hive: 'explorer', stage: 'awaiting', ended: null }] })] } as unknown as DispatchPlanView]);
    const page = await open('d2');
    await within(page).findByTestId('run-page-tries');
    expect(within(page).getAllByTestId('run-page-try')[0].textContent).toContain('Discarded');
    expect(within(page).getAllByTestId('run-page-try')).toHaveLength(2);
  });

  it('its way: five steps, four for a document, all passed once done, none for a discarded run', async () => {
    const steps = () => screen.queryAllByTestId('run-page-way').flatMap((w) => [w.querySelector<HTMLElement>('[data-testid=rl-way]')!].flatMap((x) => [x.dataset.state, x.dataset.at, ...[...x.querySelectorAll<HTMLElement>('.rl-step')].map((i) => i.dataset.step)]));
    runs = [run('d1'), run('d2', { ...ENDED, project_agent: { ...run('d2').project_agent!, returns: 'document' }, funnel: { gates: [], current: 'review', ask: null, reruns: 0 } }),
      run('d3', { ...ENDED, stage: 'accepted', settle: { code: 'landed', why_not: [], settled: { at: at(1), outcome: 'passed', released: true } } }), run('d4', { ...ENDED, stage: 'closed', why: 'discarded' })];
    await open('d1', ['d1', 'd2', 'd3', 'd4']);
    expect(steps()).toEqual(['run', 'hive', 'past', 'here', 'ahead', 'ahead', 'ahead']);
    act(() => { openRunPage('d2'); });
    expect(steps()).toEqual(['review', 'review', 'past', 'past', 'past', 'here']);
    act(() => { openRunPage('d3'); });
    expect(steps()).toEqual(['merged', 'end', 'past', 'past', 'past', 'past', 'past']);
    act(() => { openRunPage('d4'); });
    expect(steps()).toEqual([]);
  });

  it('a letter pressed in the chat beside it, or with the focus nowhere, is no command; on the page it is', async () => {
    svc.stop.mockResolvedValue(undefined as never);
    const page = await open('d1', ['d1', 'd2']);
    fireEvent.keyDown(document.body, { key: 's' });
    fireEvent.keyDown(document.body, { key: 'j' });
    expect(svc.stop).not.toHaveBeenCalled();
    expect(readRunPage().open?.id).toBe('d1');
    await act(async () => { fireEvent.keyDown(page, { key: 's' }); });
    expect(svc.stop).toHaveBeenCalledWith('d1');
  });

  it('words not sent: another run and the way back ask first; Stay keeps them, Leave goes on', async () => {
    runs = [run('d1', ENDED), run('d2')];
    const page = await open('d1', ['d1', 'd2']);
    fireEvent.click(within(page).getByTestId('swarm-out-cmd-rerun'));
    fireEvent.click(within(page).getByTestId('run-page-next'));                            // the box is empty: nothing to ask
    expect(readRunPage().open?.id).toBe('d2');
    act(() => { openRunPage('d1'); });
    fireEvent.click(within(page).getByTestId('swarm-out-cmd-rerun'));
    fireEvent.change(within(page).getByTestId('swarm-out-review-box'), { target: { value: 'say it failed' } });
    fireEvent.click(within(page).getByTestId('run-page-next'));
    expect((await screen.findByRole('dialog')).textContent).toContain('“part d1”');           // named as on the page
    fireEvent.click(within(await screen.findByRole('dialog')).getByText('Keep it open'));
    expect(readRunPage().open?.id).toBe('d1');
    expect((within(page).getByTestId('swarm-out-review-box') as HTMLTextAreaElement).value).toBe('say it failed');
    // a view of the bar is a way out too
    fireEvent.click(screen.getByTestId('swarm-out-view-settings'));
    expect(screen.getByTestId('run-page')).toBeTruthy();
    fireEvent.click(within(await screen.findByRole('dialog')).getByText('Leave'));
    expect(screen.queryByTestId('run-page')).toBeNull();
    expect(screen.getByTestId('swarm-out-view').dataset.view).toBe('settings');
    // and the words wait in their box
    act(() => { openRunPage('d1'); });
    fireEvent.click(await screen.findByTestId('swarm-out-cmd-rerun'));
    expect((screen.getByTestId('swarm-out-review-box') as HTMLTextAreaElement).value).toBe('say it failed');
  });

  it('an answer half given is held too', async () => {
    runs = [run('d1'), run('d2', { state: 'waiting', stage: 'needs_answer', needs_person: true, actions: [A('answer', false, 'hint')] })];
    const page = await open('d2', ['d2', 'd1']);
    fireEvent.click(within(within(page).getByTestId('swarm-out-review-waits')).getByText('81'));
    fireEvent.click(within(page).getByTestId('run-page-back'));
    fireEvent.click(within(await screen.findByRole('dialog')).getByText('Keep it open'));
    expect(readRunPage().open?.id).toBe('d2');
    expect(readRunPage().asking).toBeNull();
    // and Escape is a way out like it, not a dead key
    fireEvent.keyDown(page, { key: 'Escape' });
    expect(readRunPage().asking).not.toBeNull();
  });

  it('Escape: the box, the record, then the page', async () => {
    runs = [run('d1', ENDED), run('d2')];
    const page = await open('d1');
    fireEvent.click(within(page).getByTestId('swarm-out-review-tab-cost'));
    fireEvent.click(within(page).getByTestId('swarm-out-cmd-rerun'));
    fireEvent.keyDown(page, { key: 'Escape' });
    expect(within(page).queryByTestId('swarm-out-review-box')).toBeNull();
    expect(within(page).getByTestId('swarm-out-review-record')).toBeTruthy();
    fireEvent.keyDown(page, { key: 'Escape' });
    expect(within(page).queryByTestId('swarm-out-review-record')).toBeNull();
    fireEvent.keyDown(page, { key: 'Escape' });
    expect(screen.queryByTestId('run-page')).toBeNull();
  });

  it('settled: the next run, and the page closes after the last', async () => {
    runs = [run('d1', ENDED), run('d2', ENDED)];
    svc.discard.mockResolvedValue(undefined as never);
    const page = await open('d1', ['d1', 'd2']);
    const discard = async () => {
      fireEvent.click(within(page).getByTestId('swarm-out-cmd-discard'));
      // words that went out with the command are not words left behind
      fireEvent.change(within(page).getByTestId('swarm-out-review-box'), { target: { value: 'not needed' } });
      within(page).getByTestId('swarm-out-review-submit').focus();
      await act(async () => { fireEvent.click(within(page).getByTestId('swarm-out-review-submit')); });
    };
    await discard();
    expect(readRunPage()).toMatchObject({ open: { id: 'd2', order: ['d2'] }, asking: null });
    expect(document.activeElement).toBe(page);                 // its keys go on working
    await discard();
    expect(readRunPage()).toEqual({ open: null, asking: null });
  });

  it('settled while its session holds a draft: it says so and stays, and moving on later leaves it out', async () => {
    runs = [run('d1', ENDED), run('d2', ENDED)];
    svc.discard.mockResolvedValue(undefined as never);
    let draft = true;
    const session: RunSession = { sid: 's-d1', holdsDraft: () => draft, leave: vi.fn(), showFile: vi.fn(), closeFile: () => false };
    render(<Page now={NOW} onOpenSession={vi.fn()} session={session} />);
    const page = await screen.findByTestId('run-page');
    await act(async () => { openRunPage('d1', ['d1', 'd2']); });
    fireEvent.click(await within(page).findByTestId('swarm-out-cmd-discard'));
    await act(async () => { fireEvent.click(within(page).getByTestId('swarm-out-review-submit')); });
    expect(readRunPage().open).toMatchObject({ id: 'd1', order: ['d1', 'd2'] });
    draft = false;
    fireEvent.click(within(page).getByTestId('run-page-next'));
    expect(readRunPage().open).toMatchObject({ id: 'd2', order: ['d2'] });
  });

  it('it never takes the focus from a message box beside it', async () => {
    const { container } = render(<><textarea aria-label="chat" /><Page now={NOW} /></>);
    await screen.findAllByTestId('rl-run');
    const chat = container.querySelector('textarea')!;
    chat.focus();
    await act(async () => { openRunPage('d1'); });
    expect(document.activeElement).toBe(chat);
  });

  it('closed, a page opened from a chat gives the focus to the list, not to a button that is not on screen', async () => {
    const { container } = render(<><button type="button">in a chat</button><Page now={NOW} /></>);
    await screen.findAllByTestId('rl-run');
    container.querySelector('button')!.focus();
    await act(async () => { openRunPage('d1'); });
    expect(document.activeElement).toBe(screen.getByTestId('run-page'));
    await act(async () => { fireEvent.click(screen.getByTestId('run-page-back')); });
    await act(async () => { await new Promise((ok) => setTimeout(ok, 0)); });
    expect(document.activeElement).toBe(screen.getByTestId('swarm-out-view'));
  });

  it('a link to a pipeline run the person did not follow is not followed later', async () => {
    await open('d1');
    holdRunPage(true);
    setOverlayTarget('pipeline', 'run_1');
    act(() => goSwarmOut('pipelines'));
    fireEvent.click(within(await screen.findByRole('dialog')).getByText('Keep it open'));
    expect(takeOverlayTarget('pipeline')).toBeUndefined();
  });

  it('off screen it stays as it is and stops asking who answers for the run', async () => {
    const view = render(<Page now={NOW} />);
    await screen.findAllByTestId('rl-run');
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      await act(async () => { openRunPage('d1'); });
      view.rerender(<Page now={NOW} hidden />);
      const before = svc.owner.mock.calls.length;
      await act(async () => { await vi.advanceTimersByTimeAsync(20_000); });
      expect(svc.owner.mock.calls.length).toBe(before);
      expect(screen.getByTestId('run-page')).toBeTruthy();
    } finally { vi.useRealTimers(); }
  });

  it('loading, a read that failed (tried again), and a run that is gone each say so', async () => {
    let fail: (e: Error) => void = () => {};
    svc.runs.mockImplementation(() => new Promise((_ok, no) => { fail = no; }));
    openRunPage('d1');
    render(<Page now={NOW} />);
    const page = screen.getByTestId('run-page');
    expect(within(page).getByRole('status').textContent).toBe('Loading…');
    await act(async () => { fail(new Error('down')); });
    await waitFor(() => expect(within(page).getByTestId('run-page-none').dataset.why).toBe('failed'), { timeout: 5000 });
    svc.runs.mockImplementation(async () => ({ runs: [], asks: [], errors: [] }));
    await act(async () => { fireEvent.click(within(page).getByRole('button', { name: 'Try again' })); });
    await waitFor(() => expect(within(page).getByTestId('run-page-none').dataset.why).toBe('gone'));
    fireEvent.keyDown(page, { key: 'Escape' });
    expect(screen.queryByTestId('run-page')).toBeNull();
  });
});

describe('the pop-up', () => {
  it('steps aside for a file opened by a click inside it, also when microtasks run between a click\'s listeners', async () => {
    const r = run('d1', { ...ENDED, result: { ...RESULT, work: { ...RESULT.work, files: [{ path: 'Outputs/a.md', local: '/w/a.md' }] } } as never });
    runs = [r];
    const onClose = vi.fn();
    render(<OpenSessionContext.Provider value={vi.fn()}><RunOverlay runs={[r]} asks={[]} order={['d1']} id="d1" now={NOW} onSelect={vi.fn()} onClose={onClose} onReload={vi.fn()} /></OpenSessionContext.Provider>);
    const dialog = screen.getByRole('dialog');
    await within(dialog).findByTestId('swarm-out-review-file');
    // a browser: the capture listeners, a microtask, then the button's own
    const props = Object.entries(dialog).find(([k]) => k.startsWith('__reactProps'))![1] as { onClickCapture: () => void; onKeyDownCapture: () => void };
    expect(props.onKeyDownCapture).toBe(props.onClickCapture);      // Enter on a file's name is a click
    props.onClickCapture();
    await Promise.resolve();
    document.dispatchEvent(new CustomEvent('swarm:open-file', { detail: { path: '/w/a.md', by: 'agent' } }));
    expect(onClose).not.toHaveBeenCalled();
    document.dispatchEvent(new CustomEvent('swarm:open-file', { detail: { path: '/w/a.md' } }));
    expect(onClose).toHaveBeenCalledTimes(1);
    await new Promise((ok) => setTimeout(ok, 5));
    document.dispatchEvent(new CustomEvent('swarm:open-file', { detail: { path: '/w/b.md' } }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
