/**
 * The Hive tab in the real ChatPage (design
 * docs/design/2026-10-29-swarm-out-hive-session-tab.md §4,
 * and docs/design/2026-12-28-swarm-out-and-settings.md "A run's page, and its session
 * beside it").
 *
 * Questions: does a run's "Open session" (its card on the run board, its page) show one Hive
 * session at the right of the run's page, reading through the Host proxy and holding the
 * relay, with no tab in the bar; do previous and next change both sides, and stay while the
 * session holds a draft; does leaving it give back the dispatch chat with its draft, the page
 * still open, the relay dropped and nothing local released; does a relay 404 close it; does a
 * session that cannot be read say why, never the welcome page; does a saved one come back
 * with its page, relay and proxy reads; does a file opened from the page leave page and
 * session there; does a link to Swarm Out settings open the settings view, and leave the
 * dispatch chat its own session and draft; is the focus never lost when the right side changes.
 *
 * Method: the real ChatPage under the real providers; every api call answered by one
 * adapter keyed on the URL, which records each call.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, act, screen, fireEvent, waitFor, within } from '@testing-library/react';

globalThis.fetch = vi.fn(() => new Promise(() => {})) as unknown as typeof fetch;
class NoES { close() {} addEventListener() {} removeEventListener() {} }
(globalThis as unknown as { EventSource: unknown }).EventSource = NoES;
globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;

import api from '../../services/api';
import { openSwarmOutSettings } from '../../components/common/settingsEvents';
import { goSwarmOut } from '../../stores/mainPlaceStore';

type Call = { method: string; url: string; data?: unknown };
const calls: Call[] = [];
let savedTabs: unknown = null;
let relayStatus = 200;
/** the run's machine closed after it handed its work back (the relay says so) */
let relayEnded = false;
/** the opened session's stored messages, and how reading them is answered */
let messages: unknown[] = [];
let messagesStatus = 200;
/** reading them takes until this is done */
let messagesWait: Promise<void> | null = null;
/** the same for finding a file, and for a discard */
let fileWait: Promise<void> | null = null;
let discardWait: Promise<void> | null = null;
/** the first run can be discarded from its page */
let firstDiscardable = false;
/** the file of a run's page is found on this machine */
let fileStatus = 200;
/** the run went on in another session */
let relayContinued = false;
/** the first run, discarded */
let firstDiscarded = false;

const run = (id: string, sid: string, title: string, over: Record<string, unknown> = {}) => ({
  dispatch_id: id, hive_id: 'h1', hive: 'hive-a', session_id: sid, title, origin: 'chat',
  sent_at: new Date().toISOString(), state: 'running', ...over,
});
/** the second run, accepted: its session opens read-only (run-review §3.4) */
let secondAccepted = false;

function answer(method: string, url: string): unknown {
  if (url === '/agents/default') return { id: 'default', name: 'Swarm', description: '', model: 'm', skillIds: [], mcpIds: [] };
  if (url === '/agents') return [{ id: 'default', name: 'Swarm', description: '', model: 'm', skillIds: [], mcpIds: [] }];
  if (url.startsWith('/system/max-tabs')) return { max_tabs: 6, chat_max: 4, memory_pressure: 'ok' };
  if (url === '/settings/open-tabs') return method === 'get' ? savedTabs : { status: 'ok' };
  if (url === '/swarm-out/fleet') return { hives: [{ name: 'hive-a', status: 'running', region: null, version: null, instance_type: null, reachable: true, streaming: 1, saturated: false, memory_percent: 40 }], running: 1 };
  if (url === '/swarm-out/runs') return { runs: [run('d1', 'S1', 'First run', firstDiscarded ? { state: 'stopped', stage: 'closed', why: 'discarded', actions: [] }
    : firstDiscardable ? { actions: [{ key: 'open_session', primary: false }, { key: 'discard', primary: false }] } : {}), run('d2', 'S2', 'Second run', secondAccepted
    ? { state: 'stopped', stage: 'accepted', actions: [{ key: 'open_session', primary: false, variant: 'read_only' }] } : {})], asks: [], errors: [] };
  if (/^\/swarm-out\/remote\/S\d\/relay$/.test(url)) {
    if (relayStatus !== 200) throw Object.assign(new Error('relay'), { response: { status: relayStatus } });
    return { session_id: url.split('/')[3], state: null, ...(relayEnded ? { ended: true } : {}), ...(relayContinued ? { ended: true, continued: true } : {}) };
  }
  if (url.startsWith('/swarm-out/remote/')) {
    if (!url.includes('/messages')) return {};
    if (messagesStatus !== 200) throw Object.assign(new Error('messages'), { response: { status: messagesStatus } });
    return messages;
  }
  if (url === '/swarm-out/plans') return { plans: [] };
  if (url === '/workspace/file/resolve' && fileStatus !== 200) throw Object.assign(new Error('file'), { response: { status: fileStatus } });
  if (url === '/workspace/file/resolve') return { resolved_path: '/w/a.md' };
  if (/^\/swarm-out\/runs\/d\d\/result$/.test(url)) {
    return { dispatch_id: url.split('/')[3], record: { result: { ended: 'completed', ended_at: null, report: 'ok', work: { repos: [], changes: [], files: [{ path: 'Outputs/a.md', local: '/w/a.md' }], files_omitted: 0,
      steps: { total: 0, failed: 0, agents: 0, by_tool: {} }, human: { approved: 0, denied: 0, unanswered: 0, answered_questions: 0, said: 0 } } } }, host_answers: [], decisions: [] };
  }
  throw Object.assign(new Error('not stubbed'), { response: { status: 404 } });
}

api.defaults.adapter = (async (config: { url?: string; method?: string; data?: string }) => {
  const url = config.url ?? '';
  const method = (config.method ?? 'get').toLowerCase();
  calls.push({ method, url, data: config.data ? JSON.parse(config.data) : undefined });
  try {
    if (messagesWait && url.includes('/messages')) await messagesWait;
    if (fileWait && url === '/workspace/file/resolve') await fileWait;
    if (discardWait && url.endsWith('/discard')) { await discardWait; return { data: {}, status: 200, statusText: 'OK', headers: {}, config }; }
    const data = answer(method, url);
    return { data, status: 200, statusText: 'OK', headers: {}, config };
  } catch (err) {
    const status = (err as { response?: { status?: number } }).response?.status ?? 500;
    return Promise.reject(Object.assign(new Error(`HTTP ${status}`), { isAxiosError: true, config, response: { status, data: {}, headers: {}, config } }));
  }
}) as never;

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { ThemeProvider } from '../../contexts/ThemeContext';
import { ToastProvider } from '../../contexts/ToastContext';
import { HealthProvider } from '../../contexts/HealthContext';
import ThreeColumnLayout from '../../components/layout/ThreeColumnLayout';
import ChatPage from '../ChatPage';
import { SWARM_OUT_TAB_ID, hiveTabId } from '../chat/swarmOut';
import { isRemote, setRemote } from '../../services/remoteSession';
import { clearDrafts } from '../../components/swarm-out/runDrafts';
import { holdRunPage, openRunPage, resetRunPage } from '../../components/swarm-out/run/openRunPage';
import { getOverlayCtxBridge } from '../../components/layout/overlayRegistry';
import { sessionWorkStore } from '../../stores/sessionWorkStore';

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <ThemeProvider><QueryClientProvider client={qc}><ToastProvider><HealthProvider>
      <MemoryRouter><ThreeColumnLayout><ChatPage /></ThreeColumnLayout></MemoryRouter>
    </HealthProvider></ToastProvider></QueryClientProvider></ThemeProvider>,
  );
}

const toasts: string[] = [];
document.addEventListener('swarm:toast', (e) => toasts.push((e as CustomEvent).detail?.message));

/** the head of the session at the right: there is at most one */
const sessions = () => screen.queryAllByTestId('run-session-head');
const pageId = () => screen.queryByTestId('run-page')?.dataset.id;
const click = async (id: string) => { await act(async () => { fireEvent.click(screen.getByTestId(id)); }); await settle(); };
/** the tab strip rules: whatever is at the right, the bar is Swarm Out's own */
const noSessionTab = () => { expect(screen.getByTestId('swarm-out-bar')).toBeTruthy(); expect(within(screen.getByTestId('swarm-out-bar')).queryByRole('tab')).toBeNull(); };
const box = () => screen.getByRole('textbox') as HTMLTextAreaElement;
const relayCalls = (method: string, sid: string) => calls.filter((c) => c.method === method && c.url === `/swarm-out/remote/${sid}/relay`);
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 50)); });

async function openSwarmOut() {
  await waitFor(() => expect(screen.getByTestId('nav-swarm-out')).toBeTruthy(), { timeout: 5000 });
  fireEvent.click(screen.getByTestId('nav-swarm-out'));
  // the run board shows both runs: a running one as a card, a settled one counted under
  // "Recently done" (an accepted one folded into its day's line, opened by openRun)
  await waitFor(() => expect(screen.queryAllByTestId('so-run-card').length + Number(screen.queryByTestId('so-recent-count')?.textContent ?? 0)).toBe(2), { timeout: 5000 });
}
/** How a person opens a run's Hive session from the run board: a running run's card has
 *  "Open session"; a settled run's row opens its page, whose head opens it. */
async function openRun(title: string) {
  const card = screen.queryAllByTestId('so-run-card').find((c) => c.textContent?.includes(title));
  if (card) {
    await act(async () => { fireEvent.click(within(card).getByTestId('so-open-session')); });
    return settle();
  }
  // Recently done folds a day's accepted runs into one line: open them first
  for (const fold of screen.queryAllByTestId('so-done-accepted')) {
    if (fold.getAttribute('aria-expanded') === 'false') await act(async () => { fireEvent.click(fold); });
  }
  const row = screen.getAllByTestId('so-done-line').find((r) => r.dataset.title === title)!;
  await act(async () => { fireEvent.click(row); });
  await screen.findByTestId('run-page-session', {}, { timeout: 5000 });
  return click('run-page-session');
}

beforeEach(() => {
  calls.length = 0; toasts.length = 0; savedTabs = null; relayStatus = 200; relayEnded = false; messages = []; setRemote(null); sessionWorkStore.reset(); secondAccepted = false;
  messagesStatus = 200; messagesWait = null; fileWait = null; discardWait = null; firstDiscardable = false; fileStatus = 200; relayContinued = false; firstDiscarded = false; resetRunPage(); clearDrafts(); localStorage.clear();
});

describe('ChatPage — a run\'s page and its Hive session', () => {
  it('"Open session" on a run shows its page at the left and its session at the right, read through the proxy, the relay held', async () => {
    mount();
    await openSwarmOut();
    await openRun('First run');
    expect(sessions()).toHaveLength(1);
    expect(sessions()[0].textContent).toContain('First run');
    expect(sessions()[0].textContent).toContain('hive-a');
    expect(pageId()).toBe('d1');
    expect(screen.getByTestId('swarm-out-dashboard').style.display).not.toBe('none');
    // the column has Swarm Out's width and drag, not the whole row
    expect(screen.getByTestId('chat-panel').style.flex).toContain('px');
    expect(screen.getByTestId('swarm-out-chat-resize')).toBeTruthy();
    noSessionTab();
    expect(relayCalls('post', 'S1')).toHaveLength(1);
    expect(calls.some((c) => c.url.startsWith('/swarm-out/remote/S1/') && c.url.includes('/messages'))).toBe(true);
    expect(calls.some((c) => !c.url.startsWith('/swarm-out/') && c.url.includes('S1'))).toBe(false);
    expect(isRemote('S1')).toBe(true);
  }, 30_000);

  it('next changes both sides: the old relay is dropped, still one session', async () => {
    mount();
    await openSwarmOut();
    await act(async () => { fireEvent.click(screen.getAllByTestId('so-run-title').find((x) => x.textContent === 'First run')!); });
    await click('run-page-session');
    await click('run-page-next');
    expect(pageId()).toBe('d2');
    expect(sessions()).toHaveLength(1);
    expect(sessions()[0].textContent).toContain('Second run');
    expect(relayCalls('delete', 'S1')).toHaveLength(1);
    expect(relayCalls('post', 'S2')).toHaveLength(1);
    expect(isRemote('S2')).toBe(true);
    expect(isRemote('S1')).toBe(false);
  }, 30_000);

  it('next to a run with no session gives the dispatch chat back', async () => {
    firstDiscarded = true;
    mount();
    await openSwarmOut();
    await act(async () => { openRunPage('d2', ['d2', 'd1']); });
    await settle();
    await click('run-page-session');
    expect(sessions()).toHaveLength(1);
    await click('run-page-next');
    expect(pageId()).toBe('d1');
    expect(sessions()).toHaveLength(0);
    expect(screen.getByTestId('swarm-out-chat-head')).toBeTruthy();
    expect(relayCalls('delete', 'S2')).toHaveLength(1);
  }, 30_000);

  it('a session that holds a draft is not replaced: next says so and both sides stay; left, it is kept', async () => {
    mount();
    await openSwarmOut();
    fireEvent.change(await screen.findByRole('textbox', {}, { timeout: 5000 }), { target: { value: 'half a dispatch' } });
    await act(async () => { openRunPage('d1', ['d1', 'd2']); });
    await settle();
    await click('run-page-session');
    expect(box().value).toBe('');
    fireEvent.change(box(), { target: { value: 'half a thought' } });
    await click('run-page-next');
    expect(toasts.length).toBeGreaterThan(0);
    expect(pageId()).toBe('d1');
    expect(sessions()[0].textContent).toContain('First run');
    expect(relayCalls('post', 'S2')).toHaveLength(0);
    // back to the dispatch chat: its own draft is there, the page stays, the session's draft waits
    await click('run-session-back');
    expect(sessions()).toHaveLength(0);
    expect(box().value).toBe('half a dispatch');
    expect(pageId()).toBe('d1');
    expect(relayCalls('delete', 'S1')).toHaveLength(0);
    await click('run-page-session');
    expect(box().value).toBe('half a thought');
    // another run's session, asked for from anywhere, is refused too
    toasts.length = 0;
    await act(async () => { getOverlayCtxBridge().openHiveSession!('S2', 'Second run'); });
    await settle();
    expect(toasts).toHaveLength(1);
    expect(toasts[0]).toContain('First run');                 // which run's session holds them
    expect(sessions()[0].textContent).toContain('First run');
  }, 30_000);

  it('refused for a draft, the page keeps asking before what is picked on it is left', async () => {
    mount();
    await openSwarmOut();
    await act(async () => { openRunPage('d1', ['d1', 'd2']); });
    await settle();
    await click('run-page-session');
    fireEvent.change(box(), { target: { value: 'half a thought' } });
    await act(async () => { holdRunPage(true); getOverlayCtxBridge().openHiveSession!('S2', 'Second run'); });
    await settle();
    expect(toasts).toHaveLength(1);
    expect(screen.queryByText('Leave')).toBeNull();
    await click('run-page-back');
    expect(screen.getByText('Leave')).toBeTruthy();
    expect(pageId()).toBe('d1');
  }, 30_000);

  it('left while it is still being read, it leaves no spinner in the dispatch chat', async () => {
    let done = () => {};
    messagesWait = new Promise((ok) => { done = ok; });
    mount();
    await openSwarmOut();
    await openRun('First run');
    const spins = () => [...screen.getByTestId('chat-panel').querySelectorAll('[class*=animate-spin], [role=status][aria-busy=true]')].filter((x) => !x.closest('[style*="display: none"]')).length;
    expect(spins()).toBeGreaterThan(0);
    await click('run-session-back');
    expect(spins()).toBe(0);
    done();
    await settle();
  }, 30_000);

  it('leaving it drops the relay, releases nothing local, and brings the dispatch chat back beside the page', async () => {
    mount();
    await openSwarmOut();
    await openRun('First run');
    screen.getByTestId('run-session-back').focus();
    await click('run-session-back');
    expect(sessions()).toHaveLength(0);
    expect(pageId()).toBe('d1');
    expect(screen.getByTestId('swarm-out-chat-head')).toBeTruthy();
    expect(document.activeElement).toBe(box());                // the button pressed is gone
    expect(relayCalls('delete', 'S1')).toHaveLength(1);
    expect(calls.some((c) => c.url.includes('release'))).toBe(false);
    expect(isRemote('S1')).toBe(false);
  }, 30_000);

  it('back to all tasks leaves both, and the list is as it was', async () => {
    mount();
    await openSwarmOut();
    await openRun('First run');
    await click('run-page-back');
    expect(pageId()).toBeUndefined();
    expect(sessions()).toHaveLength(0);
    expect(relayCalls('delete', 'S1')).toHaveLength(1);
    expect(screen.getByTestId('so-run-board').closest('.hidden')).toBeNull();
  }, 30_000);

  it('from a chat: Swarm Out, the run\'s page, its session; back to the chats and Swarm Out again finds them there', async () => {
    mount();
    await openSwarmOut();
    fireEvent.click(screen.getByTestId('back-to-chats'));
    await settle();
    expect(screen.queryByTestId('swarm-out-bar')).toBeNull();
    await act(async () => { getOverlayCtxBridge().openHiveSession!('S1', 'First run'); });
    await settle();
    expect(pageId()).toBe('d1');
    expect(sessions()).toHaveLength(1);
    await click('back-to-chats');
    expect(sessions()).toHaveLength(0);
    expect(screen.getByTestId('swarm-out-dashboard').style.display).toBe('none');
    expect(relayCalls('delete', 'S1')).toHaveLength(0);
    await click('nav-swarm-out');
    expect(sessions()).toHaveLength(1);
    expect(pageId()).toBe('d1');
    // the same from another place, which covers Swarm Out
    await act(async () => { window.dispatchEvent(new CustomEvent('swarm:show-needs-you')); });
    await settle();
    await click('nav-swarm-out');
    expect(sessions()).toHaveLength(1);
    // "see all" in a chat means the list, not the run looked at before
    await click('back-to-chats');
    await act(async () => { getOverlayCtxBridge().showSwarmOut!(); });
    await settle();
    expect(pageId()).toBeUndefined();
    expect(sessions()).toHaveLength(0);
    expect(relayCalls('delete', 'S1')).toHaveLength(1);
    await openRun('First run');
    // pressed again it is the way to the dispatch chat
    await click('nav-swarm-out');
    expect(sessions()).toHaveLength(0);
    expect(pageId()).toBe('d1');
  }, 30_000);

  it('a session whose run is not listed leaves the board at the left', async () => {
    mount();
    await openSwarmOut();
    await act(async () => { getOverlayCtxBridge().openHiveSession!('S9', 'An old run · hive-a'); });
    await settle();
    expect(sessions()[0].textContent).toContain('An old run · hive-a');
    expect(pageId()).toBeUndefined();
    expect(screen.getByTestId('so-run-board').closest('.hidden')).toBeNull();
  }, 30_000);

  it('words not sent on another run\'s page: its session waits for the question', async () => {
    mount();
    await openSwarmOut();
    await act(async () => { openRunPage('d1', ['d1']); });
    await settle();
    await act(async () => { holdRunPage(true); getOverlayCtxBridge().openHiveSession!('S2', 'Second run'); });
    await settle();
    expect(sessions()).toHaveLength(0);
    expect(pageId()).toBe('d1');
    await act(async () => { fireEvent.click(screen.getByText('Leave')); });
    await settle();
    expect(sessions()[0].textContent).toContain('Second run');
    expect(pageId()).toBe('d2');
  }, 30_000);

  it('a file opened from the page: the dispatch chat folds to a strip and keeps its draft; closing it brings the chat back', async () => {
    mount();
    await openSwarmOut();
    fireEvent.change(await screen.findByRole('textbox', {}, { timeout: 5000 }), { target: { value: 'half a dispatch' } });
    await act(async () => { openRunPage('d1'); });
    await settle();
    const file = await screen.findByTestId('swarm-out-review-file');
    await act(async () => { fireEvent.click(within(file).getAllByRole('button')[0]); });
    await settle();
    expect(pageId()).toBe('d1');
    expect(screen.getByTestId('chat-panel').style.display).toBe('none');
    expect(screen.getByTestId('run-chat-strip').textContent).toContain('Dispatch');
    await click('run-chat-strip');
    expect(screen.getByTestId('chat-panel').style.display).not.toBe('none');
    expect(box().value).toBe('half a dispatch');
    expect(document.activeElement).toBe(box());
    await click('run-chat-fold');
    expect(screen.getByTestId('chat-panel').style.display).toBe('none');
    expect(document.activeElement).toBe(screen.getByTestId('run-chat-strip'));
    // "open the Swarm Out session" on the page means this chat
    await act(async () => { getOverlayCtxBridge().showDispatchChat!(); });
    await settle();
    expect(pageId()).toBe('d1');
    expect(screen.getByTestId('chat-panel').style.display).not.toBe('none');
    await click('run-chat-fold');
    // Escape on the page: the file, then the page
    await act(async () => { screen.getByTestId('run-page').focus(); fireEvent.keyDown(screen.getByTestId('run-page'), { key: 'Escape' }); });
    await settle();
    expect(screen.queryByTestId('run-chat-strip')).toBeNull();
    expect(box().value).toBe('half a dispatch');
    expect(pageId()).toBe('d1');
    await act(async () => { fireEvent.keyDown(screen.getByTestId('run-page'), { key: 'Escape' }); });
    await settle();
    expect(pageId()).toBeUndefined();
  }, 30_000);

  it('a file opened while the session is at the right: the session waits behind it and comes back', async () => {
    mount();
    await openSwarmOut();
    await openRun('First run');
    const file = await screen.findByTestId('swarm-out-review-file');
    await act(async () => { fireEvent.click(within(file).getAllByRole('button')[0]); });
    await settle();
    expect(toasts).toEqual([]);                                      // not refused as a file of the Hive
    expect(screen.getByTestId('run-session-strip')).toBeTruthy();
    expect(relayCalls('delete', 'S1')).toHaveLength(0);
    expect(pageId()).toBe('d1');
    await act(async () => { fireEvent.keyDown(screen.getByTestId('run-page'), { key: 'Escape' }); });
    await settle();
    expect(sessions()).toHaveLength(1);
    expect(relayCalls('post', 'S1')).toHaveLength(1);
  }, 30_000);

  it('a session behind a file is still there after a look at a chat', async () => {
    mount();
    await openSwarmOut();
    await openRun('First run');
    const file = await screen.findByTestId('swarm-out-review-file');
    await act(async () => { fireEvent.click(within(file).getAllByRole('button')[0]); });
    await settle();
    await click('back-to-chats');
    await click('nav-swarm-out');
    expect(relayCalls('delete', 'S1')).toHaveLength(0);
    await click('run-session-strip');
    expect(sessions()).toHaveLength(1);
    expect(relayCalls('delete', 'S1')).toHaveLength(0);
  }, 30_000);

  it.each([400, 404, 409])('a file that cannot be opened (%i) does not take the session away', async (status) => {
    fileStatus = status;
    mount();
    await openSwarmOut();
    await openRun('First run');
    const file = await screen.findByTestId('swarm-out-review-file');
    await act(async () => { fireEvent.click(within(file).getAllByRole('button')[0]); });
    await settle();
    expect(sessions()).toHaveLength(1);
    expect(toasts).toHaveLength(status === 400 ? 0 : 1);
  }, 30_000);

  it('of two files asked for in a row the last one opens, whichever is found first', async () => {
    let first = () => {};
    fileWait = new Promise((ok) => { first = ok; });
    mount();
    await openSwarmOut();
    await openRun('First run');
    const name = within(await screen.findByTestId('swarm-out-review-file')).getAllByRole('button')[0];
    await act(async () => { fireEvent.click(name); });
    fileWait = null;
    await act(async () => { fireEvent.click(name); });
    await settle();
    expect(screen.getByTestId('run-session-strip')).toBeTruthy();
    const opens = () => calls.filter((c) => c.url === '/workspace/file/resolve').length;
    const before = opens();
    first();
    await settle();
    expect(opens()).toBe(before);
  }, 30_000);

  it('a command answered after the person went to a chat closes the page, and leaves them in the chat', async () => {
    let done = () => {};
    discardWait = new Promise((ok) => { done = ok; });
    firstDiscardable = true;
    mount();
    await openSwarmOut();
    await act(async () => { openRunPage('d1', ['d1'], 'records'); });
    await settle();
    await click('run-page-session');
    await click('swarm-out-cmd-discard');
    await click('swarm-out-review-submit');
    await click('back-to-chats');
    done();
    await settle();
    expect(screen.queryByTestId('swarm-out-bar')).toBeNull();
    expect(screen.getByTestId('swarm-out-dashboard').style.display).toBe('none');
    expect(relayCalls('delete', 'S1')).toHaveLength(1);
    await click('nav-swarm-out');
    expect(pageId()).toBeUndefined();
    expect(sessions()).toHaveLength(0);
  }, 30_000);

  it('a session behind a file is left when the page goes to another run: closing the file does not bring the old run back', async () => {
    mount();
    await openSwarmOut();
    await act(async () => { openRunPage('d1', ['d1', 'd2']); });
    await settle();
    await click('run-page-session');
    const file = await screen.findByTestId('swarm-out-review-file');
    await act(async () => { fireEvent.click(within(file).getAllByRole('button')[0]); });
    await settle();
    await click('run-page-next');
    expect(relayCalls('delete', 'S1')).toHaveLength(1);
    await act(async () => { fireEvent.keyDown(screen.getByTestId('run-page'), { key: 'Escape' }); });
    await settle();
    expect(pageId()).toBe('d2');
    expect(sessions()).toHaveLength(0);
    expect(screen.getByTestId('swarm-out-chat-head')).toBeTruthy();
  }, 30_000);

  it('words left in the box of a session that takes none any more hold nothing up', async () => {
    messages = [{ id: 'u', session_id: 'S1', role: 'user', created_at: '2026-12-27T10:00:00', content: [{ type: 'text', text: 'do it' }] }];
    mount();
    await openSwarmOut();
    await act(async () => { openRunPage('d1', ['d1', 'd2']); });
    await settle();
    await click('run-page-session');
    fireEvent.change(box(), { target: { value: 'too late' } });
    relayEnded = true;
    act(() => sessionWorkStore.apply('S1', { tasks: [], unreachable: true, at: Date.now() }));
    await settle();
    expect(screen.queryByRole('textbox')).toBeNull();
    relayEnded = false;
    await click('run-page-next');
    expect(toasts).toEqual([]);
    expect(pageId()).toBe('d2');
    expect(sessions()[0].textContent).toContain('Second run');
  }, 30_000);

  it('a backend recovery starts the relay again', async () => {
    mount();
    await openSwarmOut();
    await openRun('First run');
    await act(async () => { window.dispatchEvent(new Event('swarm:backend-recovered')); });
    await settle();
    expect(relayCalls('post', 'S1')).toHaveLength(2);
  }, 30_000);

  it.each([[404, /not one this machine sent|不是这台电脑派出去的/], [409, /same id as a session on this machine|编号相同/]])(
    'a relay %i closes the session, says why, and leaves the page', async (status, said) => {
      relayStatus = status;
      mount();
      await openSwarmOut();
      await openRun('First run');
      expect(sessions()).toHaveLength(0);
      expect(toasts.some((m) => said.test(m))).toBe(true);
      expect(isRemote('S1')).toBe(false);
      expect(pageId()).toBe('d1');
    }, 30_000);

  // ── a session that cannot be read ──
  const why = () => screen.getByTestId('run-session-empty').dataset.why;
  const noWelcome = () => expect([...screen.getByTestId('chat-panel').querySelectorAll('[class*=welcome-]')].filter((x) => !x.closest('[style*="display: none"]'))).toEqual([]);

  it('the machine closed and nothing was kept (410): said in the conversation\'s place, with no message box', async () => {
    relayStatus = 410; messagesStatus = 410;
    mount();
    await openSwarmOut();
    await openRun('First run');
    expect(sessions()).toHaveLength(1);
    expect(why()).toBe('nothingKept');
    expect(within(screen.getByTestId('chat-panel')).queryByRole('textbox')).toBeNull();
    noWelcome();
  }, 30_000);

  it('the run went on in another session and nothing was kept: said so', async () => {
    relayContinued = true; messagesStatus = 410;
    mount();
    await openSwarmOut();
    await openRun('First run');
    expect(why()).toBe('continued');
    noWelcome();
  }, 30_000);

  it('the run was discarded (410): said so', async () => {
    firstDiscarded = true; relayStatus = 410; messagesStatus = 410;
    mount();
    await openSwarmOut();
    await act(async () => { getOverlayCtxBridge().openHiveSession!('S1', 'First run'); });
    await settle();
    expect(why()).toBe('discarded');
    noWelcome();
  }, 30_000);

  it('a Hive that does not answer says so, and Try again reads it and brings the input back', async () => {
    relayStatus = 502; messagesStatus = 502;
    mount();
    await openSwarmOut();
    await openRun('First run');
    expect(why()).toBe('unreachable');
    expect(screen.getByTestId('run-session-state').dataset.state).toBe('away');
    noWelcome();
    relayStatus = 200; messagesStatus = 200;
    messages = [{ id: 'u', session_id: 'S1', role: 'user', created_at: '2026-12-27T10:00:00', content: [{ type: 'text', text: 'do it' }] }];
    await click('hive-tab-retry');
    expect(screen.queryByTestId('run-session-empty')).toBeNull();
    expect(screen.getByText('do it')).toBeTruthy();
    expect(box()).toBeTruthy();
  }, 30_000);

  it('reading it failed while its machine is up: said so, with Try again; an empty one says nothing was said', async () => {
    messagesStatus = 500;
    mount();
    await openSwarmOut();
    await openRun('First run');
    expect(why()).toBe('unread');
    noWelcome();
    messagesStatus = 200;
    await click('hive-tab-retry');
    expect(why()).toBe('none');
    noWelcome();
  }, 30_000);

  it('a kept conversation of a Hive that does not answer: the line under it, with Try again', async () => {
    relayStatus = 502;
    messages = [{ id: 'u', session_id: 'S1', role: 'user', created_at: '2026-12-27T10:00:00', content: [{ type: 'text', text: 'do it' }] }];
    mount();
    await openSwarmOut();
    await openRun('First run');
    expect(screen.getByTestId('hive-tab-read-only').dataset.why).toBe('unreachable');
    expect(screen.queryByTestId('run-session-empty')).toBeNull();
    relayStatus = 200;
    const reads = () => calls.filter((c) => c.url.startsWith('/swarm-out/remote/S1/') && c.url.includes('/messages')).length;
    const before = reads();
    await click('hive-tab-retry');
    expect(screen.queryByTestId('hive-tab-read-only')).toBeNull();
    expect(reads()).toBe(before + 1);
  }, 30_000);

  it('an accepted run opens read-only: a line instead of the input', async () => {
    secondAccepted = true;
    mount();
    await openSwarmOut();
    await openRun('Second run');
    expect(sessions()).toHaveLength(1);
    expect(screen.getByTestId('hive-tab-read-only')).toBeTruthy();
    expect(screen.getByTestId('run-session-state').dataset.state).toBe('readOnly');
    await click('run-page-back');
    await openRun('First run');
    expect(screen.queryByTestId('hive-tab-read-only')).toBeNull();      // an open run takes messages
  }, 30_000);

  it('a run whose machine closed shows a line instead of the input, and says how to go on', async () => {
    relayEnded = true;
    messages = [
      { id: 'u', session_id: 'S1', role: 'user', created_at: '2026-12-27T10:00:00', content: [{ type: 'text', text: 'do it' }] },
      { id: 'a', session_id: 'S1', role: 'assistant', created_at: '2026-12-27T10:00:01', content: [
        { type: 'text', text: 'All done here.\n\n```next-steps\nPush the branch\n```' }, { type: 'turn_outcome', ended: 'completed' }] },
    ];
    mount();
    await openSwarmOut();
    await openRun('First run');
    expect(screen.getByText('All done here.')).toBeTruthy();
    expect(screen.queryByTestId('next-steps')).toBeNull();           // nothing can be sent
    expect(screen.getByTestId('hive-tab-read-only').dataset.why).toBe('ended');
    // another run, still up, takes messages
    relayEnded = false;
    await click('run-page-back');
    await openRun('Second run');
    expect(screen.queryByTestId('hive-tab-read-only')).toBeNull();
    expect(screen.getByTestId('next-steps')).toBeTruthy();
  }, 30_000);

  const TALK = [{ id: 'u', session_id: 'S1', role: 'user', created_at: '2026-12-27T10:00:00', content: [{ type: 'text', text: 'do it' }] }];

  it('asked for again after its machine closed, the open session turns read-only', async () => {
    messages = TALK;
    mount();
    await openSwarmOut();
    await openRun('First run');
    expect(screen.queryByTestId('hive-tab-read-only')).toBeNull();
    relayEnded = true;
    await act(async () => { getOverlayCtxBridge().openHiveSession!('S1', 'First run'); });
    await settle();
    expect(sessions()).toHaveLength(1);
    expect(relayCalls('post', 'S1')).toHaveLength(2);
    expect(screen.getByTestId('hive-tab-read-only').dataset.why).toBe('ended');
  }, 30_000);

  it('a run that hands its work back while its session is open turns it read-only', async () => {
    messages = TALK;
    mount();
    await openSwarmOut();
    await openRun('First run');
    relayEnded = true;
    act(() => sessionWorkStore.apply('S1', { tasks: [], unreachable: true, at: Date.now() }));   // the relay lost its Hive
    await settle();
    expect(screen.getByTestId('hive-tab-read-only').dataset.why).toBe('ended');
  }, 30_000);

  it('a link to Swarm Out settings opens them, from a chat and from a run\'s page with its session', async () => {
    mount();
    await waitFor(() => expect(screen.getByTestId('nav-swarm-out')).toBeTruthy(), { timeout: 5000 });
    expect(screen.queryByTestId('swarm-out-settings')).toBeNull();
    await act(async () => { openSwarmOutSettings(); });
    await settle();
    expect(screen.getByTestId('swarm-out-dashboard').style.display).not.toBe('none');
    expect(screen.getByTestId('swarm-out-settings')).toBeTruthy();
    await click('swarm-out-view-run');
    await openRun('First run');
    await act(async () => { openSwarmOutSettings(); });
    await settle();
    expect(screen.getByTestId('swarm-out-settings')).toBeTruthy();
    expect(pageId()).toBeUndefined();
    expect(sessions()).toHaveLength(0);
  }, 30_000);

  it('a link to a view, followed from a session, leaves the dispatch chat its own session, words and draft', async () => {
    savedTabs = {
      tabs: [{ id: 'a', title: 'mine', agentId: 'default', isNew: true },
        { id: SWARM_OUT_TAB_ID, title: 'Swarm Out', agentId: 'default', isNew: false, sessionId: 'HERE' }], activeTabId: 'a',
    };
    messages = [{ id: 'u', session_id: 'S1', role: 'user', created_at: '2026-12-27T10:00:00', content: [{ type: 'text', text: 'said on the Hive' }] }];
    mount();
    await openSwarmOut();
    fireEvent.change(await screen.findByRole('textbox', {}, { timeout: 5000 }), { target: { value: 'half a dispatch' } });
    const own = () => (calls.filter((c) => c.method === 'put' && c.url === '/settings/open-tabs').at(-1)?.data as { tabs: { id: string; sessionId?: string }[] } | undefined)?.tabs.find((x) => x.id === SWARM_OUT_TAB_ID)?.sessionId;
    for (const link of [openSwarmOutSettings, () => goSwarmOut('history')]) {
      await openRun('First run');
      expect(screen.getByText('said on the Hive')).toBeTruthy();
      await act(async () => { link(); });
      await settle();
      expect(sessions()).toHaveLength(0);
      expect(box().value).toBe('half a dispatch');
      expect(screen.queryByText('said on the Hive')).toBeNull();
      await waitFor(() => expect(own()).toBe('HERE'));
      await click('swarm-out-view-run');
    }
  }, 30_000);

  it('a link to a view, while the page holds words not sent: Stay leaves both sides as they are', async () => {
    mount();
    await openSwarmOut();
    await openRun('First run');
    await act(async () => { holdRunPage(true); openSwarmOutSettings(); });
    await settle();
    expect(sessions()).toHaveLength(1);
    await act(async () => { fireEvent.click(screen.getByText('Keep it open')); });
    await settle();
    expect(sessions()).toHaveLength(1);
    expect(pageId()).toBe('d1');
    // the same when the link was followed from a chat
    await click('back-to-chats');
    await act(async () => { openSwarmOutSettings(); });
    await settle();
    await act(async () => { fireEvent.click(screen.getByText('Keep it open')); });
    await settle();
    expect(sessions()).toHaveLength(1);
    expect(relayCalls('delete', 'S1')).toHaveLength(0);
  }, 30_000);

  // The Hive session's id must never become a session of the tab focus goes back to:
  // a send there would go to this machine's backend under the Hive session's id, which
  // creates a local session of that id, and the run could never be opened again.
  it.each([['left by the person', 200], ['closed by a relay 404', 404]])(
    'a session %s leaves its id on no local tab', async (_how, status) => {
      relayStatus = status;
      mount();
      await openSwarmOut();
      await openRun('First run');
      if (status === 200) await click('run-session-back');
      expect(sessions()).toHaveLength(0);
      const mark = calls.length;
      // open_tabs.json is written as soon as the tabs change: once with the Hive tab, then without it
      const puts = () => calls.filter((c) => c.method === 'put' && c.url === '/settings/open-tabs')
        .map((c) => (c.data as { tabs: { id: string; sessionId?: string }[] }).tabs);
      expect(puts().some((tabs) => tabs.some((t) => t.sessionId === 'S1'))).toBe(true);
      await waitFor(() => expect(puts().at(-1)!.filter((t) => t.sessionId === 'S1')).toEqual([]), { timeout: 5000 });
      expect(calls.slice(mark).some((c) => !c.url.startsWith('/swarm-out/') && c.url.includes('S1'))).toBe(false);
    }, 30_000);

  it('a saved session comes back with its run\'s page, its relay and proxy reads', async () => {
    savedTabs = {
      tabs: [
        { id: 'a', title: 'mine', agentId: 'default', isNew: true },
        { id: SWARM_OUT_TAB_ID, title: 'Swarm Out', agentId: 'default', isNew: true },
        { id: hiveTabId('S1'), title: 'First run · hive-a', agentId: 'default', isNew: false, sessionId: 'S1' },
      ],
      activeTabId: hiveTabId('S1'),
    };
    mount();
    await waitFor(() => expect(sessions()).toHaveLength(1), { timeout: 5000 });
    await settle();
    await waitFor(() => expect(pageId()).toBe('d1'));
    expect(relayCalls('post', 'S1')).toHaveLength(1);
    expect(calls.some((c) => c.url.startsWith('/swarm-out/remote/S1/') && c.url.includes('/messages'))).toBe(true);
    expect(calls.some((c) => c.url.startsWith('/chat/') && c.url.includes('S1'))).toBe(false);
  }, 30_000);
});
