/**
 * Memory (../MemoryView; docs/design/2026-12-27-places.md): the entries are
 * read there, corrections first; the search reaches the archives; an entry that is not right is
 * withdrawn, or written about in a chat when it cannot be. The files and their size are a view of
 * their own (../ContextFilesView). A read that failed says so and never looks like "nothing".
 */
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from 'vitest';

vi.mock('../../../../services/api', async (orig) => ({ ...(await orig<object>()), default: { get: vi.fn(), post: vi.fn() } }));
import api, { ApiError } from '../../../../services/api';
import { ContextFilesView } from '../ContextFilesView';
import { MemoryView } from '../MemoryView';
import { PER_FILE, isoDay, served, type Served } from './viewFixtures';
import { asked, beside, click, mount, said, serve, serveInstead } from './viewHarness';

const get = api.get as unknown as Mock;
const post = api.post as unknown as Mock;
let data: Served;
let done: () => void = () => {};
const open = () => { serve(get, data); const m = mount(<MemoryView title="Memory" />); done = m.done; return m; };
const rows = (source: string) => screen.queryAllByTestId(`memory-entry-${source}`);
const head = (row: HTMLElement) => within(row).getAllByRole('button')[0];
const type = (v: string) => act(async () => { fireEvent.change(screen.getByTestId('memory-search'), { target: { value: v } }); });

beforeEach(() => { data = served(); post.mockReset().mockResolvedValue({ data: { revision: 'r' } }); });
afterEach(() => { done(); });

describe('the entries', () => {
  it('the first line is how many; corrections, then judgments, then the person’s rules, each newest first', async () => {
    open();
    await waitFor(() => expect(screen.getByText(/^Every reply carries these 18 entries · /)).toBeInTheDocument());
    expect(screen.getByTestId('place-title')).toHaveTextContent(/^Memory$/);
    expect(screen.getByText(/8 you corrected · 8 judgments across chats · 2 rules of yours · 5 from this week/)).toBeInTheDocument();
    const zones = screen.getAllByTestId(/^memory-zone-/);
    expect(zones.map((z) => z.dataset.testid)).toEqual(['memory-zone-corrections', 'memory-zone-judgments', 'memory-zone-rules']);
    expect(said(head(rows('evolution')[0]))).toBe(`Say where a number comes fromC261 · ${isoDay(0).slice(5)}`);
    // what Swarm learned to do is no correction
    expect(within(zones[1]).getByText('Reading a long log from its end')).toBeInTheDocument();
  });

  it('what was corrected is the page’s one tinted card, each list says how many it holds, the other two stand side by side', async () => {
    const { container } = open();
    const zone = await screen.findByTestId('memory-zone-corrections');
    expect([...container.querySelectorAll('.lk-focus')]).toEqual([zone.querySelector('.lk-focus')]);
    expect(screen.getAllByTestId(/^memory-zone-/).map((z) => z.querySelector('.lk-count')?.textContent)).toEqual(['8', '8', '2']);
    expect(screen.getByTestId('memory-zone-judgments').parentElement).toBe(screen.getByTestId('memory-zone-rules').parentElement);
  });

  it('what a correction is noticed by is said once its row is open', async () => {
    data.memory.entries = [{ ...data.memory.entries[0], title: 'Ask before a push; the signal is a branch no one named' }] as never;
    open();
    await waitFor(() => expect(rows('memory')).toHaveLength(1));
    const row = rows('memory')[0];
    expect(head(row).textContent).toContain('Ask before a push');
    expect(head(row).textContent).not.toContain('signal');
    act(() => head(row).click());
    expect(head(row).textContent).toContain('the signal is a branch no one named');
    act(() => head(row).click());
    // a search that finds those words shows them
    await type('no one named');
    expect(head(rows('memory')[0]).querySelector('mark')?.textContent).toBe('no one named');
  });

  it('opens in place on its whole text, which stays text, with the file beside the page', async () => {
    open();
    const row = (await screen.findByText(/in a shared checkout/)).closest('.pl-entry') as HTMLElement;
    act(() => head(row).click());
    expect(row.textContent).toContain('The id was <task_id>.');
    expect(row.querySelector('code')?.textContent).toBe('git stash');
    act(() => within(row).getByTestId('memory-entry-file').click());
    expect(beside()).toBe('.context/MEMORY.md');
    expect(screen.getByTestId('memory-view')).toBeInTheDocument();
  });

  it('shows the first six of a list, then all', async () => {
    open();
    const zone = await screen.findByTestId('memory-zone-corrections');
    expect(within(zone).getAllByTestId('memory-entry-evolution')).toHaveLength(6);
    act(() => within(zone).getByTestId('memory-more').click());
    expect(within(zone).getAllByTestId('memory-entry-evolution')).toHaveLength(8);
  });

  it('a kind shows only its entries, across the files; all brings back the rest', async () => {
    open();
    await screen.findByTestId('memory-zone-rules');
    expect(screen.getByTestId('memory-type-correction').textContent).toBe('correction 7');
    click('memory-type-pitfall');
    expect(screen.getAllByTestId(/^memory-entry-/)).toHaveLength(2);
    expect(screen.queryByTestId('memory-zone-corrections')).toBeNull();
    click('memory-type-all');
    expect(screen.getByTestId('memory-zone-corrections')).toBeInTheDocument();
  });

  it('an entry with an id and no title of its own shows the id once', async () => {
    data.evolution.entries = [{ ...data.evolution.entries[0], title: 'K009 | 2026-11-20', id: 'K009', label: '', type: 'competence' }] as never;
    open();
    await waitFor(() => expect(rows('evolution')).toHaveLength(1));
    expect(head(rows('evolution')[0]).textContent?.match(/K009/g)).toHaveLength(1);
    expect(head(rows('evolution')[0]).textContent).not.toContain('|');
  });

  it('nothing learned yet says so and what makes it grow', async () => {
    for (const k of ['memory', 'evolution', 'rules'] as const) data[k] = { nodes: [], entries: [], total: 0 };
    open();
    expect(await screen.findByTestId('memory-none')).toBeInTheDocument();
    expect(screen.queryByTestId('memory-type')).toBeNull();
  });
});

describe('loading and failing', () => {
  it('says it is loading, and never a number before it knows', async () => {
    get.mockReset().mockReturnValue(new Promise(() => {}));
    ({ done } = mount(<MemoryView title="Memory" />));
    expect(screen.getByTestId('memory-loading')).toBeInTheDocument();
    expect(screen.getByTestId('place-title').textContent).not.toMatch(/\d/);
    expect(screen.queryByTestId('memory-none')).toBeNull();
  });

  it('one file that cannot be read says so with a way to try again; the others are there', async () => {
    serve(get, data);
    serveInstead(get, /source=evolution/, () => Promise.reject(new ApiError({ code: 'SERVICE_UNAVAILABLE', message: 'down' }, 503)));
    ({ done } = mount(<MemoryView title="Memory" />));
    expect((await screen.findByTestId('memory-error')).textContent).toContain('does not mean there is nothing');
    await waitFor(() => expect(rows('memory').length).toBeGreaterThan(0));
    // half a count is no count
    expect(screen.getByTestId('place-title').textContent).not.toMatch(/\d/);
    const before = asked(get, 'brain-graph?source=evolution');
    click('memory-retry');
    await waitFor(() => expect(asked(get, 'brain-graph?source=evolution')).toBe(before + 1));
  });

  it('a request the backend refuses is not called an outage', async () => {
    serve(get, data);
    serveInstead(get, /brain-graph/, () => Promise.reject(new ApiError({ code: 'VALIDATION_FAILED', message: 'bad' }, 400)));
    vi.spyOn(console, 'error').mockImplementation(() => {});
    ({ done } = mount(<MemoryView title="Memory" />));
    const err = await screen.findByTestId('memory-error');
    expect(err.textContent).toContain('HTTP 400');
    expect(err.textContent).not.toContain('may not be running');
  });
});

describe('the search', () => {
  it('finds what an entry says, not only its title, and shows the words', async () => {
    open();
    await screen.findByTestId('memory-zone-rules');
    await type('lost twice');
    expect(rows('memory')).toHaveLength(1);
    expect(head(rows('memory')[0]).querySelector('mark')?.textContent).toBe('lost twice');
    expect(screen.queryByTestId('memory-zone-corrections')).toBeNull();
  });

  it('reaches both files’ archives; a hit opens on what was found, its file beside the page', async () => {
    data.archiveHits.results = [{ title: 'An old pitfall', snippet: 'the body', source_file: '.context/Archives/MEMORY-archive-2026-10.md', shard: 'MEMORY-archive-2026-10.md' }];
    open();
    await waitFor(() => expect(screen.getByTestId('memory-search').getAttribute('placeholder')).toBe('Search, with 3 archives'));
    await type('pitfall');
    const hit = await screen.findByTestId('memory-archive-hit');
    expect(get.mock.calls.map((c) => c[0])).toEqual(expect.arrayContaining(['/eval/archive-search?source=memory&q=pitfall', '/eval/archive-search?source=evolution&q=pitfall']));
    act(() => head(hit).click());
    expect(hit.textContent).toContain('the body');
    act(() => within(hit).getByTestId('memory-archive-file').click());
    expect(beside()).toBe('.context/MEMORY-archive-2026-10.md');
  });

  it('while other words are typed, what the archives held for the old ones is gone', async () => {
    data.archiveHits.results = [{ title: 'An old pitfall', snippet: 'x', source_file: '', shard: 'MEMORY-archive-2026-10.md' }];
    open();
    await screen.findByTestId('memory-zone-rules');
    await type('pitfall');
    await screen.findByTestId('memory-archive-hit');
    await type('principle');
    expect(screen.queryByTestId('memory-archive-hit')).toBeNull();
  });

  it('nothing found says so; Escape clears the words before it reaches the page', async () => {
    open();
    await screen.findByTestId('memory-zone-rules');
    await type('zzqx');
    await waitFor(() => expect(screen.getByTestId('memory-found-status').textContent).toContain('zzqx'));
    const box = screen.getByTestId('memory-search');
    expect(fireEvent.keyDown(box, { key: 'Escape' })).toBe(false);
    expect(screen.getByTestId('memory-zone-corrections')).toBeInTheDocument();
    expect(fireEvent.keyDown(box, { key: 'Escape' })).toBe(true);
  });

  it('an archive that cannot be searched says so, never "nothing"', async () => {
    serve(get, data);
    serveInstead(get, /archive-search/, () => Promise.reject(new Error('down')));
    ({ done } = mount(<MemoryView title="Memory" />));
    await screen.findByTestId('memory-zone-rules');
    await type('zzqx');
    expect(await screen.findByTestId('memory-search-error')).toBeInTheDocument();
    expect(screen.getByTestId('memory-found-status').textContent).toBe('');
    done();
    // the backend answered, and says its search did not run
    data.archiveHits = { results: [], error: 'the archives could not be searched' } as never;
    open();
    await screen.findByTestId('memory-zone-rules');
    await type('zzqx');
    expect(await screen.findByTestId('memory-search-error')).toBeInTheDocument();
  });
});

describe('what was not read is not "nothing"', () => {
  it('while the entries are still read, or could not be, the search does not say it found none', async () => {
    let fail: () => void = () => {};
    serve(get, data);
    serveInstead(get, /source=memory$/, (u) => (u.includes('brain-graph') ? new Promise((_r, no) => { fail = () => no(new Error('x')); }) : Promise.resolve({ data: data.archivesMemory })));
    ({ done } = mount(<MemoryView title="Memory" />));
    await type('zzqx');
    await waitFor(() => expect(asked(get, 'archive-search')).toBe(2));
    await act(async () => { await Promise.resolve(); });
    expect(screen.getByTestId('memory-found-status').textContent).toBe('Searching…');
    await act(async () => { fail(); });
    expect(await screen.findByTestId('memory-error')).toBeInTheDocument();
    expect(screen.getByTestId('memory-found-status').textContent).toBe('');
  });

  it('how many were found is said to a screen reader', async () => {
    open();
    await screen.findByTestId('memory-zone-rules');
    await type('lost twice');
    await waitFor(() => expect(screen.getByTestId('memory-found-status').textContent).toBe('1 result for “lost twice”'));
  });

  it('archives that could not be read keep their line, say so there, and the other file’s are listed', async () => {
    serve(get, data);
    serveInstead(get, /archive-list\?source=memory/, () => Promise.reject(new Error('down')));
    ({ done } = mount(<MemoryView title="Memory" />));
    await waitFor(() => expect(asked(get, 'archive-list')).toBe(2));
    await waitFor(() => expect(said(screen.getByTestId('memory-quiet-archives'))).toBe('Archives'));
    click('memory-quiet-archives');
    expect(screen.getByTestId('memory-archive-EVOLUTION-archive-2026-11.md')).toBeInTheDocument();
    click('memory-archives-retry');
    await waitFor(() => expect(asked(get, 'archive-list?source=memory')).toBe(2));
  });
});

// what the question itself does has its tests in Knowledge.test
describe('this is not right', () => {
  const asking = async () => {
    open();
    await screen.findByTestId('memory-zone-rules');
    const [row, next] = rows('evolution');
    act(() => head(row).click());
    act(() => within(row).getByTestId('memory-not-right').click());
    return { row, next };
  };
  const yes = (row: HTMLElement) => act(async () => { within(row).getByTestId('withdraw-yes').click(); });

  it('withdraws with the person’s reason: gone at once, and the focus is on its neighbour', async () => {
    const { row, next } = await asking();
    expect(document.activeElement).toBe(within(row).getByTestId('withdraw-reason'));
    fireEvent.change(document.activeElement!, { target: { value: 'it was about another chart' } });
    await yes(row);
    expect(post).toHaveBeenCalledWith('/ingestion/redact', { anchor: '.context/EVOLUTION.md#Corrections Captured#cand:cand-c261.unit', reason: 'it was about another chart' });
    await waitFor(() => expect(screen.queryByText('Say where a number comes from')).toBeNull());
    expect(document.activeElement).toBe(head(next));
  });

  it('whoever went on meanwhile is left where they are, taken out or refused', async () => {
    for (const how of ['done', 'refused']) {
      let settle: () => void = () => {};
      post.mockImplementationOnce(() => new Promise((ok, no) => { settle = () => (how === 'done' ? ok({ data: { revision: 'r' } }) : no(new Error('boom'))); }));
      const { row } = await asking();
      await yes(row);
      act(() => screen.getByTestId('memory-search').focus());
      await act(async () => { settle(); });
      await waitFor(() => expect(how === 'done' ? row.isConnected : !within(row).queryByTestId('withdraw-error')).toBe(false));
      expect(document.activeElement).toBe(screen.getByTestId('memory-search'));
      if (how === 'done') done();
    }
  });

  it('a refusal that comes after the entry was closed is still said', async () => {
    const said = vi.fn();
    document.addEventListener('swarm:toast', said);
    let refuse: () => void = () => {};
    post.mockImplementationOnce(() => new Promise((_r, no) => { refuse = () => no(new Error('boom')); }));
    const { row } = await asking();
    await yes(row);
    act(() => head(row).click());
    await act(async () => { refuse(); });
    document.removeEventListener('swarm:toast', said);
    expect((said.mock.calls[0][0] as CustomEvent).detail.message).toContain('boom');
  });

  it('one that cannot be withdrawn is written into a chat, not sent', async () => {
    const toChat = vi.fn(() => true);
    serve(get, data);
    ({ done } = mount(<MemoryView title="Memory" />, toChat));
    const row = (await screen.findByText('Never deploy on a Friday.')).closest('.pl-entry') as HTMLElement;
    act(() => head(row).click());
    act(() => within(row).getByTestId('memory-not-right').click());
    expect(toChat.mock.calls).toEqual([[expect.stringMatching(/Never deploy on a Friday\..*STEERING\.md/s), false]]);
    expect(post).not.toHaveBeenCalled();
  });
});

describe('the files and their size', () => {
  const files = async () => { serve(get, data); ({ done } = mount(<ContextFilesView title="Context Files" />)); await screen.findByTestId('memory-files'); };

  it('the size against the budget, split by whose it is', async () => {
    await files();
    expect(screen.getByTestId('memory-load-size').textContent).toBe('71K');
    expect(screen.getByTestId('memory-load-budget').textContent).toBe('54% of the 133K budget');
    expect([...screen.getByTestId('memory-load-bar').querySelectorAll('i')].map((i) => i.dataset.part)).toEqual(['system', 'user', 'agent']);
    expect(screen.getByTestId('memory-load-legend').textContent).toBe('Built in 33.5KYours 14.2KSwarm learned 23.5K');
    expect(screen.queryByTestId('memory-over')).toBeNull();
  });

  it('every file by whose it is, largest first, with what it is and what changed', async () => {
    await files();
    expect(screen.getAllByTestId(/^memory-files-(agent|user|system)$/).map((g) => g.dataset.testid)).toEqual(['memory-files-agent', 'memory-files-user', 'memory-files-system']);
    expect(screen.getAllByTestId(/^memory-file-[A-Z]+\.md$/)).toHaveLength(PER_FILE.length);
    expect(within(screen.getByTestId('memory-files-user')).getAllByTestId(/^memory-file-[A-Z]/).map((r) => r.dataset.testid?.slice(12))).toEqual(['TOOLS.md', 'STEERING.md', 'USER.md', 'TIMELINE.md']);
    const mem = screen.getByTestId('memory-file-MEMORY.md');
    expect(mem.textContent).toContain('61 entries · principles, decisions, lessons');
    expect(within(mem).getByTestId('memory-file-tokens').textContent).toBe('15.3K');
    expect(within(mem).getByTestId('memory-file-delta').textContent).toBe('+0.3K');
    expect(within(mem).queryByTestId('memory-file-disk')).toBeNull();
    expect(within(screen.getByTestId('memory-file-TIMELINE.md')).getByTestId('memory-file-disk').textContent).toBe('file 71K');
    expect(screen.getByTestId('memory-file-SWARMAI.md').title).toContain('read-only');
    expect(screen.getByTestId('memory-files-total-agent').textContent).toBe('23.5K · 7 days ago 22.7K');
  });

  it('↑ ↓ go through the files in that order while they are listed', async () => {
    await files();
    click('memory-file-MEMORY.md');
    expect(beside()).toBe('.context/MEMORY.md');
    expect(screen.getByTestId('memory-file-MEMORY.md').getAttribute('aria-pressed')).toBe('true');
    fireEvent.keyDown(screen.getByTestId('memory-file-MEMORY.md'), { key: 'ArrowDown' });
    expect(beside()).toBe('.context/EVOLUTION.md');
    fireEvent.keyDown(screen.getByTestId('memory-file-EVOLUTION.md'), { key: 'ArrowUp' });
    expect(beside()).toBe('.context/MEMORY.md');
  });

  it.each([
    ['its real age, never "7 days"', { MEMORY: 3, EVOLUTION: 3 }, '+0.3K', '23.5K · 3 days ago 22.7K'],
    ['one day on record is no change', { MEMORY: 0, EVOLUTION: 0 }, null, '23.5K'],
    ['no age served: no claim', undefined, null, '23.5K'],
    ['two ages in a group: no total of the past', { MEMORY: 7, EVOLUTION: 2 }, '+0.3K', '23.5K'],
  ])('an earlier size is called by %s', async (_n, days, delta, total) => {
    const cdf = (data.lite.north_star as { measures: { cdf: Record<string, unknown> } }).measures.cdf;
    if (days) cdf.every_turn_days = days; else delete cdf.every_turn_days;
    await files();
    expect(within(screen.getByTestId('memory-file-MEMORY.md')).queryByTestId('memory-file-delta')?.textContent ?? null).toBe(delta);
    expect(screen.getByTestId('memory-files-total-agent').textContent).toBe(total);
  });

  it('entries said twice are named only when there are some; a file no one described has no role', async () => {
    data.lite.token_block!.per_file = [...PER_FILE.map((f) => (f.name === 'MEMORY.md' ? { ...f, health_counts: { entries: 61, duplicate: 2 } } : f)),
      { ...PER_FILE[0], name: 'EXTRA.md', owner: 'auto', priority: 11, tokens: 900 }];
    await files();
    expect(screen.getByTestId('memory-file-MEMORY.md').textContent).toContain('2 repeated');
    expect(screen.getByTestId('memory-file-EVOLUTION.md').textContent).not.toContain('repeated');
    expect(within(screen.getByTestId('memory-files-auto')).getAllByTestId(/^memory-file-[A-Z]/)).toHaveLength(1);
    expect(screen.getByTestId('memory-file-EXTRA.md').querySelector('.bv-role')).toBeNull();
  });

  it('over the budget is said above the entries, with the largest file one click away', async () => {
    Object.assign(data.lite.token_block!, { budget: 60000, over_budget: true });
    open();
    const line = await screen.findByTestId('memory-over');
    expect(line.textContent).toContain('11.2K tokens over its budget');
    expect(line.textContent).toContain('AGENT.md 15.5K, MEMORY.md 15.3K');
    click('memory-over-action');
    expect(beside()).toBe('.context/AGENT.md');
    click('memory-over-next');
    expect(beside()).toBe('.context/MEMORY.md');
  });

  it('it is said on the files\' own view too, and Memory leads there', async () => {
    Object.assign(data.lite.token_block!, { budget: 60000, over_budget: true });
    await files();
    expect(screen.getByTestId('memory-over')).toHaveTextContent('AGENT.md 15.5K');
    done!();
    open();
    await waitFor(() => expect(said(screen.getByTestId('memory-quiet-files'))).toBe('Context Files11'));
    expect(screen.getByTestId('memory-quiet-files')).not.toHaveAttribute('aria-expanded');
  });

  it('rules waiting for approval are not decided here: their list is not even asked for', async () => {
    await files();
    expect(asked(get, 'governance')).toBe(0);
    expect(asked(get, '/eval/context-health/lite')).toBe(1);
  });

  it('the archives, each with how much it holds, open beside the page', async () => {
    open();
    await waitFor(() => expect(said(screen.getByTestId('memory-quiet-archives'))).toBe('Archives3'));
    click('memory-quiet-archives');
    expect(screen.getByTestId('memory-archive-MEMORY-archive-2026-10.md').textContent).toContain('700 entries');
    click('memory-archive-MEMORY-archive-2026-10.md');
    expect(beside()).toBe('.context/MEMORY-archive-2026-10.md');
  });
});

describe('how a reply is put together', () => {
  const how = async () => { open(); await screen.findByTestId('memory-zone-rules'); click('memory-quiet-how'); };

  it('five layers in order, the files in the order they are put in, with the live numbers', async () => {
    await how();
    await waitFor(() => expect(screen.getByTestId('memory-how-loop').textContent).toContain('10 entries into 5 files'));
    expect(within(screen.getByTestId('memory-how-layers')).getAllByRole('listitem')).toHaveLength(5);
    expect(screen.getByTestId('memory-how-order').textContent).toBe('In order: SWARMAI → IDENTITY → SELF · SOUL → AGENT → USER → STEERING → TOOLS → MEMORY → EVOLUTION → TIMELINE');
    expect(screen.getByTestId('memory-layer-1').textContent).toContain('71K / 133K');
    expect(screen.getByTestId('memory-layer-1').textContent).toContain('TIMELINE only its summaries');
    expect(screen.getByTestId('memory-how-recalled').textContent).toBe('355 brought back this week');
    expect(screen.getByTestId('memory-how-loop').textContent).toContain('+1 this week');
  });

  it('without this week’s numbers it says what happens, with none', async () => {
    serve(get, data);
    serveInstead(get, /landed/, () => Promise.reject(new Error('x')));
    ({ done } = mount(<MemoryView title="Memory" />));
    await screen.findByTestId('memory-zone-rules');
    click('memory-quiet-how');
    await waitFor(() => expect(asked(get, 'landed')).toBe(1));
    expect(screen.getByTestId('memory-how-loop').textContent).not.toMatch(/\d/);
  });
});
