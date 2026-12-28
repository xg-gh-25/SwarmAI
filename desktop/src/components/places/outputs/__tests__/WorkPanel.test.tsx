/**
 * What a Pollinate work holds (../WorkPanel): its pages with the changing ones marked, its
 * versions, checks, brief and outputs; a video's scenes. A failure is the agent's to fix, so
 * it is never in the attention or error colour. Could not be read, no longer there: said.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const fetchWorkView = vi.hoisted(() => vi.fn());
vi.mock('../../../../services/pollinate', async (importOriginal) => ({ ...await importOriginal<object>(), pollinateService: { fetchWorkView } }));
import type { PollinateWork } from '../../../../services/pollinate';
import { WorkPanel } from '../WorkPanel';
import { DECK, DECK_DIR, DECK_VIEW, FILM } from './fixtures';

const onFile = vi.fn();
const show = (work: PollinateWork = DECK) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><WorkPanel work={work} onFile={onFile} /></QueryClientProvider>);
const tab = (name: string) => fireEvent.click(screen.getByTestId(`work-tab-${name}`));
beforeEach(() => { onFile.mockReset(); fetchWorkView.mockReset().mockResolvedValue(DECK_VIEW); });
afterEach(cleanup);

describe('WorkPanel', () => {
  it('a deck: its pages, the changing ones marked, and where the open revision is', async () => {
    show();
    const frames = await screen.findAllByTestId('work-frame');
    expect(frames.map((f) => [f.textContent, f.dataset.changed])).toEqual([['Page 1', undefined], ['Page 2', 'true']]);
    expect(screen.getByTestId('work-now')).toHaveTextContent('Revising 2 pages · titles on one line');
    fireEvent.click(frames[0]);
    expect(onFile).toHaveBeenCalledWith(`${DECK_DIR}/out/slides/01-s-1.png`);
  });

  it('its versions the newest first, whose each is and how it did; its checks; its brief; its outputs', async () => {
    show();
    await screen.findByTestId('work-pages');
    tab('versions');
    const versions = screen.getAllByTestId('work-version');
    expect(versions.map((v) => [v.querySelector('b')?.textContent, v.dataset.by, v.dataset.status]))
      .toEqual([['Version 5', 'agent', 'failed'], ['Version 4', 'agent', 'ok'], ['Version 3', 'user', 'ok'], ['Version 1', 'user', 'ok']]);
    expect(versions[0]).toHaveTextContent('did not pass · stopped a change outside the request · nowrap 2');
    expect(versions[1]).toHaveTextContent('passed · current');
    expect(versions[2]).toHaveTextContent('You, by hand');
    tab('checks');
    expect(screen.getByTestId('work-stopped')).toHaveTextContent('page 9 changed');
    expect(screen.getAllByTestId('work-finding').map((f) => f.dataset.carried)).toEqual([undefined, 'true']);
    tab('brief');
    expect(within(screen.getByTestId('work-brief')).getAllByText(/./).map((p) => p.textContent)).toEqual(['Brief', 'Who: ACME leadership', 'Thesis: one line']);
    tab('outputs');
    const [deck, slides] = within(screen.getByTestId('work-outputs')).getAllByRole('button');
    const said = (b: HTMLElement) => [...b.querySelectorAll(':scope > :not(.material-symbols-outlined)')].map((x) => x.textContent).join('');
    expect([said(deck), said(slides)]).toEqual(['deck.html2.3 MB', 'slides31 files']);
    expect(slides).toBeDisabled();
    fireEvent.click(deck);
    expect(onFile).toHaveBeenCalledWith(`${DECK_DIR}/out/deck.html`);
  });

  it.each([['ok', 'All checks passed'], ['failed', 'The newest version did not pass'], [null, 'The newest version has not been checked yet']] as const)(
    'with nothing found, a newest version that is %s says so', async (status, said) => {
      fetchWorkView.mockResolvedValue({ ...DECK_VIEW, findings: [], guard: null, versions: [...DECK_VIEW.versions.slice(0, -1), { ...DECK_VIEW.versions[3], status }] });
      show();
      await screen.findByTestId('work-pages');
      tab('checks');
      expect(screen.getByTestId('work-checks')).toHaveTextContent(said);
    });

  it('the brief is read without its marks', async () => {
    fetchWorkView.mockResolvedValue({ ...DECK_VIEW, brief: '# Brief\n\n---\n- **Who**: `ACME`, see [the plan](x.md)\n1. keep 2 * 3 * 4' });
    show();
    await screen.findByTestId('work-pages');
    tab('brief');
    expect(within(screen.getByTestId('work-brief')).getAllByText(/./).map((p) => p.textContent)).toEqual(['Brief', '• Who: ACME, see the plan', '1. keep 2 * 3 * 4']);
  });

  it('never paints a failure in the attention or error colour', async () => {
    show();
    await screen.findByTestId('work-pages');
    for (const t of ['versions', 'checks']) { tab(t); expect(screen.getByTestId('work-panel').innerHTML).not.toMatch(/status-warning|status-error|color-waits/); }
  });

  it('a video: its scenes with their start; one with no frame cannot be opened', async () => {
    fetchWorkView.mockResolvedValue({ ...DECK_VIEW, work: FILM, versions: [], findings: [], guard: null, brief: null, slides: [], outputs: [],
      scenes: [{ id: 'S01', title: 'Opening', startS: 0, durationS: 9, image: 'a.jpg' }, { id: 'S02', title: null, startS: 69, durationS: 9, image: null }] });
    show(FILM);
    const frames = await screen.findAllByTestId('work-frame');
    expect(frames.map((f) => f.textContent)).toEqual(['Opening · 0:00', 'S02 · 1:09']);
    expect([(frames[0] as HTMLButtonElement).disabled, (frames[1] as HTMLButtonElement).disabled]).toEqual([false, true]);
    expect(screen.queryByTestId('work-tab-versions')).toBeNull();
    expect(screen.queryByTestId('work-tab-brief')).toBeNull();
  });

  it('could not be read: said, and read again; no longer registered: said', async () => {
    fetchWorkView.mockReset().mockRejectedValueOnce(new Error('down')).mockResolvedValue(null);
    show();
    expect(screen.getByTestId('work-loading')).toBeInTheDocument();
    fireEvent.click(await screen.findByTestId('work-retry'));
    await waitFor(() => expect(screen.getByTestId('work-gone')).toBeInTheDocument());
    cleanup();
    fetchWorkView.mockReset().mockRejectedValueOnce(new Error('down')).mockResolvedValue(DECK_VIEW);
    show();
    (await screen.findByTestId('work-retry')).focus();
    fireEvent.click(screen.getByTestId('work-retry'));
    await screen.findByTestId('work-pages');
    expect(document.activeElement).toBe(screen.getByTestId('work-tab-pages'));
  });
});
