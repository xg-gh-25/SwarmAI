/**
 * The Outputs page with the product list, the works, the chats and the file viewer mocked, in
 * the frame every page is in (PageCanvasFrame). Questions a person has of it:
 * - how much was made, and is one piece of work one card, under its day, newest first;
 * - do the kinds narrow it, does what is older wait behind one line that counts it;
 * - does a click show the file beside the page, with the outcome's other files, and does the
 *   page stay; what of a work with nothing to open yet;
 * - does the search reach every file; does the star light at once, go back when it could not
 *   be saved, and where is the focus after one left the starred list;
 * - which chat made it, asked for the large and the open one only, and what if none is known;
 * - are loading, failed and empty told apart.
 * Where the scroll and the focus are around an open file: keepPlace.test.tsx.
 * What makes an outcome, and what a search finds: model.test.ts.
 */
import { useState } from 'react';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const svc = vi.hoisted(() => ({ fetchProducts: vi.fn(), setStarred: vi.fn(), fetchOutputSession: vi.fn(), fetchWorks: vi.fn(), fetchWorkView: vi.fn(), getSession: vi.fn() }));
vi.mock('../../../../services/radar', () => ({ radarService: svc }));
vi.mock('../../../../services/chat', () => ({ chatService: { getSession: svc.getSession, shortTitles: async () => ({}) } }));
vi.mock('../../../../services/pollinate', async (importOriginal) => ({ ...await importOriginal<object>(), pollinateService: { fetchWorks: svc.fetchWorks, fetchWorkView: svc.fetchWorkView } }));
vi.mock('../../../swarm-out/live', () => ({ useRuns: () => ({ data: { runs: [{ dispatch_id: 'so_0123456789ab', title: 'Scan the market' }] }, failed: false, reload: () => {} }) }));
vi.mock('../../../workspace-explorer/WorkspaceOverlay', () => ({ default: ({ addSlot }: { addSlot?: HTMLElement | null }) => <div data-testid="tree" data-slot={addSlot?.closest('header') ? 'title' : ''} /> }));
vi.mock('../../../file-viewer/FileViewer', () => ({ default: (p: { initialFile: { filePath: string } }) => <div data-testid="viewer">{p.initialFile.filePath}</div> }));

import { PAGE_HOME_EVENT } from '../../../layout/pageBar';
import { PageCanvasFrame, PageFileViewers } from '../../PageCanvas';
import { pageFiles } from '../../pageFiles';
import { OutputsPage, type OutputsView } from '../OutputsPage';
import { DECK, DECK_DIR, DECK_VIEW, FILM, NOW, POSTER, ROWS, prod } from './fixtures';

const NAV = 'Projects/AIDLC/deliverables/2026-12-26-nav';
const CHAT = { id: 's1', title: 'Redesign the nav' };
const close = vi.fn(), onDispatch = vi.fn(), resumeSession = vi.fn();

function App({ start }: { start: OutputsView }) {
  const [view, setView] = useState(start);
  return <><PageFileViewers shown="outputs" /><PageCanvasFrame place="outputs">
    <OutputsPage view={view} onView={setView} close={close} onDispatch={onDispatch} resumeSession={resumeSession} now={NOW} /></PageCanvasFrame></>;
}
function show(start: OutputsView = 'artifacts') {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><App start={start} /></QueryClientProvider>);
}
const cards = () => screen.queryAllByTestId('outputs-card');
const titles = () => cards().map((c) => c.querySelector('.ou-title')?.textContent);
const card = (title: string) => cards().find((c) => c.querySelector('.ou-title')?.textContent === title) as HTMLElement;
const openOf = (title: string) => within(card(title)).getByTestId('outputs-open');
const headline = () => screen.getByTestId('place-title').textContent;
const viewer = () => screen.queryByTestId('viewer')?.textContent ?? null;
const ready = () => screen.findAllByTestId('outputs-card');
const click = (id: string) => fireEvent.click(screen.getByTestId(id));
const type = (value: string) => fireEvent.change(screen.getByTestId('outputs-search'), { target: { value } });

beforeEach(() => {
  svc.fetchProducts.mockReset().mockResolvedValue(ROWS);
  svc.fetchWorks.mockReset().mockResolvedValue({ works: [], skipped: 0 });
  svc.fetchWorkView.mockReset().mockResolvedValue(DECK_VIEW);
  svc.setStarred.mockReset().mockResolvedValue(undefined);
  svc.fetchOutputSession.mockReset().mockResolvedValue(null);
  svc.getSession.mockReset().mockResolvedValue(CHAT);
  close.mockReset(); onDispatch.mockReset().mockReturnValue(true); resumeSession.mockReset().mockReturnValue(true);
});
afterEach(() => { cleanup(); act(() => pageFiles.reset()); });

describe('what was made', () => {
  it('says how many today, the same as are listed under today; one card per piece of work, newest first', async () => {
    show();
    await ready();
    expect(headline()).toBe('2 made today');
    expect(titles()).toEqual(['The weekly report', 'Scan the market', 'Nav']);
    const days = screen.getAllByTestId('outputs-day');
    expect(days.map((d) => within(d).getByRole('heading').textContent)).toEqual(['Today', 'Yesterday']);
    expect(within(days[0]).getAllByTestId('outputs-card')).toHaveLength(2);
    expect(card('Nav')).toHaveTextContent('3 files');
    expect(card('Nav')).toHaveTextContent('AIDLC');
    expect(card('Scan the market')).toHaveTextContent('from a Hive');
    expect(card('The weekly report')).toHaveTextContent('General');
  });

  it('the newest is large, on All only; it is a card too, for the list', async () => {
    show();
    await ready();
    expect(screen.getByTestId('outputs-large')).toHaveAccessibleName('The weekly report');
    expect(card('The weekly report').dataset.alsoLarge).toBe('');
    click('outputs-kind-mockup');
    expect(screen.queryByTestId('outputs-large')).toBeNull();
    expect(titles()).toEqual(['Nav']);
    expect(headline()).toBe('1 made in the last 7 days');
  });

  it('a card without a picture still shows its title and type', async () => {
    show();
    await ready();
    const pic = within(card('The weekly report')).getByTestId('outputs-picture');
    expect(pic.dataset.has).toBeUndefined();
    expect(pic).toHaveTextContent('The weekly report');
    expect(pic).toHaveTextContent('MD');
  });

  it('one with nothing says so; what is older waits behind one line that counts it, and takes the focus on', async () => {
    show();
    await ready();
    click('outputs-kind-screenshot');
    expect(headline()).toBe('Nothing of this kind yet');
    expect(screen.getByTestId('outputs-empty')).toHaveTextContent('What Swarm makes of this kind shows up here');
    click('outputs-kind-all');
    expect(screen.queryByText('Old flagship')).toBeNull();
    expect(screen.getByTestId('outputs-older')).toHaveTextContent('1 earlier');
    click('outputs-older');
    expect(titles()).toEqual(['The weekly report', 'Scan the market', 'Nav', 'Old flagship']);
    expect(document.activeElement).toBe(openOf('Old flagship'));
    expect(screen.queryByTestId('outputs-older')).toBeNull();
  });

  it('older ones come a hundred at a time; with nothing recent they are listed at once, the undated too', async () => {
    svc.fetchProducts.mockResolvedValue([...Array.from({ length: 249 }, (_, i) => prod(`Knowledge/Reports/spring-${i}.md`, 90)), prod('Knowledge/Reports/undated.md', 0, { lastTouched: 'bogus' })]);
    show();
    await ready();
    expect(headline()).toBe('250 made in all');
    expect(cards()).toHaveLength(100);
    click('outputs-older');
    expect(cards()).toHaveLength(200);
    click('outputs-older');
    expect(cards()).toHaveLength(250);
    expect(screen.getByText('No date')).toBeInTheDocument();
  });
});

describe('decks and videos', () => {
  beforeEach(() => { svc.fetchWorks.mockResolvedValue({ works: [DECK, FILM, POSTER], skipped: 0 }); });

  it('are a view of the page, by its chip and by its id; a work says its stage, its pages and its version', async () => {
    svc.fetchProducts.mockResolvedValue([ROWS[5]]);
    show('pollinate');
    await ready();
    expect(screen.getByTestId('outputs-kind-deck').getAttribute('aria-pressed')).toBe('true');
    expect(titles()).toEqual(['AIDLC roadmap', 'Beyond AI', 'Day 30']);
    expect(card('AIDLC roadmap')).toHaveTextContent('Revising 2 pages');
    expect(card('AIDLC roadmap')).toHaveTextContent('31 pages');
    expect(card('Beyond AI')).toHaveTextContent('Being made, at the scenes: 14 of 22');
    expect(headline()).toBe('1 made in the last 7 days');
    expect(screen.getByText('2 being made · 1 in the last two weeks, 1 in all')).toBeInTheDocument();
    click('outputs-kind-all');
    expect(screen.getByTestId('outputs-view').dataset.view).toBe('artifacts');
    expect(screen.getByTestId('outputs-large')).toHaveTextContent('Deck · 31 pages · Version 4 · AIDLC');
  });

  it('opens its main output, with what else it holds in a line that unfolds; a page of it opens in the same place', async () => {
    show('pollinate');
    await ready();
    fireEvent.click(openOf('AIDLC roadmap'));
    await waitFor(() => expect(viewer()).toBe(`${DECK_DIR}/out/deck.html`));
    expect(svc.fetchWorkView).not.toHaveBeenCalled();
    click('outputs-about-more');
    const frames = await screen.findAllByTestId('work-frame');
    fireEvent.click(frames[1]);
    await waitFor(() => expect(viewer()).toBe(`${DECK_DIR}/out/slides/02-s-7f3a.png`));
    expect(openOf('AIDLC roadmap').getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByTestId('work-panel')).toBeInTheDocument();             // it stays unfolded
    expect((screen.getByTestId('page-file-parts') as HTMLSelectElement).value).toBe(`${DECK_DIR}/out/slides/02-s-7f3a.png`);
    // the work names its chat: nothing is guessed
    expect(await screen.findByTestId('page-file-chat')).toHaveTextContent('Redesign the nav');
    expect(svc.getSession).toHaveBeenCalledWith('chat-deck');
    expect(svc.fetchOutputSession).not.toHaveBeenCalled();
  });

  it('with nothing to open yet, unfolds under its card, and folds again', async () => {
    show('pollinate');
    await ready();
    fireEvent.click(openOf('Beyond AI'));
    expect(await screen.findByTestId('work-panel')).toBeInTheDocument();
    expect(openOf('Beyond AI').getAttribute('aria-expanded')).toBe('true');
    expect(viewer()).toBeNull();
    fireEvent.click(openOf('Beyond AI'));
    expect(screen.queryByTestId('work-panel')).toBeNull();
  });

  it('with nothing to open, leads to its chat, looked for once it is unfolded', async () => {
    show('pollinate');
    await ready();
    expect(svc.getSession).not.toHaveBeenCalled();
    fireEvent.click(openOf('Beyond AI'));
    await waitFor(() => expect(screen.getByTestId('outputs-unfolded')).toHaveTextContent('From the chat “Redesign the nav”'));
    expect(svc.getSession.mock.calls).toEqual([['chat-film']]);
    await act(async () => { click('outputs-unfolded-chat'); });
    await waitFor(() => expect(resumeSession).toHaveBeenCalledWith(CHAT));
    expect(close).toHaveBeenCalled();
  });

  it('one kept outside the workspace says so, and can still be changed in a chat', async () => {
    svc.fetchWorks.mockResolvedValue({ works: [{ ...POSTER, path: '/elsewhere/day30', inWorkspace: false }], skipped: 0 });
    show('pollinate');
    await ready();
    fireEvent.click(openOf('Day 30'));
    expect(screen.getByTestId('outputs-outside')).toHaveTextContent('/elsewhere/day30');
    await waitFor(() => expect(screen.getByTestId('outputs-unfolded-chat')).toHaveTextContent('Ask for a change'));
    await act(async () => { click('outputs-unfolded-chat'); });
    await waitFor(() => expect(onDispatch.mock.calls).toEqual([['Revise this Poster: /elsewhere/day30 (Day 30)']]));
  });

  it('could not be read: said, with a way to try again; the rest is listed', async () => {
    svc.fetchWorks.mockReset().mockRejectedValueOnce(new Error('down')).mockResolvedValue({ works: [DECK], skipped: 0 });
    show();
    await ready();
    expect(screen.getByTestId('outputs-works-failed')).toHaveTextContent('Decks and videos could not be read');
    expect(titles()).toContain('Nav');
    screen.getByTestId('outputs-works-failed-action').focus();
    click('outputs-works-failed-action');
    await waitFor(() => expect(titles()).toContain('AIDLC roadmap'));
    expect(screen.queryByTestId('outputs-works-failed')).toBeNull();
    expect(document.activeElement).toBe(screen.getByTestId('place-title'));
  });
});

describe('a file beside the page', () => {
  it('opens by its card, which is a switch; the header lists the outcome\'s files; the page stays', async () => {
    show();
    await ready();
    fireEvent.click(openOf('Nav'));
    await waitFor(() => expect(viewer()).toBe(`${NAV}/index.html`));
    expect(screen.getByTestId('page-file-head')).toHaveTextContent('Nav');
    fireEvent.change(screen.getByTestId('page-file-parts'), { target: { value: `${NAV}/page-2.png` } });
    await waitFor(() => expect(viewer()).toBe(`${NAV}/page-2.png`));
    expect(openOf('Nav').getAttribute('aria-pressed')).toBe('true');
    expect(openOf('Scan the market').getAttribute('aria-pressed')).toBe('false');
    fireEvent.click(openOf('Nav'));
    expect(viewer()).toBeNull();
    expect(close).not.toHaveBeenCalled();
  });

  it('↑ and ↓ walk the cards as they are listed', async () => {
    show();
    await ready();
    fireEvent.click(openOf('Scan the market'));
    await waitFor(() => expect(viewer()).toMatch(/scan\.md$/));
    fireEvent.keyDown(openOf('Scan the market'), { key: 'ArrowDown' });
    await waitFor(() => expect(viewer()).toBe(`${NAV}/index.html`));
    expect(screen.getByTestId('page-file-head')).toHaveTextContent('Nav');
    fireEvent.keyDown(openOf('Nav'), { key: 'ArrowUp' });
    fireEvent.keyDown(openOf('Nav'), { key: 'ArrowUp' });
    await waitFor(() => expect(viewer()).toBe('Knowledge/Reports/weekly.md'));
  });

  it('with unsaved edits, the file that waits for them still waits when more is known about this one', async () => {
    let answer = (_: string | null) => {};
    svc.fetchOutputSession.mockReturnValue(new Promise((r) => { answer = r; }));
    show();
    await ready();
    fireEvent.click(openOf('Nav'));
    await waitFor(() => expect(viewer()).toBe(`${NAV}/index.html`));
    act(() => pageFiles.setDirty('outputs', true));
    fireEvent.click(openOf('Scan the market'));
    await act(async () => { answer('s1'); });
    expect(await screen.findByTestId('page-file-chat')).toBeInTheDocument();
    expect(viewer()).toBe(`${NAV}/index.html`);
    act(() => pageFiles.settle('outputs', true));
    expect(viewer()).toMatch(/scan\.md$/);
  });

  it('by folder it has its own name; back at the outcomes it is that outcome again', async () => {
    show();
    await ready();
    fireEvent.click(openOf('Nav'));
    await waitFor(() => expect(viewer()).toBe(`${NAV}/index.html`));
    click('outputs-kind-folders');
    await waitFor(() => expect(within(screen.getByTestId('page-file-head')).getByRole('heading')).toHaveTextContent('index.html'));
    expect(screen.queryByTestId('page-file-parts')).toBeNull();
    click('outputs-kind-all');
    await waitFor(() => expect(within(screen.getByTestId('page-file-head')).getByRole('heading')).toHaveTextContent('Nav'));
    expect(screen.getByTestId('page-file-parts')).toBeInTheDocument();
  });

  it('↑ and ↓ walk the single files a search found, also when they are of one outcome', async () => {
    show();
    await ready();
    type('page');
    const lines = await screen.findAllByTestId('outputs-file-open');
    expect(lines.map((b) => b.title)).toEqual([`${NAV}/page-1.png`, `${NAV}/page-2.png`]);
    fireEvent.click(lines[0]);
    await waitFor(() => expect(viewer()).toBe(`${NAV}/page-1.png`));
    fireEvent.keyDown(lines[0], { key: 'ArrowDown' });
    await waitFor(() => expect(viewer()).toBe(`${NAV}/page-2.png`));
    fireEvent.keyDown(lines[1], { key: 'ArrowUp' });
    await waitFor(() => expect(viewer()).toBe(`${NAV}/page-1.png`));
  });

  it('a line goes to its own file when another of the same outcome is open, also a folded one', async () => {
    show();
    await ready();
    type('page');
    const lines = await screen.findAllByTestId('outputs-file-open');
    fireEvent.click(lines[0]);
    await waitFor(() => expect(viewer()).toBe(`${NAV}/page-1.png`));
    fireEvent.click(lines[1]);
    await waitFor(() => expect(viewer()).toBe(`${NAV}/page-2.png`));
    act(() => pageFiles.setSide('outputs', 'folded'));
    fireEvent.click(lines[0]);
    await waitFor(() => expect(viewer()).toBe(`${NAV}/page-1.png`));
    expect(pageFiles.of('outputs').side).toBe('split');
    fireEvent.click(lines[0]);
    expect(pageFiles.of('outputs').file).toBeNull();
  });

  it('↓ goes on from a page of a deck to the next card', async () => {
    svc.fetchWorks.mockResolvedValue({ works: [DECK], skipped: 0 });
    show();
    await ready();
    fireEvent.click(openOf('AIDLC roadmap'));
    click('outputs-about-more');
    fireEvent.click((await screen.findAllByTestId('work-frame'))[1]);
    await waitFor(() => expect(viewer()).toMatch(/02-s-7f3a\.png$/));
    const next = titles()[titles().indexOf('AIDLC roadmap') + 1]!;
    fireEvent.keyDown(openOf('AIDLC roadmap'), { key: 'ArrowDown' });
    await waitFor(() => expect(openOf(next).getAttribute('aria-pressed')).toBe('true'));
  });

  it('opened once more by its path alone, it keeps what is said about it', async () => {
    svc.fetchOutputSession.mockResolvedValue('s1');
    show();
    await ready();
    fireEvent.click(openOf('Nav'));
    await screen.findByTestId('page-file-chat');
    act(() => pageFiles.open('outputs', { path: `${NAV}/index.html` }));
    expect(screen.getByTestId('page-file-chat')).toHaveTextContent('Redesign the nav');
    expect(within(screen.getByTestId('page-file-head')).getByRole('heading')).toHaveTextContent('Nav');
    // its chat cannot be opened any more: the request names the file on screen
    fireEvent.change(screen.getByTestId('page-file-parts'), { target: { value: `${NAV}/page-2.png` } });
    await waitFor(() => expect(viewer()).toBe(`${NAV}/page-2.png`));
    resumeSession.mockReturnValue(false);
    await act(async () => { fireEvent.click(await screen.findByTestId('page-file-chat')); });
    await waitFor(() => expect(onDispatch.mock.calls).toEqual([[`Change ${NAV}/page-2.png: `]]));
  });

  it('opened from elsewhere, it says the same about it', async () => {
    svc.fetchWorks.mockResolvedValue({ works: [DECK], skipped: 0 });
    act(() => pageFiles.open('outputs', { path: `${DECK_DIR}/out/deck.html`, title: 'AIDLC roadmap' }));
    show('pollinate');
    await ready();
    expect(await screen.findByTestId('outputs-about-more')).toHaveTextContent('Deck · 31 pages · Version 4 · Revising 2 pages');
    expect(await screen.findByTestId('page-file-chat')).toBeInTheDocument();
  });

  it('folded away it stays folded when its chat becomes known', async () => {
    let answer = (_: string | null) => {};
    svc.fetchOutputSession.mockReturnValue(new Promise((r) => { answer = r; }));
    show();
    await ready();
    fireEvent.click(openOf('Nav'));
    await screen.findByTestId('viewer');
    click('page-file-fold');
    await act(async () => { answer('s1'); });
    expect(screen.getByTestId('page-file-rail')).toBeInTheDocument();
    click('page-file-rail');
    expect(await screen.findByTestId('page-file-chat')).toHaveTextContent('Redesign the nav');
  });

  it('Escape empties the search, then closes the file; the page\'s name goes to the first view with no file', async () => {
    show('pollinate');
    await waitFor(() => expect(headline()).toBe('Nothing of this kind yet'));
    click('outputs-kind-all');
    fireEvent.click(openOf('Nav'));
    await screen.findByTestId('viewer');
    const box = screen.getByTestId('outputs-search') as HTMLInputElement;
    type('nav');
    fireEvent.keyDown(box, { key: 'Escape' });
    expect([box.value, viewer()]).toEqual(['', `${NAV}/index.html`]);
    // the next one is the page's: the file goes first (OverlayHost, pageInHost.test)
    act(() => { pageFiles.escape('outputs'); });
    expect(viewer()).toBeNull();
    fireEvent.click(openOf('Nav'));
    click('outputs-kind-deck');
    act(() => { window.dispatchEvent(new CustomEvent(PAGE_HOME_EVENT)); });
    expect(viewer()).toBeNull();
    expect(screen.getByTestId('outputs-view').dataset.view).toBe('artifacts');
    expect(screen.getByTestId('outputs-kind-all').getAttribute('aria-pressed')).toBe('true');
    expect(close).not.toHaveBeenCalled();
  });
});

describe('the chat it came from', () => {
  it('is asked for the large and the open outcome, never for the other cards', async () => {
    show();
    await ready();
    await waitFor(() => expect(svc.fetchOutputSession.mock.calls.flat()).toEqual(['Knowledge/Reports/weekly.md']));
    fireEvent.click(openOf('Nav'));
    // its path first, then its name, which is dated
    await waitFor(() => expect(svc.fetchOutputSession.mock.calls.flat()).toEqual(['Knowledge/Reports/weekly.md', NAV, '2026-12-26-nav']));
  });

  it('known: named, and one click goes there; nothing is written in a second chat', async () => {
    svc.fetchOutputSession.mockResolvedValue('s1');
    show();
    expect(await screen.findByTestId('outputs-large-chat')).toHaveTextContent('Redesign the nav');
    expect(screen.getByTestId('outputs-large-chat-go')).toHaveTextContent('Go to the chat');
    await act(async () => { click('outputs-large-chat-go'); });
    await waitFor(() => expect(close).toHaveBeenCalled());
    expect(resumeSession).toHaveBeenCalledWith(CHAT);
    expect(onDispatch).not.toHaveBeenCalled();
  });

  it.each([
    ['no chat is known', () => {}],
    ['the lookup fails', () => { svc.fetchOutputSession.mockRejectedValue(new Error('down')); }],
    ['the chat was deleted', () => { svc.fetchOutputSession.mockResolvedValue('s1'); svc.getSession.mockRejectedValue(new Error('404')); }],
  ])('when %s nothing is shown, and the request is written in a chat', async (_why, arrange) => {
    arrange();
    show();
    await waitFor(() => expect(screen.getByTestId('outputs-large-chat-go')).toHaveTextContent('Ask for a change'));
    expect(screen.queryByTestId('outputs-large-chat')).toBeNull();
    await act(async () => { click('outputs-large-chat-go'); });
    await waitFor(() => expect(onDispatch.mock.calls).toEqual([['Change Knowledge/Reports/weekly.md: ']]));
    expect(close).toHaveBeenCalledTimes(1);
  });

  it('of an open file with none known: the line under its name asks for the change; a work names itself', async () => {
    svc.fetchWorks.mockResolvedValue({ works: [POSTER], skipped: 0 });
    show('pollinate');
    await ready();
    fireEvent.click(openOf('Day 30'));
    fireEvent.click(await screen.findByTestId('outputs-about-chat'));
    await waitFor(() => expect(onDispatch.mock.calls).toEqual([['Revise this Poster: Knowledge/Pollinate/day30 (Day 30)']]));
  });

  it('the request names the file on screen, not the one the outcome opens by itself', async () => {
    svc.fetchWorks.mockResolvedValue({ works: [{ ...DECK, open: null, versions: [] }], skipped: 0 });
    show();
    await ready();
    fireEvent.click(openOf('Nav'));
    await waitFor(() => expect(viewer()).toBe(`${NAV}/index.html`));
    fireEvent.change(screen.getByTestId('page-file-parts'), { target: { value: `${NAV}/page-2.png` } });
    await waitFor(() => expect(viewer()).toBe(`${NAV}/page-2.png`));
    await act(async () => { fireEvent.click(await screen.findByTestId('outputs-about-chat')); });
    fireEvent.click(openOf('AIDLC roadmap'));
    click('outputs-about-more');
    fireEvent.click((await screen.findAllByTestId('work-frame'))[1]);
    await waitFor(() => expect(viewer()).toMatch(/02-s-7f3a\.png$/));
    await act(async () => { fireEvent.click(await screen.findByTestId('outputs-about-chat')); });
    await waitFor(() => expect(onDispatch.mock.calls.flat()).toEqual([`Change ${NAV}/page-2.png: `, `Revise this Deck: ${DECK_DIR} (AIDLC roadmap), out/slides/02-s-7f3a.png`]));
  });

  it('when no tab can take it the page stays and says so; one click is one request', async () => {
    onDispatch.mockReturnValue(false);
    const said: string[] = [];
    const hear = (e: Event) => said.push((e as CustomEvent).detail.message);
    document.addEventListener('swarm:toast', hear);
    show();
    await waitFor(() => expect(screen.getByTestId('outputs-large-chat-go')).toHaveTextContent('Ask for a change'));
    await act(async () => { click('outputs-large-chat-go'); click('outputs-large-chat-go'); });
    await waitFor(() => expect(said).toHaveLength(1));
    expect(onDispatch).toHaveBeenCalledTimes(1);
    expect(close).not.toHaveBeenCalled();
    expect(screen.getByTestId('outputs-large-chat-go')).not.toBeDisabled();
    document.removeEventListener('swarm:toast', hear);
  });
});

describe('search and stars', () => {
  const lines = () => screen.queryAllByTestId('outputs-file-open').map((b) => b.title);

  it('reads every file: older ones as cards, notes and reports as single files; says how many', async () => {
    show();
    await ready();
    type('flagship');
    await waitFor(() => expect(titles()).toEqual(['Old flagship']));
    expect(headline()).toBe('1 found');
    type('data root');
    await waitFor(() => expect(lines()).toEqual(['Projects/SwarmAI/.artifacts/runs/run_1/REPORT.md']));
    expect(screen.getByTestId('outputs-file')).toHaveTextContent('Fix the data root');
    click('outputs-file-open');
    await waitFor(() => expect(viewer()).toMatch(/REPORT\.md$/));
    type('zzz');
    await waitFor(() => expect(screen.getByTestId('outputs-empty')).toHaveTextContent('Nothing is called “zzz”'));
  });

  it('covers every kind: the chips say so, choosing a kind ends it, and clearing it is back at the kind', async () => {
    svc.fetchWorks.mockResolvedValue({ works: [DECK], skipped: 0 });
    show('pollinate');
    await ready();
    const pressed = () => ['all', 'deck', 'mockup', 'starred'].filter((k) => screen.getByTestId(`outputs-kind-${k}`).getAttribute('aria-pressed') === 'true');
    expect([pressed(), screen.getByTestId('outputs-said').textContent]).toEqual([['deck'], '']);
    type('nav');
    await waitFor(() => expect(titles()).toEqual(['Nav']));
    expect([pressed(), screen.getByTestId('outputs-said').textContent]).toEqual([['all'], '1 found']);
    type('');
    await waitFor(() => expect(titles()).toEqual(['AIDLC roadmap']));
    expect(pressed()).toEqual(['deck']);
    type('scan');
    await waitFor(() => expect(titles()).toEqual(['Scan the market']));
    click('outputs-kind-mockup');
    expect([pressed(), titles(), (screen.getByTestId('outputs-search') as HTMLInputElement).value]).toEqual([['mockup'], ['Nav'], '']);
    type('flagship');
    await waitFor(() => expect(titles()).toEqual(['Old flagship']));
    click('outputs-kind-starred');
    expect([pressed(), titles(), (screen.getByTestId('outputs-search') as HTMLInputElement).value]).toEqual([['starred'], ['Old flagship'], 'flagship']);
  });

  it('a card found by its folder shows the folder', async () => {
    show();
    await ready();
    type('jobres');
    await waitFor(() => expect(titles()).toEqual(['Scan the market']));
    expect(card('Scan the market').querySelector('mark')).toHaveTextContent('JobRes');
    expect(card('Scan the market')).toHaveTextContent('JobResults');
  });

  it('a long result says how many of how many', async () => {
    svc.fetchProducts.mockResolvedValue(Array.from({ length: 120 }, (_, i) => prod(`Knowledge/Reports/note-${i}.md`, 1)));
    show();
    await ready();
    type('note');
    await waitFor(() => expect(screen.getByTestId('outputs-capped')).toHaveTextContent('100 of 120'));
    expect(cards()).toHaveLength(100);
  });

  it('starred lists every role and age; the focus goes on when one leaves the list', async () => {
    show();
    await ready();
    click('outputs-kind-starred');
    expect(headline()).toBe('2 starred');
    expect([titles(), lines()]).toEqual([['Old flagship'], ['Projects/SwarmAI/2-understanding/TECH.md']]);
    const [first] = screen.getAllByTestId('outputs-star');
    first.focus();
    svc.fetchProducts.mockResolvedValue(ROWS.map((r) => ({ ...r, starred: r.path.endsWith('TECH.md') })));
    await act(async () => { fireEvent.click(first); });
    await waitFor(() => expect(titles()).toEqual([]));
    expect(document.activeElement).toBe(screen.getByTestId('outputs-star'));
    svc.fetchProducts.mockResolvedValue(ROWS.map((r) => ({ ...r, starred: false })));
    await act(async () => { fireEvent.click(screen.getByTestId('outputs-star')); });
    await waitFor(() => expect(screen.getByTestId('outputs-empty')).toHaveTextContent('Nothing starred yet'));
    expect(document.activeElement).toBe(screen.getByTestId('place-title'));
  });

  it('a star is lit at once, does not open the card, and goes back when it could not be saved', async () => {
    let fail = () => {};
    svc.setStarred.mockReturnValue(new Promise((_, reject) => { fail = () => reject(new Error('down')); }));
    show();
    await ready();
    const star = () => within(card('Nav')).getByTestId('outputs-star');
    fireEvent.click(star());
    expect(svc.setStarred).toHaveBeenCalledWith('default', `${NAV}/index.html`, true);
    await waitFor(() => expect(star().getAttribute('aria-pressed')).toBe('true'));
    expect(viewer()).toBeNull();
    fail();
    await waitFor(() => expect(star().getAttribute('aria-pressed')).toBe('false'));
  });
});

describe('by folder, and before there is a list', () => {
  it('by folder is a view of the page, and does not wait for the list of outcomes', async () => {
    svc.fetchProducts.mockReturnValue(new Promise(() => {}));
    show('swarmws');
    expect(screen.getByTestId('tree')).toBeInTheDocument();
    expect(headline()).toBe('By folder');
    expect(screen.queryByTestId('outputs-search')).toBeNull();
    expect(screen.queryByTestId('outputs-loading')).toBeNull();
  });

  it('the button that adds files has its place beside the title', () => {
    show('swarmws');
    expect(screen.getByTestId('tree').dataset.slot).toBe('title');
  });

  it('starred and by folder are lit while they are on, and pressed again go back to where the person was', async () => {
    show();
    await ready();
    const on = () => ['all', 'mockup', 'starred', 'folders'].filter((k) => screen.getByTestId(`outputs-kind-${k}`).getAttribute('aria-pressed') === 'true');
    click('outputs-kind-mockup');
    click('outputs-kind-folders');
    expect(on()).toEqual(['folders']);
    click('outputs-kind-folders');
    expect([on(), titles()]).toEqual([['mockup'], ['Nav']]);
    click('outputs-kind-starred');
    expect(on()).toEqual(['starred']);
    click('outputs-kind-starred');
    expect(on()).toEqual(['all']);
  });

  it('loading, then an error with a Retry that reads again', async () => {
    svc.fetchProducts.mockReset().mockRejectedValueOnce(new Error('down')).mockResolvedValue(ROWS);
    show();
    expect(screen.getByTestId('outputs-loading')).toBeInTheDocument();
    expect(await screen.findByTestId('outputs-error')).toHaveTextContent('could not be read');
    screen.getByTestId('outputs-retry').focus();
    click('outputs-retry');
    await ready();
    expect(svc.fetchProducts).toHaveBeenCalledTimes(2);
    expect(document.activeElement).toBe(screen.getByTestId('place-title'));
  });

  it('nothing made yet says what will show here; the list that is being filled is read again, not for ever', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      svc.fetchProducts.mockResolvedValue([]);
      show();
      expect(await screen.findByTestId('outputs-empty')).toHaveTextContent('show up here');
      await act(() => vi.advanceTimersByTimeAsync(6_000));
      expect(svc.fetchProducts.mock.calls.length).toBeGreaterThan(1);
      svc.fetchProducts.mockResolvedValue(ROWS);
      await act(() => vi.advanceTimersByTimeAsync(3_000));
      expect(titles()).toContain('Nav');
      const reads = svc.fetchProducts.mock.calls.length;
      await act(() => vi.advanceTimersByTimeAsync(20_000));
      expect(svc.fetchProducts.mock.calls.length).toBe(reads);
    } finally { vi.useRealTimers(); }
  });

  it.each([['an empty workspace', 25, () => svc.fetchProducts.mockResolvedValue([])], ['a list that cannot be read', 1, () => svc.fetchProducts.mockRejectedValue(new Error('down'))]])(
    '%s is not asked for ever', async (_why, atMost, arrange) => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      try {
        arrange();
        show();
        await act(() => vi.advanceTimersByTimeAsync(60_000));
        const reads = svc.fetchProducts.mock.calls.length;
        expect(reads).toBeLessThanOrEqual(atMost);
        await act(() => vi.advanceTimersByTimeAsync(300_000));
        expect(svc.fetchProducts.mock.calls.length).toBe(reads);
      } finally { vi.useRealTimers(); }
    });

  it('a read that fails while the list is being filled is said, and the list still comes by itself', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      svc.fetchProducts.mockReset().mockResolvedValueOnce([]).mockRejectedValueOnce(new Error('down')).mockResolvedValue(ROWS);
      show();
      await screen.findByTestId('outputs-empty');
      await act(() => vi.advanceTimersByTimeAsync(2_600));
      expect(screen.getByTestId('outputs-retry')).toBeInTheDocument();
      await act(() => vi.advanceTimersByTimeAsync(2_600));
      expect(titles()).toContain('Nav');
    } finally { vi.useRealTimers(); }
  });

  it('past midnight what was made today is yesterday\'s', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true, now: new Date(2026, 11, 27, 23, 50) });
    try {
      render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><PageCanvasFrame place="outputs">
        <OutputsPage view="artifacts" onView={() => {}} close={close} onDispatch={onDispatch} /></PageCanvasFrame></QueryClientProvider>);
      await ready();
      expect(headline()).toBe('2 made today');
      await act(() => vi.advanceTimersByTimeAsync(11 * 60_000));
      expect(headline()).toBe('3 made in the last 7 days');
      expect(screen.getAllByTestId('outputs-day')[0]).toHaveTextContent('Yesterday');
    } finally { vi.useRealTimers(); }
  });
});
