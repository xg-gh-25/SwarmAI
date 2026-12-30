/**
 * What Swarm knows, entry by entry, over the real services (./page):
 * - an entry opens in place: its whole text, where it is written, its document beside the page;
 * - "this is not right" takes it out after a confirmation, everywhere at once, and only then;
 * - the search asks once the person paused, keeps what it had, and names what was not read;
 * - everything a Brain learned: by time and kind, where it came from, what was taken out.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
vi.mock('../../../../services/api', async (orig) => {
  const { api } = await import('./backend');
  return { ...(await orig<object>()), default: api };
});
vi.mock('../../../file-viewer/FileViewer', () => ({ default: (p: { initialFile: { filePath: string } }) => <div data-testid="viewer">{p.initialFile.filePath}</div> }));
vi.mock('../../../swarm-out/live', async (orig) => ({ ...(await orig<object>()), useRuns: () => ({ data: { runs: [], asks: [] }, failed: false, reload: () => {} }) }));
vi.mock('../../../layout/LibraryTree', () => ({
  LibraryTree: (p: { rootPath: string; onFileOpen: (f: string) => void }) => <button data-testid="tree" onClick={() => p.onFileOpen(`${p.rootPath}/notes.md`)}>{p.rootPath}</button>,
}));

import { ApiError } from '../../../../services/api';
import type { BrainHit } from '../../../../services/ddd';
import { openOverlayAt, takeOverlayTarget } from '../../../../utils/overlayTarget';
import { pageFiles } from '../../pageFiles';
import { api, asked, backend, hit, item, resetBackend } from './backend';
import { show, view } from './page';

const entries = (within_ = document.body) => within(within_).queryAllByTestId('brain-entry');
const entry = async (title: string) => (await screen.findByText(title)).closest('.pl-entry') as HTMLElement;
const openEntry = async (title: string) => { const e = await entry(title); fireEvent.click(within(e).getAllByRole('button')[0]); return e; };
const searches = () => asked.filter((a) => a.includes('/ddd/brain/search'));
const refuse = (status: number, detail: string) => new ApiError({ code: 'X', message: 'failed', detail } as never, status);

beforeEach(() => {
  resetBackend();
  backend['/ddd/brain/recent'] = (p: { brain?: string }) => (p.brain ? { decisions: [hit('Boards read Matrix only'), hit('A second one')], week_by_doc: { 'TECH.md': 12 } }
    : { corrections: [], decisions: [hit('Boards read Matrix only', { text: 'One source.\n\n**Why:** two drift apart.' }), hit('A second one')] });
});
afterEach(() => { cleanup(); pageFiles.reset(); takeOverlayTarget('brain-hub'); vi.clearAllMocks(); vi.useRealTimers(); });

describe('an entry', () => {
  it('opens in place: the whole text as text, where it is written, its Brain', async () => {
    show();
    const e = await openEntry('Boards read Matrix only');
    expect(e).toHaveTextContent('One source.');
    expect(within(e).getByText('Why:').tagName).toBe('B');
    expect(e).not.toHaveTextContent('**');
    expect(e).toHaveTextContent('In PROJECT.md, under Recent Decisions');
    fireEvent.click(within(e).getByTestId('entry-brain'));
    expect(view()).toBe('SwarmAI');
  });

  it('its document opens beside the page, marked, and the page stays', async () => {
    const { close } = show();
    const e = await openEntry('Boards read Matrix only');
    fireEvent.click(within(e).getByTestId('entry-doc'));
    expect(await screen.findByTestId('viewer')).toHaveTextContent('Projects/SwarmAI/2-understanding/PROJECT.md');
    expect(within(e).getByTestId('entry-doc')).toHaveAttribute('aria-pressed', 'true');
    expect(close).not.toHaveBeenCalled();
  });

  it('one that has no file has no button for it, and one from a repository cannot be withdrawn', async () => {
    backend['/ddd/brain/recent'] = { corrections: [], decisions: [hit('no file', { path: null, store: 'library', brain: null }), hit('from code', { store: 'repository', anchor: null })] };
    show();
    expect(within(await openEntry('no file')).queryByTestId('entry-doc')).toBeNull();
    expect(within(await openEntry('from code')).queryByTestId('entry-wrong')).toBeNull();
  });
});

describe('this is not right', () => {
  const ask = async () => {
    const e = await openEntry('Boards read Matrix only');
    fireEvent.click(within(e).getByTestId('entry-wrong'));
    return e;
  };

  it('asks first; Withdraw sends the entry and the reason, it goes at once and the keyboard goes on', async () => {
    show();
    const e = await ask();
    expect(api.post).not.toHaveBeenCalled();
    fireEvent.change(within(e).getByTestId('withdraw-reason'), { target: { value: ' changed\nsince ' } });
    fireEvent.click(within(e).getByTestId('withdraw-yes'));
    await waitFor(() => expect(screen.queryByText('Boards read Matrix only')).toBeNull());
    expect(api.post).toHaveBeenCalledWith('/ingestion/redact', { anchor: hit('Boards read Matrix only').anchor, reason: 'changed since' });
    expect(document.activeElement!.tagName).toBe('BUTTON');
    expect(document.activeElement).toHaveTextContent('A second one');
    // the list is read again, and not from what the backend read before
    await waitFor(() => expect(asked).toContain('GET /ddd/brains?fresh=true'));
    // gone from the Brain's own list too, though the backend still sends it
    fireEvent.click(screen.getByTestId('cell-SwarmAI'));
    expect(await screen.findByText('A second one')).toBeInTheDocument();
    expect(screen.queryByText('Boards read Matrix only')).toBeNull();
  });

  it('with no reason typed one is still sent', async () => {
    show();
    fireEvent.click(within(await ask()).getByTestId('withdraw-yes'));
    await waitFor(() => expect(api.post).toHaveBeenCalled());
    expect((api.post.mock.calls[0][1] as { reason: string }).reason.length).toBeGreaterThan(0);
  });

  it('the last one of a list that has more: the keyboard goes to the one before', async () => {
    backend['/ddd/brain/recent'] = { corrections: [], decisions: Array.from({ length: 7 }, (_, i) => hit(`D${i}`)) };
    show();
    const e = await openEntry('D4');
    fireEvent.click(within(e).getByTestId('entry-wrong'));
    fireEvent.click(within(e).getByTestId('withdraw-yes'));
    await waitFor(() => expect(screen.queryByText('D4')).toBeNull());
    expect(document.activeElement!.closest('.pl-entry')).toHaveTextContent('D3');
  });

  it('while it is sent Escape does not hide what comes back', async () => {
    let refuseNow: (e: Error) => void = () => undefined;
    backend['POST /ingestion/redact'] = () => new Promise((_r, no) => { refuseNow = no; });
    show();
    const e = await ask();
    fireEvent.click(within(e).getByTestId('withdraw-yes'));
    // a disabled button keeps no focus in a browser: the key is pressed on the body
    act(() => (document.activeElement as HTMLElement | null)?.blur());
    expect(fireEvent.keyDown(document.body, { key: 'Escape' })).toBe(false);     // taken here: nothing under it closes
    refuseNow(refuse(400, 'locked'));
    expect(await within(e).findByTestId('withdraw-error')).toHaveTextContent('locked');
    expect(document.activeElement).toBe(within(e).getByTestId('withdraw-reason'));
  });

  it('Escape closes the question only, back on its button', async () => {
    const { close } = show();
    const e = await ask();
    fireEvent.keyDown(within(e).getByTestId('withdraw-reason'), { key: 'Escape' });
    expect(within(e).queryByTestId('withdraw-ask')).toBeNull();
    expect(document.activeElement).toBe(within(e).getByTestId('entry-wrong'));
    expect(close).not.toHaveBeenCalled();
  });

  it.each([[409, 'gone from the file', /changed/i], [400, 'this one is yours', /this one is yours/]])('a refusal (%i) says why and the entry stays', async (status, detail, says) => {
    backend['POST /ingestion/redact'] = refuse(status, detail);
    show();
    const e = await ask();
    fireEvent.click(within(e).getByTestId('withdraw-yes'));
    expect(await within(e).findByTestId('withdraw-error')).toHaveTextContent(says);
    expect(e).toBeInTheDocument();
    expect(within(e).getByTestId('withdraw-yes')).toBeEnabled();
  });

  it('one that cannot be named goes to a chat, waiting there; with no chat the person is told', async () => {
    backend['/ddd/brain/recent'] = { corrections: [], decisions: [hit('A note', { anchor: null, path: 'Knowledge/Library/a.md', line: 7 })] };
    const said: string[] = [];
    const listen = (e: Event) => said.push((e as CustomEvent).detail.message);
    document.addEventListener('swarm:toast', listen);
    const { onDispatch, close } = show();
    const e = await openEntry('A note');
    onDispatch.mockReturnValueOnce(false);
    fireEvent.click(within(e).getByTestId('entry-wrong'));
    expect(said).toHaveLength(1);
    expect(close).not.toHaveBeenCalled();
    fireEvent.click(within(e).getByTestId('entry-wrong'));
    expect(onDispatch.mock.lastCall![0]).toContain('Knowledge/Library/a.md:7');
    expect(onDispatch.mock.lastCall![1]).toEqual({ autoSend: false });
    expect(close).toHaveBeenCalledTimes(1);
    document.removeEventListener('swarm:toast', listen);
  });
});

describe('the search', () => {
  const type = (value: string, field = 'brain-search') => fireEvent.change(screen.getByTestId(field), { target: { value } });

  it('asks once the person paused, for everything, best first, with the words marked', async () => {
    backend['/ddd/brain/search'] = (p: { q: string }) => ({ query: p.q, items: [hit('The board reads Matrix'), hit('Fix the board first', { store: 'corrections', brain: null })], unread: [] });
    show();
    await screen.findByTestId('honeycomb');
    for (const w of ['bo', 'boa', 'board']) type(w);
    expect(screen.queryByTestId('honeycomb')).toBeNull();
    expect(await screen.findByText(/2 .*board/)).toBeInTheDocument();
    expect(searches()).toEqual(['GET /ddd/brain/search?q=board']);
    expect(entries().map((e) => e.querySelector('mark')?.textContent)).toEqual(['board', 'board']);
    expect(entries()[1]).toHaveTextContent('Your corrections');
  });

  it('one character asks nothing, two do, in Chinese too', async () => {
    backend['/ddd/brain/search'] = (p: { q: string }) => ({ query: p.q, items: [hit('看板只有一个来源')], unread: [] });
    show();
    await screen.findByTestId('honeycomb');
    for (const one of ['b', '板']) { type(one); expect(screen.getByTestId('honeycomb')).toBeInTheDocument(); }
    type('看板');
    await waitFor(() => expect(entries()[0]?.querySelector('mark')).toHaveTextContent('看板'));
    expect(searches()).toHaveLength(1);
  });

  it('nothing found is said only for what was read: a store that could not be is named', async () => {
    show();
    await screen.findByTestId('honeycomb');
    type('xyzzy');
    expect(await screen.findByTestId('brain-found')).toHaveTextContent('xyzzy');
    expect(screen.queryByTestId('brain-search-unread')).toBeNull();
    backend['/ddd/brain/search'] = (p: { q: string }) => ({ query: p.q, items: [], unread: ['library', 'memory'] });
    type('plugh');
    expect(await screen.findByTestId('brain-search-unread')).toHaveTextContent('Library, ');
  });

  it('a failed search says why and Retry asks again; Escape clears the field and the overview is back', async () => {
    backend['/ddd/brain/search'] = new Error('index is busy');
    show();
    await screen.findByTestId('honeycomb');
    type('board');
    const err = await screen.findByTestId('brain-search-error');
    expect(err).toHaveTextContent('index is busy');
    fireEvent.click(within(err).getByRole('button'));
    await waitFor(() => expect(searches()).toHaveLength(2));
    fireEvent.keyDown(screen.getByTestId('brain-search'), { key: 'Escape' });
    expect(await screen.findByTestId('honeycomb')).toBeInTheDocument();
  });

  it('in one Brain it asks for that one, and its name is not said on every line', async () => {
    backend['/ddd/brain/search'] = (p: { q: string }) => ({ query: p.q, items: [hit('The board')], unread: [] });
    openOverlayAt('brain-hub', 'SwarmAI');
    show();
    await screen.findByTestId('brain-decisions');
    type('board', 'brain-search-in');
    await waitFor(() => expect(searches()).toEqual(['GET /ddd/brain/search?q=board&brain=SwarmAI']));
    const e = await openEntry('The board').catch(() => entries()[0]);
    expect(e).not.toHaveTextContent('SwarmAI');
    expect(e).toHaveTextContent('Decision');
  });
});

describe('what fits best', () => {
  const field = () => screen.getByTestId('brain-search');
  const type = (value: string) => fireEvent.change(field(), { target: { value } });
  const further = () => asked.filter((a) => a.includes('/ddd/brain/search/further'));
  const titles = (testid: string) => entries(screen.getByTestId(testid)).map((e) => e.querySelector('.lk-say > span')?.textContent?.slice(0, 2));     // without the words under it
  const words = [hit('Wa'), hit('Wb'), hit('Wc')];
  /** The further look answers when the test says so. */
  let answer: (best: BrainHit[], rest?: BrainHit[]) => void = () => undefined;
  beforeEach(async () => {
    backend['/ddd/brain/search'] = (p: { q: string }) => ({ query: p.q, items: words, unread: [], further: true });
    backend['POST /ddd/brain/search/further'] = (p: { q: string }) => new Promise((done) => {
      answer = (best, rest = words) => done({ query: p.q, items: [...best, ...rest], unread: [], best: best.length, looked: true });
    });
    show();
    await screen.findByTestId('honeycomb');
  });

  it('comes into its own card; what was found by the words stays as it is, what is open stays open', async () => {
    type('看板');
    const second = await openEntry('Wb');
    const rows = entries(screen.getByTestId('brain-hits'));
    expect(screen.getByTestId('brain-fits')).toHaveTextContent(/what you mean/);
    await waitFor(() => expect(further()).toEqual(['POST /ddd/brain/search/further {"q":"看板"}']));
    act(() => answer([hit('Fa'), hit('Fb'), hit('Wc'), hit('Fd')]));
    await waitFor(() => expect(titles('brain-fits-hits')).toEqual(['Fa', 'Fb', 'Wc']));       // three in sight
    expect(screen.getByTestId('brain-fits-hits-more')).toHaveTextContent('1');
    expect(within(screen.getByTestId('brain-fits')).getByRole('status')).toHaveTextContent('4 entries fit best');
    expect(screen.getByText('3 entries with your words')).toBeInTheDocument();
    expect(entries(screen.getByTestId('brain-hits'))).toEqual(rows);                          // the same elements, in the same order
    expect(second).toHaveTextContent('Wb, in full.');
    expect(within(second).getAllByRole('button')[0]).toHaveAttribute('aria-expanded', 'true');
  });

  const none = (looked: boolean) => (p: { q: string }) => ({ query: p.q, items: words, unread: [], best: 0, looked });
  it.each([['fails', () => new Error('no answer'), /^Fits bestThe entries below, which have/], ['had no model', none(false), /^Fits bestThe entries below, which have/],
    ['finds none about it', none(true), /No entry seems to answer it/]])(
    'when the further look %s the entries of the words stay, and nothing says error', async (_how, says, card) => {
      backend['POST /ddd/brain/search/further'] = says;
      type('board');
      await waitFor(() => expect(screen.getByTestId('brain-fits')).toHaveTextContent(card));
      expect(titles('brain-hits')).toEqual(['Wa', 'Wb', 'Wc']);
      expect(screen.queryByRole('alert')).toBeNull();
      expect(further()).toHaveLength(1);
    });

  it('is asked for once per finished search, and one that was replaced never shows', async () => {
    type('boa');
    await waitFor(() => expect(searches()).toHaveLength(1));
    type('board');                       // went on before it was finished
    await waitFor(() => expect(further()).toHaveLength(1));
    expect(further()[0]).toContain('"board"');
    const late = answer;
    type('boards');
    await act(async () => { late([hit('Too late')]); await new Promise((r) => { setTimeout(r, 50); }); });
    expect(searches()).toHaveLength(3);          // the newer search is still to be asked for
    expect(screen.queryByText('Too late')).toBeNull();
    await waitFor(() => expect(further()).toHaveLength(2));
    expect(screen.queryByText('Too late')).toBeNull();
    act(() => answer([hit('In time')]));
    expect(await screen.findByText('In time')).toBeInTheDocument();
  });

  it('a letter typed and taken back waits again, and the search read again moves nothing', async () => {
    type('board');
    await waitFor(() => expect(further()).toHaveLength(1));
    type('boards');
    type('board');
    await act(() => new Promise((r) => { setTimeout(r, 200); }));
    expect(further()).toHaveLength(1);
    await waitFor(() => expect(further()).toHaveLength(2));
    act(() => answer([hit('Fa')]));
    await openEntry('Fa');
    // an entry is withdrawn: the search is read again, says it is settled now, and then fails
    for (const [first, says] of [['Wa', { query: 'board', items: words.slice(1), unread: [], further: false }], ['Wb', new Error('busy')]] as const) {
      backend['/ddd/brain/search'] = says;
      const before = searches().length;
      const e = await openEntry(first);
      fireEvent.click(within(e).getByTestId('entry-wrong'));
      fireEvent.click(within(e).getByTestId('withdraw-yes'));
      await waitFor(() => expect(searches().length).toBeGreaterThan(before));
      await act(() => new Promise((r) => { setTimeout(r, 50); }));
      expect(within(await entry('Fa')).getAllByRole('button')[0]).toHaveAttribute('aria-expanded', 'true');
      expect(screen.queryByTestId('brain-search-error')).toBeNull();
    }
    expect(titles('brain-hits')).toEqual(['Wc']);
    expect(further()).toHaveLength(2);
  });

  it('is not asked for while a word is being composed', async () => {
    fireEvent.compositionStart(field());
    type('kan ban');
    await waitFor(() => expect(searches()).toHaveLength(1));
    await act(() => new Promise((r) => { setTimeout(r, 900); }));
    expect(further()).toEqual([]);
    fireEvent.compositionEnd(field());
    await waitFor(() => expect(further()).toHaveLength(1));
  });

  it('has no card when the first entry carries exactly what was typed', async () => {
    backend['/ddd/brain/search'] = (p: { q: string }) => ({ query: p.q, items: words, unread: [], further: false });
    type('ship_ledger');
    await screen.findByText('Wa');
    await act(() => new Promise((r) => { setTimeout(r, 900); }));
    expect(screen.queryByTestId('brain-fits')).toBeNull();
    expect(further()).toEqual([]);
  });

  it('with no entry of the words, nothing is said to be known only when the further look is over', async () => {
    backend['/ddd/brain/search'] = (p: { q: string }) => ({ query: p.q, items: [], unread: [], further: true });
    type('看板');
    await waitFor(() => expect(further()).toHaveLength(1));
    expect(screen.queryByText(/Nothing about/)).toBeNull();
    act(() => answer([hit('Fa')], []));
    await waitFor(() => expect(titles('brain-fits-hits')).toEqual(['Fa']));
    expect(screen.queryByText(/Nothing about/)).toBeNull();
    type('xyzzy');
    await waitFor(() => expect(further()).toHaveLength(2));
    act(() => answer([], []));
    expect(await screen.findByText('Nothing about “xyzzy”')).toBeInTheDocument();
    expect(screen.queryByTestId('brain-fits')).toBeNull();
  });
});

describe('all it learned', () => {
  const learned = (items: ReturnType<typeof item>[], extra: object = {}) => ({ brain: 'SwarmAI', since: 'week', layers: [{ layer: 'cognitive', items }], counts: { week: items.length, all: 600 },
    withdrawn: { count: 0, items: [] }, ...extra });
  const openAll = async () => {
    openOverlayAt('brain-hub', 'SwarmAI');
    show();
    fireEvent.click(await screen.findByTestId('brain-more-knowledge'));
    await screen.findByTestId('brainhub-learned');
  };
  const list = () => screen.getByTestId('learned-entries');

  it('newest first, by kind, and the range asks for that range', async () => {
    backend['/ddd/brains/SwarmAI/knowledge'] = learned([item('older', { written_at: new Date(Date.now() - 9e7).toISOString() }), item('newer'), item('trap', { type: 'pitfall', written_at: new Date(Date.now() - 8e7).toISOString() })]);
    await openAll();
    await waitFor(() => expect(entries(list()).map((e) => e.querySelector('.lk-say > span')?.textContent)).toEqual(['newer', 'trap', 'older']));
    fireEvent.click(screen.getByTestId('learned-type-pitfall'));
    expect(entries(list())).toHaveLength(1);
    fireEvent.click(screen.getByTestId('learned-range-all'));
    await waitFor(() => expect(asked).toContain('GET /ddd/brains/SwarmAI/knowledge?since=all'));
  });

  it('an entry says its text without its title again, where it came from and what it adds to', async () => {
    backend['/ddd/brains/SwarmAI/knowledge'] = learned([item('Thin bundles', { adds_to: 'An older one', collected: true }), item('Lost source', { source: null as never })]);
    await openAll();
    const e = await openEntry('Thin bundles');
    expect(e.textContent!.match(/Thin bundles/g)).toHaveLength(1);
    expect(e).toHaveTextContent('Pack only what changed.');
    expect(e).toHaveTextContent('from a chat');
    expect(within(e).getByTestId('entry-adds')).toHaveTextContent('An older one');
  });

  it('hundreds are shown fifty at a time, the keyboard going on from the first new one', async () => {
    backend['/ddd/brains/SwarmAI/knowledge'] = learned(Array.from({ length: 130 }, (_, i) => item(`e${i}`, { written_at: new Date(Date.now() - i * 1000).toISOString() })));
    await openAll();
    await waitFor(() => expect(entries(list())).toHaveLength(50));
    fireEvent.click(screen.getByTestId('learned-entries-more'));
    expect(entries(list())).toHaveLength(100);
    await waitFor(() => expect(document.activeElement!.querySelector('.lk-say > span')?.textContent).toBe('e50'));
  });

  it('nothing in the range, those written by hand, and what was taken out with its reason', async () => {
    backend['/ddd/brains/SwarmAI/knowledge'] = learned([], { withdrawn: { count: 1, items: [{ path: 'x', doc: 'TECH.md', at: new Date().toISOString(), reason: 'Not true', title: 'A wrong one', type: 'model', written_at: null, source: 'S7', carried_by: 'agent', said: 'drop that' }] } });
    await openAll();
    expect(await screen.findByTestId('learned-empty')).toBeInTheDocument();
    expect(screen.getByTestId('learned-by-hand')).toHaveTextContent('100');   // 700 in its documents, 600 of them learned
    const out = screen.getByTestId('learned-withdrawn');
    expect(out).toHaveTextContent('1 entry was withdrawn, of 601 written');
    expect(out).not.toHaveTextContent('A wrong one');
    fireEvent.click(within(out).getByTestId('learned-withdrawn-toggle'));
    expect(out).toHaveTextContent('A wrong one');
    expect(out).toHaveTextContent('drop that');
  });

  it('a failed read says why and can be asked again', async () => {
    backend['/ddd/brains/SwarmAI/knowledge'] = refuse(500, 'the records are locked');
    await openAll();
    expect(await screen.findByTestId('learned-error')).toHaveTextContent('the records are locked');
  });
});
