/**
 * BrainPage — the way through the page, over the real services (./page):
 * - is every Brain a cell, with one, eleven and forty of them; do the arrows and a click work;
 * - does each id, link and event open its view, also one recorded before the page was there;
 * - does the id the app holds follow the view, and does the page's own name lead home;
 * - are loading, failed and nothing told apart.
 */
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
vi.mock('../../../../services/api', async (orig) => {
  const { api } = await import('./backend');
  return { ...(await orig<object>()), default: api };
});
vi.mock('../../../file-viewer/FileViewer', () => ({ default: (p: { initialFile: { filePath: string } }) => <div data-testid="viewer">{p.initialFile.filePath}</div> }));
vi.mock('../../../swarm-out/live', async (orig) => ({ ...(await orig<object>()), useRuns: () => ({ data: { runs: [], asks: [] }, failed: false, reload: () => {} }) }));
vi.mock('../MemoryView', () => ({ MemoryView: (p: { title: ReactNode }) => <div data-testid="memory-view">{p.title}</div> }));
vi.mock('../ContextFilesView', () => ({ ContextFilesView: (p: { title: ReactNode }) => <div data-testid="context-files-view">{p.title}</div> }));
vi.mock('../LibraryView', () => ({ LibraryView: () => <div data-testid="library-view" /> }));
vi.mock('../BetterView', () => ({ BetterView: () => <div data-testid="better-view" /> }));

import { PAGE_HOME_EVENT } from '../../../layout/pageBar';
import { openOverlayAt, takeOverlayTarget } from '../../../../utils/overlayTarget';
import { pageFiles } from '../../pageFiles';
import { FILES } from '../brainRows';
import { api, asked, backend, brain, general, hit, resetBackend } from './backend';
import { openPage, show, shownId, view } from './page';

const cell = (key: string) => screen.findByTestId(`cell-${key}`);
const cells = () => screen.getAllByTestId(/^cell-(?!mark|list)/).map((c) => c.dataset.key);

beforeEach(() => { resetBackend(); });
afterEach(() => { cleanup(); pageFiles.reset(); takeOverlayTarget('brain-hub'); vi.clearAllMocks(); });

describe('the overview', () => {
  it.each([[1, 7], [11, 17], [40, 23]])('%i Brains: %i cells, the fixed ones and a new one always there', async (n, count) => {
    resetBackend(Array.from({ length: n }, (_, i) => brain(`b${i}`, 100 - i, i === 0 ? 5 : 0)));
    show();
    await cell('b0');
    expect(cells()).toHaveLength(count);
    expect(cells()).toEqual(expect.arrayContaining([':general', ':memory', ':files', ':library', ':better', ':new']));
    expect(cells().at(-1)).toBe(':new');
    expect(screen.queryByTestId('brain-list')).toBeNull();   // the honeycomb is the list
  });

  it('with forty, the quiet ones are one cell that opens all of them in the page', async () => {
    resetBackend(Array.from({ length: 40 }, (_, i) => brain(`b${i}`, 100 - i)));
    show();
    fireEvent.click(await cell(':more'));
    const all = screen.getByTestId('brain-all');
    expect(within(all).getAllByTestId(/^brains-item-b/)).toHaveLength(40);
    expect(within(all).queryByTestId('brains-item-:memory')).toBeNull();
    fireEvent.click(within(all).getByTestId('brains-item-b39'));
    expect(await screen.findByTestId('one-brain')).toBeInTheDocument();
  });

  it('says how much there is and what the colour and the dot mean, the dot only when there is one', async () => {
    show();
    await cell('SwarmAI');
    const facts = screen.getByTestId('brain-facts');
    expect(facts).toHaveTextContent('3 Brains, 910 entries, 43 from this week');
    expect(facts).toHaveTextContent('Share from this week less');
    expect(facts.querySelectorAll('[data-tone^="depth-"]')).toHaveLength(5);
    expect(facts).not.toHaveTextContent('not finished');
    expect(screen.queryByTestId('brain-unfinished')).toBeNull();
    cleanup();
    resetBackend([brain('bad', 5, 0, { projectAgentStatus: 'invalid' })]);
    show();
    expect(await screen.findByTestId('cell-mark-bad')).toBeInTheDocument();
    expect(screen.getByTestId('brain-facts')).toHaveTextContent('something is not finished there');
    expect(screen.getByTestId('cell-bad')).toHaveAccessibleName('bad, 5 entries, Its Project Agent has a problem');
    expect(screen.getByTestId('cell-bad').title).toContain('Its Project Agent has a problem');
  });

  it('a Brain with something unfinished is a row that says what and opens it', async () => {
    resetBackend([brain('fine', 9), brain('bad', 5, 0, { projectAgentStatus: 'invalid' }), brain('new', 1, 0, { setupState: 'setting-up' })]);
    show();
    const rows = within(await screen.findByTestId('brain-unfinished'));
    expect(rows.getAllByRole('button').map((b) => b.dataset.testid)).toEqual(['unfinished-bad', 'unfinished-new']);
    expect(rows.getByTestId('unfinished-new')).toHaveTextContent('new Setup is not finished');
    fireEvent.click(rows.getByTestId('unfinished-bad'));
    expect(view()).toBe('bad');
  });

  it('one tab stop: the arrows go from cell to cell, Enter is the button\'s own', async () => {
    show();
    await cell('SwarmAI');
    const stops = () => screen.getAllByTestId(/^cell-(?!mark|list)/).filter((c) => c.tabIndex === 0);
    expect(stops()).toHaveLength(1);
    const order = cells();
    act(() => stops()[0].focus());
    fireEvent.keyDown(document.activeElement!, { key: 'ArrowRight' });
    expect((document.activeElement as HTMLElement).dataset.key).toBe(order[1]);
    fireEvent.keyDown(document.activeElement!, { key: 'End' });
    expect((document.activeElement as HTMLElement).dataset.key).toBe(':new');
    expect(stops()).toEqual([document.activeElement]);
    expect((document.activeElement as HTMLElement).tagName).toBe('BUTTON');
  });

  it('the fixed cells are there before the Brains, which say they are read', async () => {
    backend['/ddd/brains'] = () => new Promise(() => undefined);
    show();
    expect(await cell(':memory')).toBeInTheDocument();
    expect(screen.getByTestId('brain-facts')).toHaveTextContent('Reading the Brains');
  });

  it('a failed read says why and Retry reads again; the rest of the page still works', async () => {
    backend['/ddd/brains'] = new Error('disk is gone');
    show();
    expect(await screen.findByTestId('brains-error')).toHaveTextContent('disk is gone');
    expect(screen.getByTestId('cell-:memory')).toBeInTheDocument();
    resetBackend();
    fireEvent.click(within(screen.getByTestId('brains-error')).getByRole('button'));
    expect(await cell('SwarmAI')).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByTestId('brains-error')).toBeNull());
  });

  it('what was corrected and decided this week, each with its Brain; nothing says so', async () => {
    show();
    expect(await screen.findByTestId('brain-corrected-none')).toBeInTheDocument();
    expect(screen.getByTestId('brain-decided-none')).toBeInTheDocument();
    cleanup();
    backend['/ddd/brain/recent'] = { corrections: [hit('Finish what was agreed', { store: 'corrections', brain: null, type: 'correction', doc: 'EVOLUTION.md' })], decisions: Array.from({ length: 7 }, (_, i) => hit(`Decision ${i}`)) };
    show();
    expect(await screen.findByText('Finish what was agreed')).toBeInTheDocument();
    const decided = screen.getByTestId('brain-decided');
    expect(within(decided).getAllByTestId('brain-entry')).toHaveLength(5);
    expect(decided).toHaveTextContent('SwarmAI');
    fireEvent.click(screen.getByTestId('brain-decided-more'));
    expect(within(decided).getAllByTestId('brain-entry')).toHaveLength(7);
  });

  it('a failed week leaves the honeycomb and offers to read again', async () => {
    backend['/ddd/brain/recent'] = new Error('no');
    show();
    expect(await screen.findByTestId('brain-recent-error')).toBeInTheDocument();
    expect(await cell('SwarmAI')).toBeInTheDocument();
  });
});

describe('views and ids', () => {
  it.each([['context', 'memory-view'], ['library', 'library-view'], ['health', 'better-view'], ['learning', 'better-view']] as const)('%s opens its view, with the list beside it', async (id, testid) => {
    show(id);
    expect(await screen.findByTestId(testid)).toBeInTheDocument();
    expect(shownId()).toBe(id);
    expect(screen.getByTestId('brain-list')).toBeInTheDocument();
  });

  it('going to a view takes the id along; a Brain is under brain-hub', async () => {
    show();
    fireEvent.click(await cell(':memory'));
    expect(shownId()).toBe('context');
    fireEvent.click(screen.getByTestId('brains-item-:better'));
    expect(shownId()).toBe('health');
    fireEvent.click(await screen.findByTestId('brains-item-AIDLC'));
    expect(shownId()).toBe('brain-hub');
    expect(view()).toBe('AIDLC');
    expect(screen.getByTestId('brains-item-AIDLC')).toHaveAttribute('aria-current', 'page');
  });

  it('Memory and Context Files are cells and rows of their own; the files are under the id of Memory', async () => {
    show();
    expect(await cell(':memory')).toHaveTextContent('Memory');
    expect(await cell(':files')).toHaveTextContent('Context Files');
    fireEvent.click(await cell(':files'));
    const files = await screen.findByTestId('context-files-view');
    expect(within(files).getByTestId('brain-switch')).toHaveTextContent('Context Files');   // its title is the switch
    expect(screen.getAllByTestId('brain-switch')).toHaveLength(1);
    expect(shownId()).toBe('context');
    expect(screen.getByTestId('brains-item-:files')).toHaveAttribute('aria-current', 'page');
    fireEvent.click(screen.getByTestId('brains-item-:memory'));
    expect(await screen.findByTestId('memory-view')).toBeInTheDocument();
    // the agent's "show Memory" while the files, under the same id, are open
    fireEvent.click(screen.getByTestId('brains-item-:files'));
    act(() => { window.dispatchEvent(new CustomEvent('swarm:show-context')); });
    expect(view()).toBe(':memory');
  });

  it('an id opened from outside while the page is open changes the view, and the same id leaves it', async () => {
    show();
    fireEvent.click(await cell('AIDLC'));
    openPage('brain-hub');
    expect(view()).toBe('AIDLC');
    openPage('library');
    expect(await screen.findByTestId('library-view')).toBeInTheDocument();
  });

  it('Escape in a view goes back to the overview, there it closes the page', async () => {
    const { close } = show();
    fireEvent.click(await cell('SwarmAI'));
    expect(view()).toBe('SwarmAI');
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(view()).toBe(':home');
    expect(close).not.toHaveBeenCalled();
  });

  it('New Brain is a page of its own', async () => {
    show();
    fireEvent.click(await cell(':new'));
    expect(screen.getByTestId('new-brain-page')).toBeInTheDocument();
  });

  it('a link with a Brain opens it, also from another view, and also when it is what opened the page', async () => {
    show('context');
    await screen.findByTestId('memory-view');
    act(() => openOverlayAt('brain-hub', 'AIDLC'));
    expect(view()).toBe('AIDLC');
    expect(shownId()).toBe('brain-hub');
    cleanup();
    openOverlayAt('brain-hub', 'SwarmAI');   // nothing listens yet
    show();
    await waitFor(() => expect(view()).toBe('SwarmAI'));
    // taken once: the next plain open is the overview
    cleanup();
    show();
    expect(await screen.findByTestId('honeycomb')).toBeInTheDocument();
  });

  it('a link to the context files opens them, from anywhere in the app ("What Swarm sees in this chat")', async () => {
    openOverlayAt('brain-hub', FILES);       // nothing listens yet
    show();
    expect(await screen.findByTestId('context-files-view')).toBeInTheDocument();
    expect(shownId()).toBe('context');
    cleanup();
    show('context');                         // and from the page itself, on its Memory
    await screen.findByTestId('memory-view');
    act(() => { openPage('brain-hub'); openOverlayAt('brain-hub', FILES); });
    expect(await screen.findByTestId('context-files-view')).toBeInTheDocument();
  });

  it.each([['the event with no Brain', 'swarm:show-brain-hub'], ["the page's name", PAGE_HOME_EVENT]])('%s goes home and clears the search', async (_w, event) => {
    show();
    fireEvent.change(await screen.findByTestId('brain-search'), { target: { value: 'board' } });
    openPage('context');
    await screen.findByTestId('memory-view');
    act(() => { window.dispatchEvent(new CustomEvent(event)); });
    expect(await screen.findByTestId('honeycomb')).toBeInTheDocument();
    expect(shownId()).toBe('brain-hub');
    expect(screen.getByTestId('brain-search')).toHaveValue('');
  });

  it('a Brain that is not there says so and leads back', async () => {
    const { ApiError } = await import('../../../../services/api');
    backend['/ddd/brains/Gone'] = new ApiError({ code: 'NOT_FOUND', message: 'no', detail: 'no such Brain' } as never, 404);
    openOverlayAt('brain-hub', 'Gone');
    show();
    fireEvent.click(await screen.findByTestId('brain-back'));
    expect(await screen.findByTestId('honeycomb')).toBeInTheDocument();
  });

  it('back on the overview the keyboard goes on from the cell it left', async () => {
    show();
    fireEvent.click(await cell('AIDLC'));
    fireEvent.click(screen.getByTestId('brains-item-:home'));
    await waitFor(() => expect((document.activeElement as HTMLElement).dataset.key).toBe('AIDLC'));
  });
});

describe('back on the overview the keyboard goes on from where the person came', () => {
  beforeEach(() => resetBackend(Array.from({ length: 40 }, (_, i) => brain(`b${i}`, 100 - i))));
  const focused = () => (document.activeElement as HTMLElement).dataset;
  it('from the list of the quiet ones, and from one of them: their cell', async () => {
    show();
    fireEvent.click(await cell(':more'));
    fireEvent.click(screen.getByTestId('brain-back'));
    await waitFor(() => expect(focused().key).toBe(':more'));
    act(() => openOverlayAt('brain-hub', 'b39'));
    fireEvent.click(await screen.findByTestId('brains-item-:home'));
    await waitFor(() => expect(focused().key).toBe(':more'));
  });
  it('where the cells are not displayed: its row', async () => {
    const real = HTMLElement.prototype.focus;
    // a browser gives nothing hidden the focus, jsdom does
    HTMLElement.prototype.focus = function focus(o?: FocusOptions) { if (!this.classList.contains('br-cell')) real.call(this, o); };
    show();
    act(() => openOverlayAt('brain-hub', 'b39'));
    fireEvent.click(await screen.findByTestId('brains-item-:home'));
    await waitFor(() => expect(focused().testid).toBe('brains-item-b39'));
    HTMLElement.prototype.focus = real;
  });
});

describe('General', () => {
  it('is the built-in Brain, apart from a project of the same name', async () => {
    resetBackend([brain('General', 7), brain('SwarmAI', 9)], general({ shadowed: true }));
    show();
    fireEvent.click(await cell('General'));
    expect(await screen.findByTestId('one-brain')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('brains-item-:general'));
    expect(screen.getByTestId('general-brain')).toBeInTheDocument();
    expect(asked).toContain('GET /ddd/brain/recent?brain=General');
  });

  it('a link to General opens the built-in one, with no request for a project of that name', async () => {
    openOverlayAt('brain-hub', 'General');
    show();
    expect(await screen.findByTestId('general-brain')).toBeInTheDocument();
    expect(asked).not.toContain('GET /ddd/brains/General');
    expect(await screen.findByTestId('general-library-count')).toHaveTextContent('52 documents');
    fireEvent.click(screen.getByTestId('general-open-library'));
    expect(shownId()).toBe('library');
  });

  it('its Runner Agent: none yet and not readable are two things', async () => {
    openOverlayAt('brain-hub', 'General');
    show();
    fireEvent.click(await screen.findByTestId('brain-more-agent'));
    expect(await screen.findByTestId('general-no-agent')).toBeInTheDocument();
    cleanup();
    backend['/ddd/runner-agent'] = new Error('no');
    openOverlayAt('brain-hub', 'General');
    show();
    fireEvent.click(await screen.findByTestId('brain-more-agent'));
    expect(await screen.findByTestId('general-agent-error')).toBeInTheDocument();
    expect(screen.queryByTestId('general-no-agent')).toBeNull();
  });
});

describe('the list and the switch', () => {
  it('more than ten Brains: a field narrows it, Enter opens the first, Escape clears it', async () => {
    resetBackend(Array.from({ length: 20 }, (_, i) => brain(`team-${i}`, 100 - i)));
    show('context');
    const find = await screen.findByTestId('brains-find');
    fireEvent.change(find, { target: { value: 'nothing like it' } });
    expect(screen.getByTestId('brain-list')).toHaveTextContent('No Brain');
    fireEvent.change(find, { target: { value: 'TEAM-17' } });
    expect(screen.getAllByTestId(/^brains-item-team/)).toHaveLength(1);
    fireEvent.keyDown(find, { key: 'Enter' });
    expect(view()).toBe('team-17');
  });

  it('a file beside the page: the row it was opened from stays in sight, not the list that is open above it', async () => {
    const into = vi.fn();
    HTMLElement.prototype.scrollIntoView = into;   // jsdom has none
    backend['/ddd/brain/recent'] = { decisions: [hit('Pack once', { doc: 'TECH.md', path: 'Projects/SwarmAI/2-understanding/TECH.md' })], corrections: [], week_by_doc: {} };
    backend['/ddd/brains/SwarmAI/distribution'] = { has_output: false, output_path: null, last_distribute_time: null, source_changed_since: null };
    show();
    fireEvent.click(await cell('SwarmAI'));
    fireEvent.click(await screen.findByTestId('part-file-TECH.md'));
    await screen.findByTestId('viewer');
    expect(into.mock.contexts.at(-1)).toBe(screen.getByTestId('part-file-TECH.md'));
    // from a control further down, that is what stays, though the list above is open too
    fireEvent.click(screen.getByTestId('brain-more-distribute'));
    await waitFor(() => expect(into.mock.contexts.at(-1)).toBe(screen.getByTestId('brain-more-distribute')));
    fireEvent.click(await screen.findByTestId('brain-aim'));
    expect(into.mock.contexts.at(-1)).toBe(screen.getByTestId('brain-aim'));
    expect(screen.getByTestId('brain-aim')).toHaveAttribute('aria-pressed', 'true');
    // two show the same file: the one that was pressed, not the first that is lit
    fireEvent.click(within(screen.getByTestId('brain-last')).getAllByText('Pack once')[0]);
    fireEvent.click(screen.getByTestId('part-file-TECH.md'));
    await waitFor(() => expect(screen.getByTestId('entry-doc')).toHaveAttribute('aria-pressed', 'true'));
    expect(into.mock.contexts.at(-1)).toBe(screen.getByTestId('part-file-TECH.md'));
    // walked to in the file tree: the row with the focus, not the part that shows the same file
    const row = document.createElement('div');
    row.setAttribute('role', 'treeitem'); row.tabIndex = 0;
    screen.getByTestId('brain-files').append(row);
    fireEvent.keyDown(row, { key: 'ArrowDown' });
    row.focus();
    act(() => pageFiles.open('brain', { path: 'Projects/SwarmAI/2-understanding/PRODUCT.md' }));
    expect(into.mock.contexts.at(-1)).toBe(row);
    delete (HTMLElement.prototype as Partial<HTMLElement>).scrollIntoView;
  });

  it('a file beside the page folds the list; the title opens it as a menu, Escape closes only that', async () => {
    const { close } = show();
    fireEvent.click(await cell('SwarmAI'));
    fireEvent.click(await screen.findByTestId('part-open-identity'));
    fireEvent.click(screen.getByTestId('part-file-AGENTS.md'));
    expect(await screen.findByTestId('viewer')).toHaveTextContent('Projects/SwarmAI/AGENTS.md');
    expect(screen.getByTestId('brain-page').dataset.list).toBe('folded');
    fireEvent.click(screen.getByTestId('brain-switch'));
    const menu = screen.getByTestId('brain-switch-menu');
    fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
    expect(screen.queryByTestId('brain-switch-menu')).toBeNull();
    expect(screen.getByTestId('viewer')).toBeInTheDocument();
    expect(close).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(screen.getByTestId('brain-switch'));
    fireEvent.click(screen.getByTestId('brain-switch'));
    fireEvent.click(within(screen.getByTestId('brain-switch-menu')).getByTestId('brains-item-AIDLC'));
    expect(view()).toBe('AIDLC');
    expect(menu).not.toBeInTheDocument();
  });
});

it('reads through the page only what it shows: no Brain is read before it is opened', async () => {
  show();
  await cell('SwarmAI');
  expect(api.get.mock.calls.map((c) => c[0]).filter((p) => /^\/ddd\/brains\/./.test(p))).toEqual([]);
});
