/**
 * The library (../LibraryView; docs/design/2026-12-27-places.md): what the search finds, what is
 * new this week and who wrote it, everything by topic, the added folders. What scheduled jobs
 * wrote is a count, never mixed in. A file opens beside the page.
 */
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from 'vitest';
import type { TreeNode } from '../../../../types';

vi.mock('../../../../services/api', async (orig) => ({ ...(await orig<object>()), default: { get: vi.fn(), post: vi.fn() } }));
vi.mock('../../../../services/workspace', () => ({ workspaceService: { getTree: vi.fn(), expandDirectory: vi.fn() } }));
vi.mock('@tauri-apps/plugin-dialog', () => ({ open: vi.fn() }));
import api from '../../../../services/api';
import { workspaceService } from '../../../../services/workspace';
import { open as openDialog } from '@tauri-apps/plugin-dialog';
import { pageFiles } from '../../pageFiles';
import { LibraryView } from '../LibraryView';
import { served, type Served } from './viewFixtures';
import { asked, beside, click, mount, said, serve, serveInstead } from './viewHarness';

const get = api.get as unknown as Mock;
const post = api.post as unknown as Mock;
const TREE: TreeNode[] = [{ name: 'Knowledge', path: 'Knowledge', type: 'directory', children: [
  { name: 'Designs', path: 'Knowledge/Designs', type: 'directory', children: null }, { name: 'readme.md', path: 'Knowledge/readme.md', type: 'file' }] }];
let data: Served;
let done: () => void = () => {};
const start = () => { const m = mount(<LibraryView />); done = m.done; return m; };
const open = () => { serve(get, data); return start(); };
const rows = () => screen.queryAllByTestId('library-recent-item');
const type = (v: string) => act(async () => { fireEvent.change(screen.getByTestId('library-search'), { target: { value: v } }); });
const toasts = () => { const seen: string[] = []; const h = (e: Event) => seen.push((e as CustomEvent).detail.message); document.addEventListener('swarm:toast', h); return { seen, stop: () => document.removeEventListener('swarm:toast', h) }; };

beforeEach(() => {
  data = served();
  post.mockReset();
  (workspaceService.getTree as unknown as Mock).mockReset().mockResolvedValue(TREE);
  (workspaceService.expandDirectory as unknown as Mock).mockReset().mockResolvedValue([{ name: 'plan.md', path: 'Knowledge/Designs/plan.md', type: 'file' }]);
});
afterEach(() => done());

describe('what is new', () => {
  it('this week against last, by day, three days first; what jobs wrote is only a count', async () => {
    open();
    expect((await screen.findByTestId('library-week')).textContent).toBe('7 files added or updated this weeklast week 126');
    expect(screen.getAllByTestId(/^library-day-/)).toHaveLength(3);
    expect(rows()).toHaveLength(4);
    expect(screen.queryByText(/smoke canary/)).toBeNull();
    expect(said(screen.getByTestId('library-quiet-jobs'))).toBe('Written by scheduled jobs2');
    expect(said(screen.getByTestId('library-recent-more'))).toBe('Earlier: 1 day · 1 file');
    click('library-recent-more');
    expect(rows()).toHaveLength(5);
    click('library-quiet-jobs');
    expect(within(screen.getByTestId('library-jobs')).getAllByTestId('library-recent-item')).toHaveLength(2);
  });

  it('the week in one bar by who wrote it, jobs too, in the page’s one tinted card', async () => {
    const { container } = open();
    await screen.findByTestId('library-week');
    expect(container.querySelectorAll('.lk-focus')).toHaveLength(1);
    expect([...screen.getByTestId('library-week-bar').querySelectorAll('i')].map((i) => i.dataset.part)).toEqual(['cdf', 'chat', 'job']);
    expect(screen.getByTestId('library-week-by').textContent).toBe('Swarm distilled 2From chats 3Written by scheduled jobs 2');
  });

  it('a row says what the document is called, who wrote it and how many entries it got', async () => {
    open();
    await screen.findByTestId('library-fresh');
    expect(rows()[0].textContent).toContain('uvSwarm distilled · +4 entries · Library · 12:00');
    expect(rows()[1].textContent).toContain('Needs You, All Chats, Outputs and Brain as full pages');
    expect(rows()[1].textContent).toContain('from a chat · Designs');
    expect(rows()[2].textContent).toContain('flock is unreliable');
  });

  it('one source at a time; a source that is empty after a refresh takes its filter with it, for good', async () => {
    const { qc } = open();
    await screen.findByTestId('library-fresh');
    click('library-source-cdf');
    expect(rows()).toHaveLength(2);
    const chats = data.recent.items.filter((i) => i.source !== 'cdf');
    data = { ...data, recent: { ...data.recent, by_source: { cdf: 0, chat: 3, job: 2 }, items: chats } };
    serve(get, data);
    await act(async () => { await qc.invalidateQueries({ queryKey: ['library-recent'] }); });
    await waitFor(() => expect(screen.queryByTestId('library-source-cdf')).toBeNull());
    expect(rows()).toHaveLength(3);
    serve(get, served());
    await act(async () => { await qc.invalidateQueries({ queryKey: ['library-recent'] }); });
    expect((await screen.findByTestId('library-source-cdf')).getAttribute('aria-pressed')).toBe('false');
  });

  it('a file opens beside the page and ↑ ↓ walk the list on screen', async () => {
    open();
    await screen.findByTestId('library-fresh');
    act(() => rows()[0].click());
    expect(beside()).toBe('Knowledge/Library/uv.md');
    expect(rows()[0].getAttribute('aria-pressed')).toBe('true');
    fireEvent.keyDown(rows()[0], { key: 'ArrowDown' });
    expect(beside()).toBe('Knowledge/Designs/2026-12-27-places.md');
    // the jobs' list goes on where the page's ends, for as long as it is open
    click('library-quiet-jobs');
    act(() => rows()[3].click());
    fireEvent.keyDown(rows()[3], { key: 'ArrowDown' });
    expect(beside()).toBe('Knowledge/JobResults/2026-11-23-smoke-canary.md');
    // a search that came and went leaves the order of a list still open
    await type('uv');
    await screen.findAllByTestId('library-search-hit');
    await type('');
    act(() => rows()[3].click());
    fireEvent.keyDown(rows()[3], { key: 'ArrowDown' });
    expect(beside()).toBe('Knowledge/JobResults/2026-11-23-smoke-canary.md');
  });

  it('says the list is cut when the week holds more, only once all of it is shown', async () => {
    Object.assign(data.recent, { count: 260, this_week: 260, by_source: { cdf: 2, chat: 58, job: 200 } });
    open();
    await screen.findByTestId('library-fresh');
    expect(screen.queryByTestId('library-recent-capped')).toBeNull();
    click('library-recent-more');
    expect(screen.getByTestId('library-recent-capped').textContent).toBe('Only the newest 5 of 60 are listed.');
    // of the source chosen, never the jobs' files
    click('library-source-cdf');
    expect(screen.queryByTestId('library-recent-capped')).toBeNull();
  });

  it('names the logs Swarm archived by itself this week, not an older week’s', async () => {
    data.libraryHealth.auto_archived = { at: Date.now() / 1000 - 3600, count: 566 };
    open();
    expect((await screen.findByTestId('library-auto-archived')).textContent).toContain('566 files this week');
    done();
    data.libraryHealth.auto_archived = { at: Date.now() / 1000 - 9 * 86400, count: 566 };
    open();
    await screen.findByTestId('library-fresh');
    await waitFor(() => expect(asked(get, '/library/health')).toBe(1));
    expect(screen.queryByTestId('library-auto-archived')).toBeNull();
  });

  it('nothing this week, or only jobs, is said; a failed read is not "nothing"', async () => {
    data.recent = { ...data.recent, count: 0, this_week: 0, by_source: { cdf: 0, chat: 0, job: 0 }, items: [] };
    open();
    expect((await screen.findByTestId('library-week')).textContent).toContain('Nothing new in the last week.');
    expect(screen.queryByTestId('library-quiet-jobs')).toBeNull();
    done();
    data.recent = { ...served().recent, count: 2, this_week: 2, by_source: { cdf: 0, chat: 0, job: 2 }, items: served().recent.items.filter((i) => i.source === 'job') };
    open();
    expect((await screen.findByTestId('library-recent-none')).textContent).toBe('Only scheduled jobs wrote something this week.');
    done();
    serve(get, data);
    serveInstead(get, /recent/, () => Promise.reject(new Error('boom')));
    start();
    await screen.findByTestId('library-recent-error');
    const before = asked(get, '/library/recent');
    click('library-recent-retry');
    await waitFor(() => expect(asked(get, '/library/recent')).toBe(before + 1));
  });
});

describe('the search', () => {
  it('says how much it covers and finds what a chat would find, in place of what is new', async () => {
    open();
    await waitFor(() => expect(screen.getByTestId('library-search').getAttribute('placeholder')).toContain('5,842 files'));
    await type('uv');
    expect(await screen.findAllByTestId('library-search-hit')).toHaveLength(3);
    expect(get).toHaveBeenCalledWith('/library/search?q=uv');
    expect(screen.queryByTestId('library-fresh')).toBeNull();
    expect(screen.getByTestId('library-found-status').textContent).toBe('3 results for “uv”');
    expect(screen.getAllByTestId('library-search-hit')[1].textContent).toContain('docs · added folder');
    fireEvent.keyDown(screen.getByTestId('library-search'), { key: 'Escape' });
    expect(await screen.findByTestId('library-fresh')).toBeInTheDocument();
  });

  it('opens a note and a file of an added folder as they are; one in a project’s code is looked up first', async () => {
    open();
    serveInstead(get, /file\/resolve/, () => Promise.resolve({ data: { resolved_path: 'Projects/P/core/uv.py' } }));
    await type('uv');
    await screen.findAllByTestId('library-search-hit');
    click('library-search-hit', 0);
    expect(beside()).toBe('Knowledge/Library/uv.md');
    click('library-search-hit', 1);
    expect(beside()).toBe('/Users/x/Desktop/Decks/setup.md');
    expect(asked(get, 'file/resolve')).toBe(0);
    click('library-search-hit', 2);
    await waitFor(() => expect(beside()).toBe('Projects/P/core/uv.py'));
    expect(screen.getAllByTestId('library-search-hit')[2].getAttribute('aria-pressed')).toBe('true');
  });

  it('a file that is nowhere says so and leaves what is open; a later click wins', async () => {
    const said = toasts();
    open();
    let fail: () => void = () => {};
    serveInstead(get, /file\/resolve/, () => new Promise((_r, no) => { fail = () => no(new Error('404')); }));
    await type('uv');
    await screen.findAllByTestId('library-search-hit');
    click('library-search-hit', 2);
    await act(async () => { fail(); });
    expect(said.seen[0]).toContain('core/uv.py');
    click('library-search-hit', 2);
    click('library-search-hit', 0);
    await act(async () => { fail(); });
    expect(said.seen).toHaveLength(1);
    expect(beside()).toBe('Knowledge/Library/uv.md');
    said.stop();
  });

  it('a file found twice is one stop for ↓, and its other passage does not close it', async () => {
    const hits = data.found.hits as object[];
    data.found = { ...data.found, count: 4, hits: [hits[0], { ...hits[0], title: 'uv: running a tool' }, hits[1]] };
    open();
    await type('uv');
    const found = await screen.findAllByTestId('library-search-hit');
    const lit = () => found.map((h) => h.getAttribute('aria-pressed'));
    click('library-search-hit', 0);
    click('library-search-hit', 1);
    expect(beside()).toBe('Knowledge/Library/uv.md');
    expect(lit()).toEqual(['false', 'true', 'false']);
    fireEvent.keyDown(found[1], { key: 'ArrowDown' });
    expect(beside()).toBe('/Users/x/Desktop/Decks/setup.md');
    fireEvent.keyDown(found[1], { key: 'ArrowUp' });
    expect(beside()).toBe('Knowledge/Library/uv.md');
    click('library-search-hit', 1);
    expect(beside()).toBeNull();
    // folded away, a click on the other passage shows it again
    click('library-search-hit', 0);
    act(() => pageFiles.setSide('brain', 'folded'));
    click('library-search-hit', 1);
    expect(pageFiles.of('brain').side).toBe('split');
  });

  it('a search that did not run says so with a way to try again, never "nothing found"', async () => {
    data.found = { query: 'uv', hits: [], error: 'search unavailable' };
    open();
    await type('uv');
    expect(await screen.findByTestId('library-search-error')).toBeInTheDocument();
    expect(screen.queryByTestId('library-found-none')).toBeNull();
    data.found = { query: 'uv', count: 0, hits: [] };
    click('library-search-retry');
    expect(await screen.findByTestId('library-found-none')).toBeInTheDocument();
  });
});

describe('by topic', () => {
  it('is the live tree: a folder unfolds, a file opens beside the page and is lit', async () => {
    open();
    await screen.findByTestId('library-fresh');
    expect(workspaceService.getTree).not.toHaveBeenCalled();
    click('library-quiet-topics');
    const folder = await screen.findByText('Designs');
    act(() => folder.click());
    expect(await screen.findByText('plan.md')).toBeInTheDocument();
    act(() => screen.getByText('readme.md').click());
    expect(beside()).toBe('Knowledge/readme.md');
  });
});

describe('the added folders', () => {
  const show = async () => { await screen.findByTestId('library-fresh'); click('library-quiet-mounts'); };

  it('says for each what it is, whether it is found, when it was read; none of it is a warning', async () => {
    data.mounts.mounts.push({ id: 'gone', path: '/x/old', kind: 'docs', health: 'missing', enabled: true, last_synced: null }, { id: 'raw', path: '/x/raw', kind: 'code', health: 'fresh', enabled: true, last_synced: null });
    open();
    await show();
    expect(screen.getByTestId('library-mount-m1').textContent).toContain('foo/Users/x/repos/foo');
    expect(screen.getByTestId('library-mount-state-m1').textContent).toBe('code · can be searched');
    expect(screen.getByTestId('library-mount-sync-m1').textContent).toMatch(/^read \d\d-\d\d$/);
    expect(screen.getByTestId('library-mount-sync-m2').textContent).toBe('read 25 days ago');
    expect(screen.getByTestId('library-mount-state-gone').textContent).toBe('docs · path is gone');
    expect(screen.getByTestId('library-mount-state-raw').textContent).toBe('code · not read yet');
    expect(screen.getByTestId('library-mounts').innerHTML).not.toMatch(/warning/);
  });

  it('with none, one can still be added; a failed read has a way to try again', async () => {
    data.mounts = { count: 0, registry_ready: true, mounts: [] };
    open();
    await show();
    expect(await screen.findByTestId('library-mounts-none')).toBeInTheDocument();
    expect(screen.getByTestId('library-add-folder')).toBeInTheDocument();
    done();
    serve(get, data);
    serveInstead(get, /mounts/, () => Promise.reject(new Error('x')));
    start();
    await show();
    expect(await screen.findByTestId('library-mounts-error')).toBeInTheDocument();
    expect(screen.queryByTestId('library-mounts-none')).toBeNull();
  });

  it.each([['code', 'Added (code). It is being read'], ['docs', 'Added (docs). Its files are being read']])(
    'a %s folder just added is asked for again until it is read, then no more, even with the list closed', async (kind, says) => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      const said = toasts();
      try {
        let reads = 0;
        const one = (at: string | null) => ({ count: 1, registry_ready: true, mounts: [{ id: 'big', path: '/x/big', kind, health: 'fresh', enabled: true, last_synced: at }] });
        serve(get, data);
        serveInstead(get, /library\/mounts/, () => Promise.resolve({ data: ++reads <= 2 ? one(null) : one('2026-11-24 10:00:00') }));
        (openDialog as unknown as Mock).mockResolvedValue('/x/big');
        post.mockResolvedValue({ data: { kind, status: 'indexing' } });
        start();
        await show();
        expect((await screen.findByTestId('library-mount-big')).dataset.indexed).toBe('false');
        // one that is not read yet is not asked for on its own
        await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
        expect(reads).toBe(1);
        click('library-add-folder');
        await waitFor(() => expect(reads).toBe(2));
        expect(post).toHaveBeenCalledWith('/library/mounts?path=%2Fx%2Fbig');
        expect(said.seen.at(-1)).toContain(says);
        click('library-quiet-mounts');
        await act(async () => { await vi.advanceTimersByTimeAsync(3500); });
        await waitFor(() => expect(reads).toBe(3));
        click('library-quiet-mounts');
        expect(screen.getByTestId('library-mount-big').dataset.indexed).toBe('true');
        await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
        expect(reads).toBe(3);
      } finally { said.stop(); vi.useRealTimers(); }
    });

  it('what came of it is said: being read, refused, no folder picker here', async () => {
    const said = toasts();
    open();
    await show();
    (openDialog as unknown as Mock).mockResolvedValue('/x/a');
    post.mockResolvedValueOnce({ data: { kind: 'docs', status: 'indexing' } }).mockRejectedValueOnce(new Error('already added'));
    for (const n of [1, 2]) { click('library-add-folder'); await waitFor(() => expect(said.seen).toHaveLength(n)); await waitFor(() => expect(screen.getByTestId('library-add-folder')).toBeEnabled()); }
    (openDialog as unknown as Mock).mockRejectedValue(new Error('no dialog'));
    click('library-add-folder');
    await waitFor(() => expect(said.seen).toHaveLength(3));
    expect(said.seen[0]).toContain('being read in the background');
    expect(said.seen[1]).toBe('already added');
    expect(said.seen[2]).toContain('in chat');
    said.stop();
  });
});

it('how the library is used: four steps with this library’s own numbers', async () => {
  open();
  await screen.findByTestId('library-fresh');
  click('library-quiet-how');
  expect(screen.getByTestId('library-how-written').textContent).toBe('Written, 7 days7 filesSwarm distilled 2From chats 3 · Written by scheduled jobs 2');
  await waitFor(() => expect(screen.getByTestId('library-how-stored').textContent).toContain('34 MB in 2 folders of Knowledge/'));
  expect(screen.getByTestId('library-how-stored').textContent).toContain('+ 2 added folders');
  expect(screen.getByTestId('library-how-indexed').textContent).toContain('Full text');
  expect(screen.getByTestId('library-how-recalled').textContent).toContain('Every session');
});
