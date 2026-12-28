/**
 * The Needs You page (../NeedsPage): one number from one read, the first thing large and the
 * next one up after a decision with the focus on it, what is said when nothing is to be decided,
 * what Swarm carries itself, and the two ids that open it.
 */
import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { answers, calls, item, queue, routes, sent, todo, waiting } from './backend';

vi.mock('../../../../services/api', async (orig) => ({ ...(await orig<Record<string, unknown>>()), default: (await import('./backend')).http }));
let swarmOut = { waiting: 0, running: 0, known: true };
vi.mock('../../../swarm-out/useSwarmOutActivity', () => ({ useSwarmOutActivity: () => swarmOut }));
vi.mock('../../../file-viewer/FileViewer', () => ({ default: ({ initialFile }: { initialFile: { filePath: string } }) => <div data-testid="viewer">{initialFile.filePath}</div> }));
const getSession = vi.fn();
vi.mock('../../../../services/chat', async (orig) => ({ ...(await orig<Record<string, unknown>>()), chatService: { getSession: (id: string) => getSession(id) } }));

import { ApiError } from '../../../../services/api';
import { personCount } from '../../../../hooks/useAttentionQueue';
import type { AttentionResult } from '../../../../services/attention';
import { overlayQuery } from '../../../layout/overlayQueries';
import { setOverlayCtxBridge } from '../../../layout/overlayRegistry';
import { end, open, start, words } from './harness';

const esc = (id: string, over = {}) => item(`escalation:${id}`, 'escalation', { kind: 'escalation', project: 'P', escalation_id: id,
  options: [{ id: '0', label: 'SQLite' }, { id: '1', label: 'Postgres' }], recommended: '1' }, { brain: 'P', title: 'Answer a question', summary: `Which store for ${id}?`, ...over });
const agent = (id: string, auto: unknown = null, over = {}) => item(id, 'job', { kind: 'job' }, { handler: 'agent', title: 'A job keeps failing', summary: `scan ${id}`, detail: 'timeout', auto, ...over });
const title = () => screen.getByTestId('place-title').textContent;
const heads = () => screen.queryAllByTestId('needs-you-head').map((x) => x.textContent);
const shownCount = () => screen.queryAllByTestId('needs-you-card').length + screen.queryAllByTestId('needs-you-peek').length;

beforeEach(async () => { swarmOut = { waiting: 0, running: 0, known: true }; getSession.mockReset(); setOverlayCtxBridge({}); await start(); });
afterEach(() => { cleanup(); end(); });

describe('one number', () => {
  it('the first line, what is listed and the nav come from one read; a ToDo to confirm is in it', async () => {
    routes['GET /attention'] = queue(esc('a'), waiting('t1'), esc('b'), agent('g1'));
    routes['GET /todos'] = [todo('t1', { review_state: 'completed' }), todo('t2')];
    const { qc } = open();
    expect(await screen.findByText('3 things for you to decide')).toBeTruthy();
    expect(shownCount()).toBe(3);
    expect(personCount(qc.getQueryData(overlayQuery.needsYou().queryKey) as AttentionResult)).toBe(3);
    // the one to confirm is something to decide, not a line of the person's list
    await screen.findByText('todo t2');
    expect(within(screen.getByTestId('own-list')).queryByText('todo t1')).toBeNull();
    expect(sent('GET', '/attention')).toHaveLength(1);
  });

  it('a decision takes it out of the number at once, before the queue was read again', async () => {
    let again: (v: unknown) => void = () => undefined;
    routes['GET /attention'] = answers(queue(esc('a'), esc('b')), new Promise((r) => { again = r; }));
    routes['POST /escalations/P/a/decide'] = {};
    const { qc } = open();
    await screen.findByText('2 things for you to decide');
    fireEvent.click(screen.getAllByTestId('needs-you-option')[1]);
    expect(await screen.findByText('1 thing for you to decide')).toBeTruthy();
    expect(personCount(qc.getQueryData(overlayQuery.needsYou().queryKey) as AttentionResult)).toBe(1);
    await act(async () => { again(queue(esc('b'))); });
    expect(heads()).toEqual(['Which store for b?']);
  });

  it('hundreds: eight are listed under the large one and every other can be reached', async () => {
    routes['GET /attention'] = queue(...Array.from({ length: 120 }, (_, i) => esc(`e${i}`)));
    open();
    await screen.findByText('120 things for you to decide');
    expect(shownCount()).toBe(9);
    fireEvent.click(screen.getByTestId('needs-you-all'));
    expect(shownCount()).toBe(120);
    expect(document.activeElement).toBe(screen.getAllByTestId('needs-you-peek')[8]);
  });
});

describe('the large one', () => {
  it('the next one comes up after a decision, with the focus on it, then the first line', async () => {
    routes['GET /attention'] = answers(queue(esc('a'), esc('b'), esc('c')), queue(esc('a'), esc('c')), queue(esc('a')), queue());
    for (const id of ['a', 'b', 'c']) routes[`POST /escalations/P/${id}/decide`] = {};
    open();
    fireEvent.click((await screen.findAllByTestId('needs-you-peek'))[0]);
    expect(heads()).toEqual(['Which store for b?']);
    await waitFor(() => expect(document.activeElement).toBe(screen.getByTestId('needs-you-head')));
    const decide = () => { const b = screen.getAllByTestId('needs-you-option')[0]; b.focus(); fireEvent.click(b); };
    decide();                       // the one after it, not the first again
    await waitFor(() => expect(heads()).toEqual(['Which store for c?']));
    await waitFor(() => expect(document.activeElement).toBe(screen.getByTestId('needs-you-head')));
    decide();                       // it was the last: the first
    await waitFor(() => expect(heads()).toEqual(['Which store for a?']));
    decide();
    await waitFor(() => expect(title()).toBe('All decided'));
    expect(document.activeElement).toBe(screen.getByTestId('place-title'));
  });

  it('the second click of a double click decides nothing of the item that came up', async () => {
    routes['GET /attention'] = answers(queue(esc('a'), esc('b')), queue(esc('b')));
    routes['POST /escalations/P/a/decide'] = {}; routes['POST /escalations/P/b/decide'] = {};
    open();
    await screen.findByText('2 things for you to decide');
    fireEvent.click(screen.getAllByTestId('needs-you-option')[1], { detail: 1 });
    await waitFor(() => expect(heads()).toEqual(['Which store for b?']));
    fireEvent.click(screen.getAllByTestId('needs-you-option')[1], { detail: 2 });
    expect(sent('POST', '/escalations/P/b/decide')).toHaveLength(0);
    fireEvent.click(screen.getAllByTestId('needs-you-option')[1], { detail: 1 });
    await waitFor(() => expect(sent('POST', '/escalations/P/b/decide')).toHaveLength(1));
  });

  it('what is typed elsewhere keeps the focus when the queue changes', async () => {
    routes['GET /attention'] = answers(queue(esc('a'), esc('b')), queue(esc('b')));
    const { qc } = open();
    await screen.findByText('2 things for you to decide');
    screen.getByTestId('todo-line').focus();
    await act(async () => { await qc.invalidateQueries({ queryKey: ['overlay', 'needs-you'] }); });
    expect(heads()).toEqual(['Which store for b?']);
    expect(document.activeElement).toBe(screen.getByTestId('todo-line'));
  });

  it('one its source took away moves nothing while the person is not at it', async () => {
    routes['GET /attention'] = answers(queue(esc('a'), esc('b')), queue(esc('b')), queue());
    const { qc } = open();
    await screen.findByText('2 things for you to decide');
    const read = () => act(async () => { await qc.invalidateQueries({ queryKey: ['overlay', 'needs-you'] }); });
    await read();
    expect(heads()).toEqual(['Which store for b?']);
    expect(document.activeElement).toBe(document.body);
    screen.getAllByTestId('needs-you-option')[0].focus();          // now they are
    await read();
    await waitFor(() => expect(document.activeElement).toBe(screen.getByTestId('place-title')));
  });

  it('nor does it once they scrolled away from it, though the focus was last there', async () => {
    routes['GET /attention'] = answers(queue(esc('a'), esc('b')), queue(esc('b')));
    const { qc } = open();
    await screen.findByText('2 things for you to decide');
    screen.getByTestId('needs-you-head').focus();
    const box = (top: number, height: number) => ({ top, bottom: top + height, height }) as DOMRect;
    screen.getByTestId('needs-you-mine').getBoundingClientRect = () => box(-2000, 900);
    await act(async () => { await qc.invalidateQueries({ queryKey: ['overlay', 'needs-you'] }); });
    expect(heads()).toEqual(['Which store for b?']);
    expect(document.activeElement).toBe(document.body);
  });

  it('one that has no verbs of its own goes to a chat now, or into its input; the page stays when no chat took it', async () => {
    routes['GET /attention'] = queue(item('x', 'ingestion', { kind: 'other' }, { title: 'T', summary: 'S', detail: 'why' }));
    const { dispatchPrompt, close, view } = open();
    fireEvent.click(await screen.findByTestId('needs-you-send'));
    expect(dispatchPrompt).toHaveBeenLastCalledWith('prompt of x', { autoSend: true });
    fireEvent.click(screen.getByTestId('needs-you-ask-swarm'));
    expect(dispatchPrompt).toHaveBeenLastCalledWith('prompt of x', { autoSend: false });
    expect(close).toHaveBeenCalledTimes(2);
    const stay = vi.fn();
    view({ dispatchPrompt: () => false, close: stay });
    fireEvent.click(screen.getByTestId('needs-you-send'));
    expect(stay).not.toHaveBeenCalled();
    expect(screen.getByTestId('needs-you-missed').textContent).toMatch(/open one and try again/);
  });

  it('Settings takes the page’s place (no close after it); Swarm Out’s settings close it', async () => {
    const show = vi.fn(); const seen: string[] = [];
    const on = (e: Event) => seen.push(e.type);
    ['swarm:open-settings', 'swarm:open-swarm-out-settings'].forEach((n) => window.addEventListener(n, on));
    setOverlayCtxBridge({ showSwarmOut: show });
    routes['GET /attention'] = queue(item('acc', 'aws_account', { kind: 'aws_account', settings_tab: 'aws-account' }), item('ssh', 'swarm_out', { kind: 'swarm_out', view: 'settings' }));
    const { close } = open();
    expect(words(await screen.findByTestId('needs-you-open'))).toBe('Open the settings page');
    fireEvent.click(screen.getByTestId('needs-you-open'));
    expect(close).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('needs-you-peek'));
    expect(words(screen.getByTestId('needs-you-open'))).toBe('Open Swarm Out');
    fireEvent.click(screen.getByTestId('needs-you-open'));
    expect(close).toHaveBeenCalledTimes(1);
    expect(seen).toEqual(['swarm:open-settings', 'swarm:open-swarm-out-settings']);
    ['swarm:open-settings', 'swarm:open-swarm-out-settings'].forEach((n) => window.removeEventListener(n, on));
  });

  it('one Swarm hands over says why it needs the person, what was tried, and leads to its session', async () => {
    routes['GET /attention'] = queue(agent('g', { state: 'person', at: null, note: 'n', session_id: 'sess-2', attempts: 3, reason: 'account' },
      { handler: 'person', detail: 'Swarm tried this 3 times: «the token was revoked»' }));
    getSession.mockResolvedValue({ id: 'sess-2' });
    const { resumeSession, close } = open();
    expect((await screen.findByTestId('needs-you-kind')).textContent).toBe('Sign in or account');
    expect(screen.getByTestId('needs-you-why').textContent).toContain('the token was revoked');
    fireEvent.click(screen.getByTestId('needs-you-auto-session'));
    await waitFor(() => expect(resumeSession).toHaveBeenCalledWith({ id: 'sess-2' }));
    expect(close).toHaveBeenCalledTimes(1);
    getSession.mockRejectedValueOnce(new Error('down'));
    fireEvent.click(screen.getByTestId('needs-you-auto-session'));
    expect((await screen.findByTestId('needs-you-missed')).textContent).toBe('Could not open that conversation. Try again.');
    getSession.mockRejectedValue(new ApiError({ code: 'SESSION_NOT_FOUND', message: 'm' }, 404));
    fireEvent.click(screen.getByTestId('needs-you-auto-session'));
    await waitFor(() => expect(screen.getByTestId('needs-you-missed').textContent).toBe('That conversation is not there any more.'));
    expect(close).toHaveBeenCalledTimes(1);
  });

  it('a ToDo the queue newly asks about is read again, once, so what was done is said', async () => {
    routes['GET /attention'] = answers(queue(), queue(waiting('t1')));
    routes['GET /todos/t1/attachments'] = { attachments: [] };
    routes['GET /todos'] = answers([todo('t1')], [todo('t1', { review_state: 'completed', description: 'the ticket is bought' })]);
    const { qc } = open();
    await screen.findByText('todo t1');
    await act(async () => { await qc.invalidateQueries({ queryKey: ['overlay', 'needs-you'] }); });
    await waitFor(() => expect(screen.getByTestId('needs-you-card').textContent).toContain('the ticket is bought'));
    expect(sent('GET', '/todos')).toHaveLength(2);
  });
});

describe('nothing to decide', () => {
  it('is only said once every count was read', async () => {
    swarmOut = { waiting: 0, running: 0, known: false };
    const { view } = open();
    expect(await screen.findByText('Nothing to decide here')).toBeTruthy();
    swarmOut = { waiting: 0, running: 0, known: true };
    view({});
    await waitFor(() => expect(title()).toBe('Nothing for you to decide'));
    expect(screen.queryByTestId('needs-you-elsewhere')).toBeNull();
  });

  it('says how many wait in Bots, one line per Bot that has something, each leading there', async () => {
    const row = (id: string, attention_count: number, waits: Record<string, number>, over = {}) => ({ id, kind: 'bot', group: 'work', name: id, status: 'online', status_reason: '', status_code: 'online',
      status_params: {}, attention_count, last_wake_at: null, waits, fresh: 0, ...over });
    routes['GET /bots/attention-count'] = { bots: [{ id: 'inbox', attention_count: 6 }, { id: 'cr', attention_count: 12 }, { id: 'quiet', attention_count: 0 }] };
    routes['GET /bots/roster'] = { bots: [row('inbox', 6, { due: 6 }), row('cr', 12, { approve: 2, unfixed: 10 }), row('quiet', 0, {})], channels_readable: true };
    const seen: unknown[] = [];
    const on = (e: Event) => seen.push((e as CustomEvent).detail.bot);
    window.addEventListener('swarm:open-bot', on);
    const { openBots } = open();
    expect(words(await screen.findByTestId('needs-you-elsewhere-bots'))).toMatch(/^18things wait for you in BotsGo to Bots/);
    fireEvent.click(await screen.findByTestId('needs-you-bot-cr'));
    window.removeEventListener('swarm:open-bot', on);
    expect(seen).toEqual(['cr']);
    expect(screen.getByTestId('needs-you-bot-cr').textContent).toContain('2 ready to approve');
    expect(screen.queryByTestId('needs-you-bot-quiet')).toBeNull();
    fireEvent.click(screen.getByTestId('needs-you-open-bots'));
    expect(openBots).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId('needs-you-elsewhere-swarmOut')).toBeNull();
  });

  it('the Bots’ own list is not read while something is to be decided; a list that fails keeps the number', async () => {
    routes['GET /bots/attention-count'] = { bots: [{ id: 'cr', attention_count: 2 }] };
    swarmOut = { waiting: 3, running: 0, known: true };
    routes['GET /attention'] = answers(queue(esc('a')), queue());
    routes['POST /escalations/P/a/decide'] = {};
    open();
    expect(words(await screen.findByTestId('needs-you-also-bots'))).toBe('2 more in Bots');
    expect(words(screen.getByTestId('needs-you-also-swarm-out'))).toBe('3 more in Swarm Out');
    expect(sent('GET', '/bots/roster')).toHaveLength(0);
    fireEvent.click(screen.getAllByTestId('needs-you-option')[0]);
    await waitFor(() => expect(sent('GET', '/bots/roster').length).toBeGreaterThan(0));
    expect(words(screen.getByTestId('needs-you-elsewhere-bots'))).toMatch(/^2things/);
    expect(words(screen.getByTestId('needs-you-elsewhere-swarmOut'))).toMatch(/^3things wait for you in Swarm Out/);
    // one tinted card a page
    expect(document.querySelectorAll('.lk-focus')).toHaveLength(1);
  });
});

describe('reading', () => {
  it('a first read that fails says so; trying again shows what waits', async () => {
    routes['GET /attention'] = answers(new Error('down'), queue(esc('a')));
    open();
    fireEvent.click(await screen.findByTestId('needyou-load-retry'));
    expect(await screen.findByText('Which store for a?')).toBeTruthy();
    expect(sent('GET', '/attention')).toHaveLength(2);
  });

  it('while it reads, it does not say that nothing waits', () => {
    routes['GET /attention'] = new Promise(() => undefined);
    open();
    expect(title()).toBe('Reading what waits for you…');
    expect(screen.getByTestId('needs-you-loading')).toBeTruthy();
  });

  it('opened again soon, it shows what it knew and asks nothing', async () => {
    routes['GET /attention'] = queue(esc('a'));
    const first = open();
    await screen.findByText('Which store for a?');
    first.unmount();
    calls.length = 0;
    open({}, first.qc);
    expect(screen.getByText('Which store for a?')).toBeTruthy();
    expect(sent('GET', '/attention')).toHaveLength(0);
  });
});

describe('what asks nothing of the person', () => {
  const auto = (state: string, over = {}) => ({ state, at: null, note: '', session_id: null, attempts: 0, reason: null, ...over });
  it('Swarm’s own work is one count, listed once asked for, with its state, tries and note, and no button', async () => {
    routes['GET /attention'] = queue(agent('a', auto('running', { attempts: 1 })), agent('b', auto('not_resolved', { attempts: 3, note: 'could not finish it' })), agent('c'),
      agent('d', auto('resolved', { note: 'learned 2' })));
    open();
    const chip = await screen.findByTestId('needs-quiet-swarm');
    expect(words(chip)).toBe('Swarm is handling3');
    expect(screen.queryByTestId('needs-you-swarm-row')).toBeNull();
    fireEvent.click(chip);
    const rows = screen.getAllByTestId('needs-you-swarm-row');
    expect(rows.map((r) => within(r).getByTestId('needs-you-auto').dataset.state)).toEqual(['running', 'not_resolved', 'queued']);
    expect(rows[1].textContent).toContain('3 attempts');
    expect(rows[1].textContent).toContain('could not finish it');
    expect(rows[2].textContent).toContain('timeout');
    rows.forEach((r) => expect(within(r).queryByRole('button')).toBeNull());
    fireEvent.click(screen.getByTestId('needs-quiet-handled'));
    expect(screen.getByTestId('needs-you-swarm-row').textContent).toContain('learned 2');
  });

  it('a fixed one whose count is behind says when it clears, not that it is over', async () => {
    routes['GET /attention'] = queue(agent('a', auto('resolved', { note: 'fixed', clears_at: '2027-01-01T14:36:00+00:00' })));
    open();
    fireEvent.click(await screen.findByTestId('needs-quiet-handled'));
    expect(screen.getByTestId('needs-you-auto').textContent).toMatch(/Fixed, clears by \w+ \d/);
  });

  it('what the person decided is under "handled", in the words of the button', async () => {
    routes['GET /attention'] = answers(queue(esc('a')), queue());
    routes['POST /escalations/P/a/decide'] = {};
    open();
    fireEvent.click((await screen.findAllByTestId('needs-you-option'))[1]);
    fireEvent.click(await screen.findByTestId('needs-quiet-handled'));
    expect(screen.getByTestId('needs-you-decided').textContent).toMatch(/Which store for a\?You: Postgres/);
  });
});

describe('the two ids', () => {
  it('todo opens it at the person’s own list, ready to type in; needs-you does not take the focus there', async () => {
    routes['GET /attention'] = queue(esc('a'));
    const { view } = open();
    await screen.findByText('Which store for a?');
    expect(document.activeElement).not.toBe(screen.getByTestId('todo-line'));
    view({ at: 'todo' });
    expect(document.activeElement).toBe(screen.getByTestId('todo-line'));
  });

  it('asked for again while it is open, the list is ready again', async () => {
    open({ at: 'todo' });
    await screen.findByTestId('todo-none');
    act(() => { (document.activeElement as HTMLElement).blur(); });
    act(() => { window.dispatchEvent(new CustomEvent('swarm:show-todo')); });
    expect(document.activeElement).toBe(screen.getByTestId('todo-line'));
  });
});
