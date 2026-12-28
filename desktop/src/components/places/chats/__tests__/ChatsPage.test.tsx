/**
 * All Chats (../ChatsPage; docs/design/2026-12-27-places.md): the latest chat as a card, the
 * others by day, the search and
 * the sentence it found, one chat to read, and what must never happen: a chat resumed by
 * reading it, anything asked for a row that is not on screen, a file that takes the page away.
 *
 * The services are mocked at their edge with the shapes they return; the page, its queries and
 * PageCanvas are real. The file viewer is a stand-in (it has its own tests).
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ChatSession } from '../../../../types';
import type { FoundChat } from '../../../../services/search';

const svc = vi.hoisted(() => ({ search: vi.fn(), turns: vi.fn(), list: vi.fn(), titles: vi.fn(), summaries: vi.fn(), agents: vi.fn(), get: vi.fn() }));
vi.mock('../../../../services/search', () => ({ searchService: { searchSessions: svc.search } }));
vi.mock('../../../../services/chat', () => ({
  chatService: { getSessionMessagesPage: svc.turns, listSessions: svc.list, shortTitles: svc.titles, summaries: svc.summaries },
}));
vi.mock('../../../../services/agents', () => ({ agentsService: { list: svc.agents } }));
vi.mock('../../../../services/api', () => ({ default: { get: svc.get }, isApiError: () => false }));
vi.mock('../../../file-viewer/FileViewer', () => ({
  default: ({ initialFile }: { initialFile: { filePath: string } }) => <div data-testid="viewer" data-path={initialFile.filePath} />,
}));

import { ChatsPage } from '../ChatsPage';
import { PageCanvasFrame, PageFileViewers } from '../../PageCanvas';
import { pageFiles } from '../../pageFiles';
import { PAGE_HOME_EVENT } from '../../../layout/pageBar';
import { forgetChat } from '../../../layout/overlayQueries';
import { publishMainPlace } from '../../../../stores/mainPlaceStore';
import { _resetShortTitles } from '../../../../pages/chat/shortTitle';

// what is on screen is what a test says
let onScreen: (id: string) => boolean = () => true;
const observers = new Set<{ els: Set<Element>; tell: () => void }>();
class Observer {
  els = new Set<Element>();
  constructor(private cb: (e: Array<{ isIntersecting: boolean; target: Element }>, own: Observer) => void) { observers.add(this); }
  tell = () => { const all = [...this.els].map((target) => ({ target, isIntersecting: onScreen((target as HTMLElement).dataset.chat!) })); if (all.length) this.cb(all, this); };
  observe(el: Element) { this.els.add(el); queueMicrotask(() => act(() => this.tell())); }
  unobserve(el: Element) { this.els.delete(el); }
  disconnect() { this.els.clear(); observers.delete(this); }
}
const look = () => act(() => { [...observers].forEach((o) => o.tell()); });

const daysAgo = (n: number, h = 12) => { const d = new Date(); d.setDate(d.getDate() - n); d.setHours(h, 30, 0, 0); return d.toISOString().slice(0, -1); };
const chat = (id: string, title: string, over: Partial<ChatSession> = {}): ChatSession =>
  ({ id, agentId: 'a1', title, createdAt: daysAgo(0), lastAccessedAt: daysAgo(0), unattended: false, ...over });
const K8S = chat('s1', 'Look at the Kubernetes ingress and tell me what is wrong', { shortTitle: 'Kubernetes ingress' });
const DOCKER = chat('s2', 'Docker notes', { lastAccessedAt: daysAgo(3, 9) });
const BOT = chat('b1', '[Bot review] of a change', { unattended: true });
const FILES = ['Knowledge/Designs/2026-12-01-ingress.md', 'Knowledge/Reports/week.html', 'Knowledge/Reports/r3.md', 'Knowledge/Reports/r4.md', 'Knowledge/Reports/r5.md', 'Knowledge/Reports/r6.md'];
const made = (n: number, total = n) => ({ conclusion: 'The ingress is fixed.', outputsTotal: total,
  outputs: FILES.slice(0, n).map((path, i) => ({ path, title: i === 0 ? 'Ingress: what it is' : path.slice(path.lastIndexOf('/') + 1) })) });
const none = { conclusion: null, outputs: [], outputsTotal: 0 };
const say = (id: string, role: string, text: string) => ({ id, sessionId: 's1', role, content: [{ type: 'text', text }], createdAt: daysAgo(0) });

function open(over: { onResume?: () => boolean; frame?: boolean } = {}) {
  const props = { onResume: vi.fn(over.onResume ?? (() => true)), onDeleteSession: vi.fn(), close: vi.fn() };
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const at = (shown: boolean) => (
    <QueryClientProvider client={qc}>
      <PageFileViewers shown={shown ? 'chats' : null} />
      {shown && <PageCanvasFrame place="chats"><ChatsPage agentId="a1" {...props} /></PageCanvasFrame>}
    </QueryClientProvider>);
  const view = render(at(true));
  return { ...props, qc, show: (shown: boolean) => view.rerender(at(shown)) };
}
const row = (id: string) => document.querySelector<HTMLElement>(`article[data-chat="${id}"]`)!;
/** what opens a chat to read: a row's name, the large card's button */
const nameIn = (id: string) => row(id).querySelector<HTMLElement>('[data-opens]')!;
/** a glyph's name is text too */
const textOf = (el: Element) => { const c = el.cloneNode(true) as Element; c.querySelectorAll('.material-symbols-outlined').forEach((g) => g.remove()); return c.textContent!; };
const names = () => screen.queryAllByTestId('chat-name').map((e) => e.textContent);
const type = (v: string) => fireEvent.change(screen.getByTestId('chats-search'), { target: { value: v } });
const press = (key: string, el: Element = document.activeElement!) => fireEvent.keyDown(el, { key });

beforeEach(() => {
  vi.stubGlobal('IntersectionObserver', Observer);
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} });
  onScreen = () => true;
  Object.values(svc).forEach((f) => f.mockReset());
  svc.agents.mockResolvedValue([{ id: 'a1', name: 'Swarm' }]);
  svc.list.mockResolvedValue([K8S, DOCKER, BOT]);
  svc.titles.mockResolvedValue({});
  svc.summaries.mockImplementation(async (ids: string[]) => Object.fromEntries(ids.map((id) => [id, id === 's1' ? made(5, 6) : none])));
  svc.turns.mockResolvedValue({ messages: [say('m1', 'user', 'hello world'), say('m2', 'assistant', 'All fixed now')], hasMore: false });
  _resetShortTitles();
});
afterEach(() => { cleanup(); act(() => { pageFiles.reset(); publishMainPlace({ at: 'chats', working: false, swarmOutWaits: false, strip: '' }); }); vi.unstubAllGlobals(); });

describe('the list', () => {
  it('by day: the short title, where it stopped, what it made; the first message and no agent on hover', async () => {
    open();
    await waitFor(() => expect(within(row('s1')).getByTestId('chat-line').textContent).toBe('The ingress is fixed.'));
    expect(names()).toEqual(['Kubernetes ingress', 'Docker notes']);
    expect(row('s1').title).toBe(K8S.title);                                 // one agent: its name says nothing
    expect(within(row('s2')).queryByTestId('chat-line')).toBeNull();
    // the latest is the large card, and not among the days as well
    expect(screen.getAllByTestId('chats-day')).toHaveLength(1);
    expect(screen.getByTestId('chats-day').contains(row('s2'))).toBe(true);
    expect(row('s1').querySelector('time')!.textContent).toMatch(/^Today \d\d:30$/);
    expect(within(row('s1')).getAllByTestId('chat-file').map((e) => e.textContent!.replace(/^(description|web)/, ''))).toEqual(['Ingress: what it is', 'Week', 'R3']);
    expect(within(row('s1')).getByTestId('chat-made').textContent).toContain('3 more files');
  });

  it('the latest chat: Continue goes on in a tab as in the open chat, the other button opens it to read', async () => {
    const yes = open();
    await waitFor(() => expect(row('s1')).toBeTruthy());
    fireEvent.click(screen.getByTestId('chat-last-continue'));
    expect(yes.onResume.mock.calls).toEqual([[expect.objectContaining({ id: 's1' })]]);
    expect(yes.close).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId('chats-read')).toBeNull();
    cleanup();
    const no = open({ onResume: () => false });                              // no tab could take it
    await waitFor(() => expect(row('s1')).toBeTruthy());
    fireEvent.click(screen.getByTestId('chat-last-continue'));
    expect(no.close).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('chat-last-read'));
    expect(screen.getByTestId('chat-title').textContent).toBe('Kubernetes ingress');
    expect(no.onResume).toHaveBeenCalledTimes(1);
  });

  it('a chat becomes the latest: it moves to the card, the one before to its day', async () => {
    const { qc } = open();
    await waitFor(() => expect(names()).toEqual(['Kubernetes ingress', 'Docker notes']));
    act(() => { qc.setQueryData(['chatSessions', 'a1'], [K8S, { ...DOCKER, lastAccessedAt: daysAgo(0, 13) }, BOT]); });
    await waitFor(() => expect(names()).toEqual(['Docker notes', 'Kubernetes ingress']));
    expect(within(row('s2')).getByTestId('chat-last-continue')).toBeTruthy();
    expect(textOf(screen.getByTestId('chats-day'))).toMatch(/^Today/);
    expect(screen.getByTestId('chats-day').contains(row('s1'))).toBe(true);
  });

  it('the count of the other files opens the chat, from the card and from a row', async () => {
    svc.summaries.mockImplementation(async (ids: string[]) => Object.fromEntries(ids.map((id) => [id, made(5, 6)])));
    for (const id of ['s1', 's2']) {
      open();
      await waitFor(() => expect(within(row(id)).getByTestId('chat-more-files')).toBeTruthy());
      fireEvent.click(within(row(id)).getByTestId('chat-more-files'));
      expect(screen.getByTestId('chats-read').querySelector(`[aria-current][data-chat="${id}"]`)).toBeTruthy();
      cleanup();
    }
  });

  it('several agents: the hover says whose chat it is', async () => {
    svc.agents.mockResolvedValue([{ id: 'a1', name: 'Swarm' }, { id: 'a2', name: 'Other' }]);
    open();
    await waitFor(() => expect(row('s1')?.title).toBe(`Swarm\n${K8S.title}`));
  });

  it('asks for the rows on screen only, together, and not again', async () => {
    svc.list.mockResolvedValue([K8S, DOCKER, chat('s3', 'Third'), BOT]);
    onScreen = (id) => id !== 's3';
    open();
    await waitFor(() => expect(svc.summaries).toHaveBeenCalled());
    await waitFor(() => expect(svc.titles).toHaveBeenCalled());
    expect(svc.summaries.mock.calls).toEqual([[['s1', 's2']]]);
    expect(svc.titles.mock.calls).toEqual([[['s2']]]);                       // the one with a title is not named again
    look();
    onScreen = () => true;
    look();
    await waitFor(() => expect(svc.summaries).toHaveBeenCalledTimes(2));
    expect(svc.summaries.mock.calls[1]).toEqual([['s3']]);
  });

  it('a chat that changed is asked again, and keeps its line until then', async () => {
    const { qc } = open();
    await waitFor(() => expect(within(row('s1')).getByTestId('chat-line')).toBeTruthy());
    let answer: (v: unknown) => void = () => {};
    svc.summaries.mockImplementation(() => new Promise((r) => { answer = r; }));
    svc.list.mockResolvedValue([{ ...K8S, lastAccessedAt: daysAgo(0, 13) }, DOCKER, BOT]);
    await act(async () => { await qc.invalidateQueries({ queryKey: ['chatSessions'] }); });
    await waitFor(() => expect(svc.summaries).toHaveBeenCalledTimes(2));
    expect(svc.summaries.mock.calls[1]).toEqual([['s1']]);
    expect(within(row('s1')).getByTestId('chat-line').textContent).toBe('The ingress is fixed.');
    await act(async () => answer({ s1: { ...none, conclusion: 'It broke again.' } }));
    await waitFor(() => expect(within(row('s1')).getByTestId('chat-line').textContent).toBe('It broke again.'));
  });

  it('says in words what works and what waits, as the tabs do, and asks again when that ends', async () => {
    const states = (s: string) => act(() => publishMainPlace({ at: 'chats', working: false, swarmOutWaits: false, strip: s, states: s }));
    states('s1=running\ns2=waits_for_you');
    open();
    await waitFor(() => expect(row('s2')).toBeTruthy());
    expect(row('s1').textContent).toContain('Working');
    const heard = (id: string) => nameIn(id).getAttribute('aria-describedby')!.split(' ').map((x) => document.getElementById(x)!.textContent);
    expect(heard('s1').slice(0, 3)).toEqual(['Kubernetes ingress', 'Working', row('s1').querySelector('time')!.textContent]);
    expect(heard('s2').slice(0, 2)).toEqual(['Waiting for your answer', row('s2').querySelector('time')!.textContent]);
    expect(row('s2').textContent).toContain('Waiting for your answer');
    await waitFor(() => expect(svc.summaries).toHaveBeenCalledTimes(1));
    states('');
    expect(row('s1').textContent).not.toContain('Working');
    await waitFor(() => expect(svc.summaries).toHaveBeenCalledTimes(2));
  });

  it('a chat whose turn ended while the page was closed is asked again when it opens', async () => {
    const states = (v: string) => act(() => publishMainPlace({ at: 'chats', working: false, swarmOutWaits: false, strip: v, states: v }));
    states('s1=running');
    const { show } = open();
    await waitFor(() => expect(svc.summaries).toHaveBeenCalledTimes(1));
    show(false);
    states('');
    show(true);
    await waitFor(() => expect(svc.summaries).toHaveBeenCalledTimes(2));
    expect(svc.summaries.mock.calls[1]).toEqual([['s1']]);
  });

  it('what started by itself is one count at the end, which lists it', async () => {
    open();
    await waitFor(() => expect(names()).toHaveLength(2));
    expect(textOf(screen.getByTestId('chats-quiet-auto'))).toBe('Bots and automatic runs1');
    fireEvent.click(screen.getByTestId('chats-quiet-auto'));
    expect(names()).toContain('[Bot review] of a change');
    expect(names()).toContain('Kubernetes ingress');
  });

  it('two weeks at once, the earlier ones behind their count', async () => {
    svc.list.mockResolvedValue([...Array.from({ length: 25 }, (_, i) => chat(`n${i}`, `New ${i}`)), chat('old', 'Old one', { lastAccessedAt: daysAgo(40) })]);
    open();
    await waitFor(() => expect(names()).toHaveLength(25));
    fireEvent.click(screen.getByTestId('chats-quiet-earlier'));
    expect(names()).toContain('Old one');
  });

  it('says it is reading, that it could not (and tries again), and that there is nothing', async () => {
    svc.list.mockRejectedValueOnce(new Error('down'));
    open();
    expect(screen.getByTestId('chats-loading')).toBeTruthy();
    svc.list.mockResolvedValue([BOT]);
    fireEvent.click(within(await screen.findByTestId('chats-failed')).getByRole('button'));
    expect(await screen.findByTestId('chats-none')).toBeTruthy();
    expect(screen.getByTestId('chats-quiet-auto')).toBeTruthy();
  });
});

describe('the search', () => {
  const found = (s: ChatSession, match: FoundChat['match']): FoundChat => ({ ...s, match });

  it('waits for the typing to stop, then shows the sentence that was said, by whom, marked', async () => {
    svc.search.mockResolvedValue([found(chat('s9', 'Untitled'), { role: 'user', text: 'Why does the INGRESS fail, 性能瓶颈在哪?' }), found(K8S, { role: 'assistant', text: 'The ingress is fixed.' })]);
    open();
    await waitFor(() => expect(names()).toHaveLength(2));
    type('ingress 性能瓶颈');
    expect(svc.search).not.toHaveBeenCalled();
    expect(screen.getByTestId('chats-searching')).toBeTruthy();
    await waitFor(() => expect(row('s9')).toBeTruthy());
    expect(svc.search.mock.calls).toEqual([['ingress 性能瓶颈']]);
    expect(within(row('s9')).getByTestId('chat-line').textContent).toBe('You: Why does the INGRESS fail, 性能瓶颈在哪?');
    expect([...row('s9').querySelectorAll('mark')].map((m) => m.textContent)).toEqual(['INGRESS', '性能瓶颈']);
    expect(within(row('s1')).getByTestId('chat-line').textContent).toBe('The ingress is fixed.');
    expect(textOf(screen.getByTestId('chats-found'))).toMatch(/^2 chats found/);
    type('');
    expect(names()).toEqual(['Kubernetes ingress', 'Docker notes']);
  });

  it('only a step of the work holds the words: that is said, unless the name holds them', async () => {
    svc.search.mockResolvedValue([found(DOCKER, null), found(K8S, null)]);
    open();
    type('kube ingress');
    await waitFor(() => expect(screen.getByTestId('chats-found')).toBeTruthy());
    expect(within(row('s2')).getByTestId('chat-step')).toBeTruthy();
    expect(within(row('s1')).queryByTestId('chat-step')).toBeNull();
  });

  it('counts Bots and automatic runs apart', async () => {
    svc.search.mockResolvedValue([found(K8S, null), found(BOT, null), found(chat('b2', '[Bot review] again', { unattended: true }), null)]);
    open();
    type('review');
    await waitFor(() => expect(textOf(screen.getByTestId('chats-quiet-auto'))).toBe('Bots and automatic runs2'));
    expect(names()).toEqual(['Kubernetes ingress']);
    fireEvent.click(screen.getByTestId('chats-quiet-auto'));
    expect(names()).toContain('[Bot review] again');
  });

  it('nothing found and a search that failed are not the same', async () => {
    svc.search.mockRejectedValueOnce(new Error('down'));
    open();
    type('nope');
    const failed = await screen.findByTestId('chats-search-failed');
    expect(screen.queryByTestId('chats-quiet')).toBeNull();
    svc.search.mockResolvedValue([]);
    fireEvent.click(within(failed).getByRole('button'));
    expect((await screen.findByTestId('chats-not-found')).textContent).toContain('nope');
  });

  it('Escape empties the field; the page stays', async () => {
    const { close } = open();
    type('x');
    press('Escape', screen.getByTestId('chats-search'));
    expect((screen.getByTestId('chats-search') as HTMLInputElement).value).toBe('');
    expect(close).not.toHaveBeenCalled();
  });

  it('a chat deleted while a search shows it leaves what was found; nothing is searched again', async () => {
    svc.search.mockResolvedValue([found(K8S, null), found(DOCKER, null)]);
    const { qc } = open();
    await waitFor(() => expect(names()).toHaveLength(2));
    type('chat');
    await screen.findByTestId('chats-found');
    act(() => forgetChat(qc, 's1'));
    await waitFor(() => expect(names()).toEqual(['Docker notes']));
    expect(svc.search).toHaveBeenCalledTimes(1);
  });

  it('a found chat of another agent, in no list, leaves what was found too, also after coming back', async () => {
    svc.search.mockResolvedValue([found(chat('x1', 'Of another agent', { agentId: 'a2' }), null), found(DOCKER, null)]);
    const { qc, show } = open();
    type('chat');
    await screen.findByTestId('chats-found');
    fireEvent.click(nameIn('x1'));
    act(() => forgetChat(qc, 'x1'));
    await waitFor(() => expect(screen.queryByTestId('chats-read')).toBeNull());
    expect(names()).toEqual(['Docker notes']);
    show(false);
    show(true);
    type('chat');
    await screen.findByTestId('chats-found');
    expect(names()).toEqual(['Docker notes']);
  });

  it('another agent\'s list is no delete: its chats are still found', async () => {
    svc.search.mockResolvedValue([found(K8S, null)]);
    const { qc } = open();
    await waitFor(() => expect(names()).toHaveLength(2));
    act(() => { qc.setQueryData(['chatSessions', 'a1'], [chat('z', 'Z')]); });
    type('kube');
    await screen.findByTestId('chats-found');
    expect(names()).toEqual(['Kubernetes ingress']);
  });

  it('only Bots and automatic runs hold the words: that is said, and heard', async () => {
    svc.search.mockResolvedValue([found(BOT, null)]);
    open();
    type('review');
    expect(await screen.findByTestId('chats-only-auto')).toBeTruthy();
    expect(screen.getByRole('status').textContent).toBe('Only Bots and automatic runs have it');
  });
});

describe('a chat open for reading', () => {
  const readFirst = async (over?: Parameters<typeof open>[0]) => {
    const got = open(over);
    await waitFor(() => expect(within(row('s1')).getByTestId('chat-made')).toBeTruthy());
    fireEvent.click(nameIn('s1'));
    await screen.findByText('All fixed now');
    return got;
  };

  it('is shown read-only with the list beside it; nothing is resumed or closed', async () => {
    const { onResume, close } = await readFirst();
    expect(svc.turns).toHaveBeenCalledWith('s1', 20);
    expect(screen.getByText('hello world')).toBeTruthy();
    expect(screen.getByTestId('chat-title').textContent).toBe('Kubernetes ingress');
    expect(document.activeElement).toBe(screen.getByTestId('chat-title'));
    expect(screen.getAllByTestId('chats-side-row').map((e) => e.getAttribute('aria-current'))).toEqual(['true', null]);
    expect(document.querySelector('.ch-list')!.hasAttribute('hidden')).toBe(true);
    expect(onResume).not.toHaveBeenCalled();
    expect(close).not.toHaveBeenCalled();
  });

  it('Continue takes it to a tab and the page closes; it stays when no tab could take it', async () => {
    const yes = await readFirst();
    fireEvent.click(screen.getByTestId('chat-continue'));
    expect(yes.onResume).toHaveBeenCalledWith(expect.objectContaining({ id: 's1' }));
    expect(yes.close).toHaveBeenCalledTimes(1);
    cleanup();
    const no = await readFirst({ onResume: () => false });
    fireEvent.click(screen.getByTestId('chat-continue'));
    expect(no.close).not.toHaveBeenCalled();
    expect(screen.getByTestId('chats-read')).toBeTruthy();
  });

  it('Continue waits until the chat was read', async () => {
    svc.turns.mockImplementation(() => new Promise(() => {}));
    open();
    await waitFor(() => expect(row('s1')).toBeTruthy());
    fireEvent.click(nameIn('s1'));
    expect(screen.getByTestId('chat-loading')).toBeTruthy();
    expect((screen.getByTestId('chat-continue') as HTMLButtonElement).disabled).toBe(true);
  });

  it('a chat that cannot be read says so and is tried again', async () => {
    svc.turns.mockRejectedValueOnce(new Error('down'));
    open();
    await waitFor(() => expect(row('s1')).toBeTruthy());
    fireEvent.click(nameIn('s1'));
    fireEvent.click(within(await screen.findByTestId('chat-failed')).getByRole('button'));
    expect(await screen.findByText('All fixed now')).toBeTruthy();
  });

  it('the earlier messages come with a button, before the ones shown', async () => {
    svc.turns.mockImplementation(async (_id: string, _n: number, before?: string) => (before
      ? { messages: [say('m0', 'user', 'the very first')], hasMore: false } : { messages: [say('m1', 'user', 'hello world'), say('m2', 'assistant', 'All fixed now')], hasMore: true }));
    await readFirst();
    fireEvent.click(screen.getByTestId('chat-older'));
    const first = await screen.findByText('the very first');
    expect(svc.turns).toHaveBeenLastCalledWith('s1', 20, 'm1');
    expect(first.compareDocumentPosition(screen.getByText('hello world')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.queryByTestId('chat-older')).toBeNull();
  });

  it('a turn that comes while the earlier messages are shown leaves none out', async () => {
    const m = (n: number) => [say(`u${n}`, 'user', `question ${n}`), say(`a${n}`, 'assistant', `answer ${n}`)];
    let last = [...m(3), ...m(4)];
    svc.turns.mockImplementation(async (_id: string, _n: number, before?: string) => (before ? { messages: [...m(1), ...m(2)], hasMore: false } : { messages: last, hasMore: true }));
    const { qc } = open();
    await waitFor(() => expect(row('s1')).toBeTruthy());
    fireEvent.click(nameIn('s1'));
    await screen.findByText('answer 4');
    fireEvent.click(screen.getByTestId('chat-older'));
    await screen.findByText('question 1');
    const asked = () => screen.getAllByText(/^question \d$/).map((e) => e.textContent!.slice(-1)).join('');
    last = [...m(4), ...m(5)];
    await act(async () => { await qc.invalidateQueries({ queryKey: ['overlay', 'history', 'turns'] }); });
    await screen.findByText('answer 5');
    expect(asked()).toBe('12345');
    last = [...m(8), ...m(9)];                                               // too far on to join: a gap is never shown
    await act(async () => { await qc.invalidateQueries({ queryKey: ['overlay', 'history', 'turns'] }); });
    await screen.findByText('answer 9');
    expect(asked()).toBe('89');
    expect(screen.getByTestId('chat-older')).toBeTruthy();
  });

  it('a turn that comes while the earlier messages are being read leaves none out either', async () => {
    const m = (n: number) => say(`u${n}`, 'user', `question ${n}`);
    let last = [m(3), m(4)];
    let answer: (v: unknown) => void = () => {};
    svc.turns.mockImplementation((_id: string, _n: number, before?: string) => (before === 'u3' ? new Promise((r) => { answer = r; })
      : Promise.resolve(before ? { messages: [m(1), m(2), m(3)], hasMore: false } : { messages: last, hasMore: true })));
    const { qc } = open();
    await waitFor(() => expect(row('s1')).toBeTruthy());
    fireEvent.click(nameIn('s1'));
    await screen.findByText('question 4');
    fireEvent.click(screen.getByTestId('chat-older'));
    last = [m(4), m(5)];
    await act(async () => { await qc.invalidateQueries({ queryKey: ['overlay', 'history', 'turns'] }); });
    await screen.findByText('question 5');
    await act(async () => answer({ messages: [m(1), m(2)], hasMore: false }));
    await screen.findByText('question 1');
    expect(screen.getAllByText(/^question \d$/).map((e) => e.textContent!.slice(-1)).join('')).toBe('12345');
  });

  it('in the messages the arrows scroll; the keyboard is never lost between two chats', async () => {
    await readFirst();
    screen.getByTestId('chat-messages').focus();
    press('ArrowDown');
    expect(screen.getByTestId('chat-title').textContent).toBe('Kubernetes ingress');
    within(screen.getByTestId('chats-read')).getAllByTestId('chat-file')[0].focus();
    press('ArrowDown');
    await waitFor(() => expect(screen.getByTestId('chat-title').textContent).toBe('Docker notes'));
    expect(document.activeElement).toBe(screen.getByTestId('chat-title'));
  });

  it('back from a chat with no row on the list: the keyboard is in the search', async () => {
    svc.list.mockResolvedValue([...Array.from({ length: 20 }, (_, i) => chat(`n${i}`, `New ${i}`)), chat('old', 'Old one', { lastAccessedAt: daysAgo(40) })]);
    open();
    await waitFor(() => expect(names()).toHaveLength(20));
    fireEvent.click(nameIn('n0'));
    fireEvent.click(within(screen.getByTestId('chats-side')).getByText('Old one'));
    press('Escape');
    expect(document.activeElement).toBe(screen.getByTestId('chats-search'));
  });

  it('↑ and ↓ walk the list; Escape and the arrow lead back to its row', async () => {
    await readFirst();
    press('ArrowDown');
    await waitFor(() => expect(screen.getByTestId('chat-title').textContent).toBe('Docker notes'));
    press('ArrowDown');
    expect(screen.getByTestId('chat-title').textContent).toBe('Docker notes');
    press('Escape');
    expect(screen.queryByTestId('chats-read')).toBeNull();
    expect(document.activeElement).toBe(nameIn('s2'));
    press('ArrowUp');
    expect(document.activeElement).toBe(nameIn('s1'));
    fireEvent.click(nameIn('s1'));
    fireEvent.click(await screen.findByTestId('chats-all'));
    expect(document.activeElement).toBe(nameIn('s1'));
  });

  it('a file it made opens beside it and the list goes; Escape closes the file first, then the chat', async () => {
    await readFirst();
    const files = within(screen.getByTestId('chats-read')).getAllByTestId('chat-file');
    expect(files).toHaveLength(4);
    fireEvent.click(within(screen.getByTestId('chats-read')).getByTestId('chat-more-files'));
    expect(within(screen.getByTestId('chats-read')).getAllByTestId('chat-file')).toHaveLength(5);
    expect(within(screen.getByTestId('chats-read')).getByTestId('chat-made').textContent).toContain('1 more file');
    fireEvent.click(files[0]);
    expect((await screen.findByTestId('viewer')).dataset.path).toBe(FILES[0]);
    expect(screen.getByTestId('page-file-head').textContent).toContain('Ingress: what it is');
    expect(screen.getByTestId('chats-read').dataset.file).toBe('true');
    expect(screen.getByText('All fixed now')).toBeTruthy();
    press('ArrowDown');                                                      // now its files are walked, not the chats
    expect(screen.getByTestId('viewer').dataset.path).toBe(FILES[1]);
    expect(screen.getByTestId('chat-title').textContent).toBe('Kubernetes ingress');
    press('Escape');
    expect(screen.queryByTestId('viewer')).toBeNull();
    expect(screen.getByTestId('chats-read').dataset.file).toBeUndefined();
    press('Escape');
    expect(screen.queryByTestId('chats-read')).toBeNull();
  });

  it('the arrow in the head closes the file, which brings the list back', async () => {
    await readFirst();
    fireEvent.click(within(screen.getByTestId('chats-read')).getAllByTestId('chat-file')[0]);
    await screen.findByTestId('viewer');
    fireEvent.click(screen.getByTestId('chats-back'));
    expect(screen.queryByTestId('viewer')).toBeNull();
    expect(screen.getByTestId('chats-read')).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByTestId('chat-title'));
  });

  it('a file over the whole row: Escape puts it back beside the chat, then closes it, then the chat', async () => {
    await readFirst();
    fireEvent.click(within(screen.getByTestId('chats-read')).getAllByTestId('chat-file')[0]);
    await screen.findByTestId('viewer');
    fireEvent.click(screen.getByTestId('page-file-full'));
    press('Escape', document.body);
    expect(pageFiles.of('chats').side).toBe('split');
    press('Escape', document.body);
    expect(screen.queryByTestId('viewer')).toBeNull();
    expect(screen.getByTestId('chats-read')).toBeTruthy();
    press('Escape', document.body);
    expect(screen.queryByTestId('chats-read')).toBeNull();
  });

  it('unsaved edits in a file: it asks, and another chat never opens later by itself', async () => {
    await readFirst();
    fireEvent.click(within(screen.getByTestId('chats-read')).getAllByTestId('chat-file')[0]);
    await screen.findByTestId('viewer');
    act(() => pageFiles.setDirty('chats', true));
    fireEvent.click(within(screen.getByTestId('chats-side')).getByText('Docker notes'));
    expect(screen.getByTestId('page-file-unsaved')).toBeTruthy();
    expect(screen.getByTestId('chat-title').textContent).toBe('Kubernetes ingress');
    act(() => pageFiles.setDirty('chats', false));                           // went on writing, and saved
    expect(screen.queryByTestId('viewer')).toBeNull();
    expect(screen.getByTestId('chat-title').textContent).toBe('Kubernetes ingress');
    fireEvent.click(within(screen.getByTestId('chats-side')).getByText('Docker notes'));
    expect(screen.getByTestId('chat-title').textContent).toBe('Docker notes');
  });

  it('a file link in it opens beside it, looked for among this chat\'s own files first', async () => {
    svc.get.mockResolvedValue({ data: { resolved_path: '/elsewhere/a.md', session_product: true } });
    await readFirst();
    act(() => { document.dispatchEvent(new CustomEvent('swarm:open-file', { detail: { path: 'a.md' } })); });
    expect((await screen.findByTestId('viewer')).dataset.path).toBe('/elsewhere/a.md');
    expect(svc.get).toHaveBeenCalledWith('/workspace/file/resolve', { params: { path: 'a.md', session_id: 's1' } });
  });

  it('left with a file open, it is there again; left without one, the list is', async () => {
    const { show } = await readFirst();
    fireEvent.click(within(screen.getByTestId('chats-read')).getAllByTestId('chat-file')[0]);
    await screen.findByTestId('viewer');
    show(false);
    show(true);
    expect(await screen.findByTestId('chats-read')).toBeTruthy();
    press('Escape', document.body);
    show(false);
    show(true);
    expect(screen.queryByTestId('chats-read')).toBeNull();
  });

  it('the page\'s name in the bar leads back to the list', async () => {
    await readFirst();
    act(() => { window.dispatchEvent(new CustomEvent(PAGE_HOME_EVENT)); });
    expect(screen.queryByTestId('chats-read')).toBeNull();
  });
});

describe('a file from the list', () => {
  it('opens beside the list, which stays; the arrows walk the files of the list; its chat can be gone to', async () => {
    svc.summaries.mockImplementation(async (ids: string[]) => Object.fromEntries(ids.map((id) => [id, id === 's1' ? made(1) : { ...made(1), outputs: [{ path: FILES[2], title: 'r3.md' }] }])));
    const { onResume, close } = open();
    await waitFor(() => expect(screen.getAllByTestId('chat-file')).toHaveLength(2));
    fireEvent.click(screen.getAllByTestId('chat-file')[0]);
    expect((await screen.findByTestId('viewer')).dataset.path).toBe(FILES[0]);
    expect(screen.queryByTestId('chats-read')).toBeNull();
    expect(screen.getAllByTestId('chat-file')[0].getAttribute('aria-pressed')).toBe('true');
    press('ArrowDown', screen.getAllByTestId('chat-file')[0]);
    expect(screen.getByTestId('viewer').dataset.path).toBe(FILES[2]);
    fireEvent.click(screen.getByTestId('page-file-chat'));
    expect(onResume).toHaveBeenCalledWith(expect.objectContaining({ id: 's2' }));
    expect(close).toHaveBeenCalledTimes(1);
  });

  it('opening another chat does not keep it beside that one', async () => {
    open();
    await waitFor(() => expect(screen.getAllByTestId('chat-file').length).toBeGreaterThan(0));
    fireEvent.click(screen.getAllByTestId('chat-file')[0]);
    await screen.findByTestId('viewer');
    fireEvent.click(nameIn('s2'));
    expect(screen.queryByTestId('viewer')).toBeNull();
    expect(screen.getByTestId('chats-read')).toBeTruthy();
  });
});

describe('deleting', () => {
  const remove = (qc: QueryClient) => act(() => forgetChat(qc, 's1'));

  it('is in the row\'s menu and asks the chat page; then the keyboard is on the chat that took its place', async () => {
    const { onDeleteSession, qc } = open();
    await waitFor(() => expect(row('s1')).toBeTruthy());
    fireEvent.click(within(row('s1')).getByRole('button', { name: 'More for Kubernetes ingress' }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Delete' }));
    expect(onDeleteSession).toHaveBeenCalledWith(expect.objectContaining({ id: 's1' }));
    expect(names()).toHaveLength(2);                                         // nothing is gone before it is confirmed
    remove(qc);
    await waitFor(() => expect(names()).toEqual(['Docker notes']));
    await waitFor(() => expect(document.activeElement).toBe(nameIn('s2')));
  });

  it('waits for the dialog that asked about its open runs; a file of the chat goes with it', async () => {
    const { qc } = open();
    await waitFor(() => expect(within(row('s1')).getByTestId('chat-made')).toBeTruthy());
    fireEvent.click(within(row('s1')).getByTestId('chat-menu'));
    fireEvent.click(screen.getByTestId('chat-delete'));
    const dialog = document.body.appendChild(Object.assign(document.createElement('button'), { role: 'dialog' }));
    dialog.focus();
    remove(qc);
    dialog.remove();
    await waitFor(() => expect(document.activeElement).toBe(nameIn('s2')));
    cleanup();
    const again = open();
    await waitFor(() => expect(within(row('s1')).getByTestId('chat-made')).toBeTruthy());
    fireEvent.click(nameIn('s1'));
    fireEvent.click(within(screen.getByTestId('chats-read')).getAllByTestId('chat-file')[0]);
    await screen.findByTestId('viewer');
    remove(again.qc);
    await waitFor(() => expect(screen.queryByTestId('viewer')).toBeNull());
    expect(screen.queryByTestId('chats-read')).toBeNull();
  });

  it('Escape closes the menu, not the page', async () => {
    open();
    await waitFor(() => expect(row('s1')).toBeTruthy());
    fireEvent.click(within(row('s1')).getByTestId('chat-menu'));
    press('Escape');
    expect(screen.queryByRole('menu')).toBeNull();
    expect(document.activeElement).toBe(within(row('s1')).getByTestId('chat-menu'));
  });

  it('the open chat has it too, and leads back to the list once it is gone', async () => {
    const { onDeleteSession, qc } = open();
    await waitFor(() => expect(row('s1')).toBeTruthy());
    fireEvent.click(nameIn('s1'));
    const head = within(await screen.findByTestId('chats-read'));
    fireEvent.click(head.getByTestId('chat-menu'));
    fireEvent.click(screen.getByTestId('chat-delete'));
    expect(onDeleteSession).toHaveBeenCalledWith(expect.objectContaining({ id: 's1' }));
    remove(qc);
    await waitFor(() => expect(screen.queryByTestId('chats-read')).toBeNull());
    await waitFor(() => expect(document.activeElement).toBe(nameIn('s2')));
  });
});
