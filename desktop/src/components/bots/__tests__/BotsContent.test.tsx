/**
 * The Bots page as a whole (docs/design/2026-12-27-bots-redesign.md).
 *
 * Invariants under test:
 *   - it opens on the overview; the roster lists every Bot in its group, with the backend's
 *     count and a line in words, and their sum on the overview;
 *   - External Bots and the jobs add nothing to that number;
 *   - what a Bot cannot do is a mark on its row and a sentence over its work, never instead of it;
 *   - work and settings never share a page: the gear opens a Bot's settings and leads back;
 *   - a reply being written survives another Bot, the page's name, and closing the page;
 *   - the Inbox is there and works before the roster is read, and when it cannot be;
 *   - a link opens a Bot, a gear page or one item, where the item is now; an item no longer
 *     waiting is said so; a Bot the roster lacks is read again once, then said not found;
 *   - twenty Bots: a search, and Alt+arrows walk the list.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { OPEN_SETTINGS_EVENT } from '../../common/settingsEvents';
import { PAGE_HOME_EVENT } from '../../layout/pageBar';
import { detail, due, item, job, openBots, row, serve, writeNow } from './harness';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const byId = (id: string) => screen.getByTestId(id);
const open = async (id: string) => fireEvent.click(await screen.findByTestId(`bots-item-${id}`));
const showing = () => byId('bots-work').getAttribute('data-bot');
const text = (id: string) => byId(id).textContent;

const INBOX = row('inbox', { name: 'Inbox Bot', attention_count: 3, waits: { reply: 2, due: 1 } });
const GITHUB = row('github', { kind: 'channel', group: 'external', name: undefined, waits: { post: 2, unsure: 5, answer: 1 } });
const SIGNALS = row('signals', { kind: 'channel', group: 'external', name: undefined, fresh: 5 });
const items = { 'inbox/reply': [item('r1'), item('r2')], 'inbox/aware': [due('a1', 1)], 'github/proposed': [item('p1', { lane: 'proposed', bot: 'github', source_kind: 'github', confidence: 8 })] };

describe('the roster and the overview', () => {
  it('opens on the overview: what waits, by Bot, and what is new, without it', async () => {
    const { inbox } = serve({ roster: [row('ops', { attention_count: 1, waits: { escalation: 1 } }), INBOX, GITHUB, SIGNALS], items,
      details: [detail('inbox'), detail('ops')], jobs: [job('a'), job('b', { lastStatus: 'failed', name: 'Nightly (the long one)' })] });
    inbox.trendSummary.mockResolvedValue({ generated_at: null, points: [{ title: 'A new agent runtime', why: 'w', source_label: 'rss', item_id: null, url: '', sources: [] }],
      feeds: 1, watched_repos: 0, day: '', read_from: 9, earlier: [], repositories: [], models: [] });
    openBots();
    await waitFor(() => expect(text('bot-title')).toBe('4 things wait for you'));
    expect(text('bots-total')).toBe('4');
    expect(text('bots-count-inbox')).toBe('3');
    expect(screen.queryByTestId('bots-count-github')).toBeNull();
    expect(text('bots-item-inbox')).toContain('2 waiting · 1 due soon');
    expect(text('bots-item-github')).toContain('2 to post · 1 wrote back');
    expect(text('bots-item-:jobs')).toContain('2 jobs · 1 failing');
    // the Inbox first, whatever order the backend lists
    const rows = [...byId('bots-roster').querySelectorAll('[data-testid^="bots-item-"]')].map((x) => x.getAttribute('data-testid'));
    expect(rows).toEqual(['bots-item-home', 'bots-item-inbox', 'bots-item-ops', 'bots-item-github', 'bots-item-signals', 'bots-item-:jobs', 'bots-item-add']);
    // by what there is to do: the numbers on top add up to the title, each over its own section
    expect([...byId('look-tally').children].map((x) => x.querySelector('b')?.textContent)).toEqual(['2', '1', '1']);
    await waitFor(() => expect(byId('bots-first').textContent).toContain('Ask of r1'));
    expect(within(byId('bots-part-reply-inbox')).getAllByTestId('bots-card-thing').map((x) => x.querySelector('small')?.textContent)).toEqual(['Person r2']);
    expect(byId('bots-part-due-inbox').querySelector('.lk-date i')?.textContent).toBe('Tomorrow');
    expect(byId('bots-part-asks-ops')).toBeTruthy();
    expect(byId('bots-cards').textContent).not.toContain('GitHub');
    await waitFor(() => expect(text('bots-news-signals')).toContain('A new agent runtime'));
    expect(text('bots-news-:jobs')).toMatch(/1 failing.*Nightly/);
  });

  it('a thing on a card opens that thing', async () => {
    serve({ roster: [INBOX], items, details: [detail('inbox')] });
    openBots();
    await waitFor(() => expect(screen.getAllByTestId('bots-card-thing')).toHaveLength(2));
    fireEvent.click(screen.getAllByTestId('bots-card-thing')[0]);
    expect((await screen.findByTestId('inbox-ask')).textContent).toBe('Ask of r2');
  });

  it('who waits on top has the whole draft to read, and a chat to work it out in; it is sent from the Inbox only', async () => {
    const { inbox } = serve({ roster: [INBOX], items, details: [detail('inbox')] });
    const { onDispatch } = openBots();
    await waitFor(() => expect(byId('bots-first').textContent).toContain('Draft for r1'));
    expect(byId('bots-first-draft').querySelector('.lk-cut, .lk-cut2')).toBeNull();
    fireEvent.click(byId('bots-first-discuss'));
    expect(onDispatch.mock.calls[0][0]).toContain('inbox draft --item r1 ');
    expect(onDispatch.mock.calls[0][0]).toContain('```draft-reply\nDraft for r1\n```');
    expect(onDispatch.mock.calls[0][1]).toEqual({ autoSend: true });
    expect(screen.queryByTestId('inbox-send')).toBeNull();
    expect(inbox.markShown).not.toHaveBeenCalled();             // recorded where it can be sent from
    fireEvent.click(byId('bots-first-open'));
    expect((await screen.findByTestId('inbox-ask')).textContent).toBe('Ask of r1');
  });

  it('done on the overview puts it away as in the Inbox: the next one comes, and it can be taken back', async () => {
    const { inbox } = serve({ roster: [INBOX], items: { ...items }, details: [detail('inbox')] });
    openBots();
    const done = await screen.findByTestId('bots-first-done');
    done.focus();
    fireEvent.click(done, { detail: 1 });
    expect(byId('bots-first').getAttribute('data-item-id')).toBe('r2');
    expect(document.activeElement).not.toBe(byId('bots-first-done'));     // a held key does not go on to the next one
    fireEvent.click(byId('bots-first-done'), { detail: 2 });
    expect(byId('bots-first').getAttribute('data-item-id')).toBe('r2');
    expect(text('bot-title')).toBe('2 things wait for you');
    fireEvent.click(byId('bots-undo'));
    expect(byId('bots-first').getAttribute('data-item-id')).toBe('r1');
    fireEvent.click(byId('bots-first-done'));
    await writeNow();
    expect(inbox.action).toHaveBeenCalledWith('r1', 'dismiss', undefined, expect.any(String));
  });

  it('a section whose rows cannot be read says so, and still leads to its Bot', async () => {
    const { inbox } = serve({ roster: [INBOX], details: [detail('inbox')] });
    inbox.items.mockRejectedValue(new Error('down'));
    openBots();
    await waitFor(() => expect(screen.getAllByTestId('bots-part-unread')[0].textContent).toContain('cannot be read'));
    fireEvent.click(byId('bots-part-go-reply-inbox'));
    expect(showing()).toBe('inbox');
  });

  it('a number whose rows went meanwhile is read again, not said to be loading', async () => {
    const { bots } = serve({ roster: [INBOX], details: [detail('inbox')] });
    openBots();
    await waitFor(() => expect(screen.getAllByTestId('bots-part-unread')[0].textContent).toContain('just changed'));
    await waitFor(() => expect(bots.roster.mock.calls.length).toBeGreaterThan(1));
  });

  it('a quiet Bot takes one line, and an unknown count shows no number', async () => {
    serve({ roster: [row('ops', { name: 'Ops', attention_count: null })] });
    openBots();
    const r = await screen.findByTestId('bots-item-ops');
    expect(r.hasAttribute('data-quiet')).toBe(true);
    expect(r.querySelector('.bt-row-text')?.textContent).toBe('Ops');
    expect(screen.queryByTestId('bots-count-ops')).toBeNull();
    await waitFor(() => expect(text('bot-title')).toBe('Not everything could be counted'));
    expect(text('bots-unknown')).toContain('Ops');
    expect(screen.queryByTestId('bot-calm')).toBeNull();
  });

  it('nothing is said to wait for no one while the list is being read, or cannot be', async () => {
    const { bots } = serve({ roster: [] });
    let fail: (e: Error) => void = () => undefined;
    bots.roster.mockImplementationOnce(() => new Promise((_ok, no) => { fail = no; }));
    openBots();
    await screen.findByTestId('bots-list-loading');
    expect(screen.queryByTestId('bot-title')).toBeNull();
    await act(async () => { fail(new Error('down')); });
    await screen.findByTestId('bots-home-error');
    expect(screen.queryByTestId('bot-title')).toBeNull();
    expect(screen.queryByTestId('bot-calm')).toBeNull();
  });

  it('a Bot that cannot reach the model leads to the app\'s model settings', async () => {
    serve({ roster: [row('ops', { status: 'offline', status_code: 'no_model', status_params: { kind: 'credentials' } })] });
    const asked = vi.fn();
    window.addEventListener(OPEN_SETTINGS_EVENT, asked);
    openBots();
    fireEvent.click(await screen.findByTestId('bots-stopped-action'));
    window.removeEventListener(OPEN_SETTINGS_EVENT, asked);
    expect(asked).toHaveBeenCalledTimes(1);
  });

  it('folded, each Bot still has its name for a screen reader, and a search is not left on', async () => {
    serve({ roster: [INBOX, ...Array.from({ length: 11 }, (_, i) => row(`b${i}`, { name: `Bot ${i}` }))] });
    openBots();
    fireEvent.change(await screen.findByTestId('bots-find'), { target: { value: 'Bot 3' } });
    fireEvent.keyDown(byId('bots-find'), { key: 'ArrowDown', altKey: true });    // moves the caret there
    expect(showing()).toBe(':home');
    fireEvent.click(byId('bots-slim'));
    expect(byId('bots-item-home')).toBeTruthy();
    expect(byId('bots-item-inbox').getAttribute('aria-label')).toMatch(/^Inbox, .*waiting$/);
  });

  it.each([['offline', {}, 'warning', 'Offline'], ['paused', {}, 'off', 'Paused'], ['online', { failed: 3, last_reason: 'x' }, 'error', 'Its last runs failed'],
    ['online', {}, null, ''], ['working', {}, null, ''], ['connecting', {}, null, '']] as const)('a Bot that is %s %j is marked %s', async (status, status_params, tone, words) => {
    serve({ roster: [row('ops', { status, status_code: status, status_params })] });
    openBots();
    const mark = (await screen.findByTestId('bots-item-ops')).querySelector('i');
    expect(mark?.getAttribute('data-tone') ?? null).toBe(tone);
    if (tone) expect(text('bots-item-ops')).toContain(words);
  });

  it('several Bots stopped by one cause are one line, with their names', async () => {
    const off = { status: 'offline' as const, status_code: 'no_model', status_params: { kind: 'credentials' } };
    serve({ roster: [row('a', { name: 'Alpha', ...off }), row('b', { name: 'Beta', ...off })] });
    openBots();
    await waitFor(() => expect(screen.getAllByTestId('bots-stopped')).toHaveLength(1));
    expect(text('bots-stopped')).toContain('Alpha, Beta');
  });

  it('many Bots: a search finds one, and Alt+Down walks the list', async () => {
    serve({ roster: [INBOX, ...Array.from({ length: 12 }, (_, i) => row(`b${i}`, { name: `Bot number ${i}` }))], items,
      details: [detail('inbox'), detail('b0'), detail('b11')] });
    openBots();
    fireEvent.change(await screen.findByTestId('bots-find'), { target: { value: 'number 11' } });
    expect(screen.queryByTestId('bots-item-inbox')).toBeNull();
    fireEvent.keyDown(byId('bots-find'), { key: 'Enter' });
    expect(showing()).toBe('b11');
    fireEvent.click(byId('bots-item-home'));
    fireEvent.keyDown(document.body, { key: 'ArrowDown', altKey: true });
    fireEvent.keyDown(document.body, { key: 'ArrowDown', altKey: true });
    expect(showing()).toBe('b0');
    fireEvent.keyDown(document.body, { key: 'ArrowUp', altKey: true });
    expect(showing()).toBe('inbox');
  });
});

describe('one Bot', () => {
  it('its settings are behind the gear, its work never shows them, and the gear leads back', async () => {
    serve({ roster: [INBOX], items, details: [detail('inbox')] });
    openBots({ target: { bot: 'inbox' } });
    await screen.findByTestId('inbox-ask');
    expect(screen.queryByTestId('bot-settings')).toBeNull();
    await waitFor(() => expect(byId('bots-gear')).toBeTruthy());
    fireEvent.click(byId('bots-gear'));
    await screen.findByTestId('bot-settings');
    expect(screen.queryByTestId('inbox-ask')).toBeNull();
    expect([...byId('bot-gear').querySelectorAll('[role=tab]')].map((x) => x.textContent)).toEqual(['Settings', 'Sent', 'Runs', 'Weekly report']);
    fireEvent.click(byId('bots-gear'));
    expect(await screen.findByTestId('inbox-ask')).toBeTruthy();
  });

  it('External Signals has only its channels behind the gear', async () => {
    serve({ roster: [SIGNALS] });
    openBots({ target: { bot: 'signals', tab: 'settings' } });
    await screen.findByTestId('inbox-channels');
    expect(byId('bot-gear').querySelectorAll('[role=tab]')).toHaveLength(0);
    expect(screen.queryByTestId('bot-settings')).toBeNull();
  });

  it('says why it stopped over its work, which stays', async () => {
    serve({ roster: [{ ...INBOX, status: 'offline', status_code: 'no_model', status_params: { kind: 'credentials' } }], items, details: [detail('inbox')] });
    openBots({ target: { bot: 'inbox' } });
    expect((await screen.findByTestId('bot-stop')).textContent).toMatch(/sign|AWS/i);
    expect(await screen.findByTestId('inbox-ask')).toBeTruthy();
  });

  it('a draft Bot is its enable form', async () => {
    const { bots } = serve({ roster: [row('new', { draft: true, attention_count: 1, waits: { draft: 1 } })] });
    bots.draft.mockResolvedValue({ draft: null, problems: [], definition: 'name: new', definition_sha: 'x', inputs: [], triggers: [], sop: { text: '# S', sha: 's' }, scripts: [] });
    openBots({ target: { bot: 'new' } });
    expect(await screen.findByTestId('bot-draft-new')).toBeTruthy();
    expect(bots.detail).not.toHaveBeenCalled();
    expect(screen.queryByTestId('bots-gear')).toBeNull();
  });
});

describe('a reply being written is kept', () => {
  it('by another Bot, by the page\'s name, and by closing the page', async () => {
    serve({ roster: [INBOX, GITHUB], items, details: [detail('inbox')] });
    const first = openBots({ target: { bot: 'inbox' } });
    fireEvent.change(await screen.findByTestId('inbox-draft'), { target: { value: 'Half of my answer' } });
    await open('github');
    fireEvent(window, new CustomEvent(PAGE_HOME_EVENT));
    expect(showing()).toBe(':home');
    await open('inbox');
    expect((await screen.findByTestId('inbox-draft') as HTMLTextAreaElement).value).toBe('Half of my answer');
    first.unmount();
    openBots({ target: { bot: 'inbox' } });
    expect((await screen.findByTestId('inbox-draft') as HTMLTextAreaElement).value).toBe('Half of my answer');
  });
});

describe('the Inbox does not wait on the Bots', () => {
  it('is there and works before the roster answers', async () => {
    const { bots } = serve({ items });
    bots.roster.mockImplementation(() => new Promise(() => undefined));
    openBots();
    await open('inbox');
    expect((await screen.findByTestId('inbox-ask')).textContent).toBe('Ask of r1');
    expect(byId('bots-list-loading')).toBeTruthy();
  });

  it('a roster that cannot be read is said in the roster', async () => {
    const { bots } = serve({ items });
    bots.roster.mockRejectedValue(new Error('down'));
    openBots({ target: { bot: 'inbox' } });
    expect((await screen.findByTestId('inbox-ask')).textContent).toBe('Ask of r1');
    expect(byId('bots-roster').contains(await screen.findByTestId('bots-load-error'))).toBe(true);
  });

  it('the external Bots missing for want of a read are said to be missing', async () => {
    const { bots } = serve();
    bots.roster.mockResolvedValue({ bots: [INBOX], channels_readable: false });
    openBots();
    expect(await screen.findByTestId('bots-channels-error')).toBeTruthy();
  });
});

describe('opened from outside', () => {
  it('a link to an item opens it, on the Bot that has it now', async () => {
    serve({ roster: [INBOX, GITHUB], items, details: [detail('inbox')] });
    const { rerender } = openBots({ target: { bot: 'inbox', item: 'r2' } });
    await waitFor(() => expect(text('inbox-ask')).toBe('Ask of r2'));
    rerender({ target: { bot: 'inbox', item: 'p1' } });      // an old link, from when GitHub was in the Inbox
    await waitFor(() => expect(showing()).toBe('github'));
    expect((await screen.findByTestId('github-pair')).getAttribute('data-item-id')).toBe('p1');
  });

  it('a link opens what is folded away where it is, never another item in its place', async () => {
    serve({ roster: [INBOX, GITHUB], details: [detail('inbox')], items: { ...items,
      'github/proposed': [item('sure', { lane: 'proposed', source_kind: 'github', confidence: 9 }), item('low', { lane: 'proposed', source_kind: 'github', confidence: 4 })],
      'inbox/aware': [due('n1', -3, { batch: 'b' }), due('n2', -3, { batch: 'b' })] } });
    const { rerender } = openBots({ target: { bot: 'github', item: 'low' } });
    await waitFor(() => expect(byId('bot-line-low').hasAttribute('data-open')).toBe(true));
    expect(document.activeElement).toBe(byId('bot-line-low').querySelector('button'));
    rerender({ target: { bot: 'inbox', item: 'n2' } });
    await waitFor(() => expect(byId('bot-line-n1').hasAttribute('data-open')).toBe(true));
  });

  it('a link to what was just put away opens nothing in its place', async () => {
    serve({ roster: [INBOX], items, details: [detail('inbox')] });
    const { rerender } = openBots({ target: { bot: 'inbox' } });
    await screen.findByTestId('inbox-done');
    fireEvent.click(byId('inbox-done'));
    rerender({ target: { bot: 'inbox', item: 'r1' } });
    await waitFor(() => expect(screen.getAllByTestId('bots-toast').map((x) => x.textContent).join()).toContain('no longer waiting'));
  });

  it('a list that could not be read is not "no longer waiting"', async () => {
    const { inbox } = serve({ roster: [INBOX], details: [detail('inbox')] });
    inbox.items.mockRejectedValue(new Error('down'));
    openBots({ target: { bot: 'inbox', item: 'x' } });
    expect((await screen.findByTestId('bots-toast')).textContent).toBe("Couldn't load the Inbox.");
  });

  it('an item no longer waiting is said so; no other one stands for it', async () => {
    serve({ roster: [INBOX], items, details: [detail('inbox')] });
    openBots({ target: { bot: 'inbox', item: 'gone' } });
    expect((await screen.findByTestId('bots-toast')).textContent).toContain('no longer waiting');
  });

  it('a link that comes while it is open is opened too, on the page it names', async () => {
    serve({ roster: [INBOX, row('ops')], items, details: [detail('inbox'), detail('ops')] });
    const { rerender } = openBots();
    await screen.findByTestId('bots-item-ops');
    rerender({ target: { bot: 'ops', tab: 'report' } });
    await waitFor(() => expect(byId('bot-gear').getAttribute('data-tab')).toBe('report'));
  });

  it('a Bot the roster lacks is read again once, then said not found', async () => {
    const { bots } = serve({ roster: [INBOX], items });
    openBots({ target: { bot: 'ghost' } });
    expect((await screen.findByTestId('bot-calm')).textContent).toContain('ghost');
    expect(bots.roster).toHaveBeenCalledTimes(2);
  });

  it('the jobs surface opens the jobs, and asked again comes back to them', async () => {
    serve({ roster: [INBOX], items, jobs: [job('a')], details: [detail('inbox')] });
    openBots({ startOn: 'jobs' });
    await screen.findByTestId('jobs-roster');
    await open('inbox');
    fireEvent(window, new CustomEvent('swarm:show-jobs'));
    expect(await screen.findByTestId('jobs-roster')).toBeTruthy();
  });
});
