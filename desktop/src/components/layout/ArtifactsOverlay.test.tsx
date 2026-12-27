/**
 * ArtifactsOverlay — the Outputs list, with the product registry, the Swarm Out runs and the
 * file viewer mocked. Questions a person has of it:
 * - is one piece of work one row, under its day, newest first, with its other files a click
 *   away; do the kinds narrow it; does what is older wait behind one line;
 * - does a click show it beside the list (the page stays), marked in the list;
 * - does the search reach every file, of any age or role; do the starred files show;
 * - does the star light at once and go back when it could not be saved;
 * - are loading, failed and empty told apart.
 * Which files make an outcome: outcomes.test.ts. The preview's buttons: OutputPreview.test.tsx.
 */
import { PAGE_HOME_EVENT } from './pageBar';
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { act, render, screen, cleanup, waitFor, fireEvent, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { Product } from '../../services/radar';

const svc = vi.hoisted(() => ({ fetchProducts: vi.fn(), setStarred: vi.fn(), fetchOutputSession: vi.fn() }));
vi.mock('../../services/radar', () => ({ radarService: svc }));
const RUN = 'so_0123456789ab';
vi.mock('../swarm-out/live', () => ({
  useRuns: () => ({ data: { runs: [{ dispatch_id: 'so_0123456789ab', title: 'Scan the market' }] }, failed: false, reload: () => {} }),
}));
vi.mock('../file-viewer/FileViewer', () => ({
  default: (p: { initialFile: { filePath: string } }) => <div data-testid="viewer">{p.initialFile.filePath}</div>,
}));

import { ArtifactsContent } from './ArtifactsOverlay';
import { relativeTime } from '../places/time';

// noon, local time: the day headings are the reader's own days
const NOW = new Date(2026, 8, 30, 12, 0).getTime();
const daysAgo = (d: number) => new Date(NOW - d * 86_400_000).toISOString();
const prod = (path: string, days: number, extra: Partial<Product> = {}): Product => ({
  path, role: 'Deliverables', kind: 'content', gitignored: false, firstProduced: daysAgo(days), lastTouched: daysAgo(days), ...extra,
});

const DECK = 'Projects/AIDLC/assets/2026-09-29-ai-native-deck/index.html';
const FIXTURE: Product[] = [
  prod('Knowledge/Reports/weekly.md', 0),
  prod(`Knowledge/JobResults/${RUN}/scan.md`, 0.1),
  prod(DECK, 1),
  prod('Projects/AIDLC/assets/2026-09-29-ai-native-deck/page-1.png', 1),
  prod('Projects/AIDLC/assets/2026-09-29-ai-native-deck/page-2.png', 1),
  prod('Knowledge/Library/2026-08-20-old-flagship.pdf', 40, { starred: true }),
  prod('Projects/SwarmAI/2-understanding/TECH.md', 3, { role: 'Knowledge', starred: true }),
  prod('Projects/SwarmAI/.artifacts/runs/run_1/REPORT.md', 1, { role: 'Pipeline', displayLabel: 'Fix the data root' }),
];

function show() {
  const close = vi.fn();
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><ArtifactsContent close={close} onDispatch={() => true} now={NOW} /></QueryClientProvider>);
  return { close };
}
const titles = () => screen.queryAllByTestId('artifacts-outcome').map((r) => within(r).getAllByTestId('artifacts-open')[0].querySelector('span span')?.textContent);
const outcome = (title: string) => screen.getAllByTestId('artifacts-outcome').find((r) => within(r).queryByText(title)) as HTMLElement;

beforeEach(() => {
  svc.fetchProducts.mockReset().mockResolvedValue(FIXTURE);
  svc.setStarred.mockReset().mockResolvedValue(undefined);
});
afterEach(() => cleanup());

describe('the list', () => {
  it('one row per piece of work, under its day, newest first; notes and pipeline reports are not here', async () => {
    show();
    await screen.findByText('Weekly');
    expect(titles()).toEqual(['Weekly', 'Scan the market', 'Ai native deck']);
    const headings = screen.getAllByRole('heading').map((h) => h.textContent);
    expect(headings).toEqual(['Today', 'Yesterday']);
    expect(within(outcome('Ai native deck')).getByTestId('artifacts-badge')).toHaveTextContent('HTML');
    expect(outcome('Ai native deck')).toHaveTextContent('AIDLC');
    expect(outcome('Weekly')).toHaveTextContent('General');
    expect(outcome('Scan the market')).toHaveTextContent('from a Hive');
  });

  it('the other files of a row unfold under it, and fold again', async () => {
    show();
    await screen.findByText('Ai native deck');
    const row = outcome('Ai native deck');
    const more = within(row).getByTestId('artifacts-files');
    expect(more).toHaveTextContent('3 files');
    expect(within(outcome('Weekly')).queryByTestId('artifacts-files')).toBeNull();   // one file: nothing to unfold
    fireEvent.click(more);
    expect(within(row).getAllByTestId('artifacts-file')).toHaveLength(3);
    fireEvent.click(more);
    expect(within(row).queryAllByTestId('artifacts-file')).toHaveLength(0);
  });

  it('a kind narrows it; one with nothing says so', async () => {
    show();
    await screen.findByText('Weekly');
    fireEvent.click(screen.getByTestId('artifacts-kind-deck'));
    expect(titles()).toEqual(['Ai native deck']);
    fireEvent.click(screen.getByTestId('artifacts-kind-screenshot'));
    expect(screen.getByTestId('artifacts-empty')).toHaveTextContent('Nothing of this kind yet.');
    fireEvent.click(screen.getByTestId('artifacts-kind-all'));
    expect(titles()).toHaveLength(3);
  });

  it('what is older than two weeks waits behind one line that counts it', async () => {
    show();
    await screen.findByText('Weekly');
    expect(screen.queryByText('Old flagship')).toBeNull();
    const older = screen.getByTestId('artifacts-older');
    expect(older).toHaveTextContent('1 older');
    fireEvent.click(older);
    expect(titles()).toEqual(['Weekly', 'Scan the market', 'Ai native deck', 'Old flagship']);
    expect(screen.queryByTestId('artifacts-older')).toBeNull();
  });

  it('with nothing recent, the older ones are listed at once', async () => {
    svc.fetchProducts.mockResolvedValue([prod('Knowledge/Reports/spring.md', 90), prod('Knowledge/Reports/undated.md', 0, { lastTouched: 'bogus' })]);
    show();
    await screen.findByText('Spring');
    expect(titles()).toEqual(['Spring', 'Undated']);
    expect(screen.getByText('No date')).toBeInTheDocument();       // never dropped
    expect(screen.queryByTestId('artifacts-older')).toBeNull();
  });
});

describe('a click', () => {
  it('shows the output beside the list, which marks it; the page stays', async () => {
    const { close } = show();
    fireEvent.click(await screen.findByText('Ai native deck'));
    expect(await screen.findByTestId('viewer')).toHaveTextContent(DECK);
    expect(screen.getByTestId('output-preview')).toHaveAccessibleName('Ai native deck');
    expect(within(outcome('Ai native deck')).getAllByTestId('artifacts-open')[0].getAttribute('aria-pressed')).toBe('true');
    expect(within(outcome('Weekly')).getAllByTestId('artifacts-open')[0].getAttribute('aria-pressed')).toBe('false');
    expect(close).not.toHaveBeenCalled();
    // another of its files, from the unfolded list
    fireEvent.click(within(outcome('Ai native deck')).getByTestId('artifacts-files'));
    fireEvent.click(screen.getByText('Page 2'));
    await waitFor(() => expect(screen.getByTestId('viewer')).toHaveTextContent('page-2.png'));
    // the shown one again: the list has the page to itself
    fireEvent.click(screen.getByText('Page 2'));
    expect(screen.queryByTestId('output-preview')).toBeNull();
    expect(close).not.toHaveBeenCalled();
  });
});

describe('the preview is closed first', () => {
  it('by Escape and by the page\'s name; the search box keeps its own Escape', async () => {
    const { close } = show();
    fireEvent.click(await screen.findByText('Ai native deck'));
    const box = screen.getByRole('textbox') as HTMLInputElement;
    fireEvent.change(box, { target: { value: 'deck' } });
    fireEvent.keyDown(box, { key: 'Escape' });
    expect(box.value).toBe('');
    expect(screen.getByTestId('output-preview')).toBeInTheDocument();
    fireEvent.keyDown(screen.getByTestId('output-close'), { key: 'Escape' });
    expect(screen.queryByTestId('output-preview')).toBeNull();
    fireEvent.click(await screen.findByText('Ai native deck'));
    act(() => { window.dispatchEvent(new CustomEvent(PAGE_HOME_EVENT)); });
    expect(screen.queryByTestId('output-preview')).toBeNull();
    expect(close).not.toHaveBeenCalled();
  });
});

describe('search and stars', () => {
  const type = (value: string) => fireEvent.change(screen.getByTestId('artifacts-search'), { target: { value } });
  const files = () => screen.queryAllByTestId('artifacts-file').map((r) => within(r).getByTestId('artifacts-open').title);

  it('the search reads every file: older ones, notes, a pipeline report by its task', async () => {
    show();
    await screen.findByText('Weekly');
    type('flagship');
    await waitFor(() => expect(files()).toEqual(['Knowledge/Library/2026-08-20-old-flagship.pdf']));
    type('TECH');
    await waitFor(() => expect(files()).toEqual(['Projects/SwarmAI/2-understanding/TECH.md']));
    type('data root');
    expect(await screen.findByText('Fix the data root')).toBeInTheDocument();
    type('zzz');
    expect(await screen.findByTestId('artifacts-no-match')).toHaveTextContent('No file matches.');
  });

  it('Escape empties the search and stays; on an empty box it is left for the page', async () => {
    show();
    await screen.findByText('Weekly');
    const box = screen.getByTestId('artifacts-search') as HTMLInputElement;
    type('flagship');
    await waitFor(() => expect(files()).toHaveLength(1));
    expect(fireEvent.keyDown(box, { key: 'Escape' })).toBe(false);     // handled here
    expect(box.value).toBe('');
    await waitFor(() => expect(titles()).toHaveLength(3));
    expect(fireEvent.keyDown(box, { key: 'Escape' })).toBe(true);
  });

  it('a hit opens in the preview too', async () => {
    show();
    await screen.findByText('Weekly');
    type('flagship');
    fireEvent.click(await screen.findByText('Old flagship'));
    expect(await screen.findByTestId('viewer')).toHaveTextContent('old-flagship.pdf');
  });

  it('a long result says how many of how many', async () => {
    svc.fetchProducts.mockResolvedValue(Array.from({ length: 120 }, (_, i) => prod(`Knowledge/Reports/note-${i}.md`, 1)));
    show();
    await screen.findAllByTestId('artifacts-outcome');
    type('note');
    expect(await screen.findByTestId('artifacts-capped')).toHaveTextContent('100 of 120');
    expect(files()).toHaveLength(100);
  });

  it('the star beside the search lists the starred files, of any role and age', async () => {
    show();
    await screen.findByText('Weekly');
    fireEvent.click(screen.getByTestId('artifacts-starred'));
    expect(files()).toEqual(['Projects/SwarmAI/2-understanding/TECH.md', 'Knowledge/Library/2026-08-20-old-flagship.pdf']);
  });

  it('with none starred it says how to star one', async () => {
    svc.fetchProducts.mockResolvedValue([prod('Knowledge/Reports/weekly.md', 0)]);
    show();
    await screen.findByText('Weekly');
    fireEvent.click(screen.getByTestId('artifacts-starred'));
    expect(screen.getByTestId('artifacts-no-match')).toHaveTextContent('No starred files yet.');
  });

  it('a row\'s star is saved and lit at once, and does not open the file', async () => {
    svc.setStarred.mockReturnValue(new Promise(() => {}));             // still being saved
    show();
    await screen.findByText('Weekly');
    const star = () => within(outcome('Weekly')).getByTestId('artifacts-star');
    expect(star().getAttribute('aria-pressed')).toBe('false');
    fireEvent.click(star());
    expect(svc.setStarred).toHaveBeenCalledWith('default', 'Knowledge/Reports/weekly.md', true);
    await waitFor(() => expect(star().getAttribute('aria-pressed')).toBe('true'));
    expect(screen.queryByTestId('output-preview')).toBeNull();
  });

  it('a star that could not be saved goes back', async () => {
    let fail = () => {};
    svc.setStarred.mockReturnValue(new Promise((_, reject) => { fail = () => reject(new Error('down')); }));
    show();
    await screen.findByText('Weekly');
    const star = () => within(outcome('Weekly')).getByTestId('artifacts-star');
    fireEvent.click(star());
    await waitFor(() => expect(star().getAttribute('aria-pressed')).toBe('true'));
    fail();
    await waitFor(() => expect(star().getAttribute('aria-pressed')).toBe('false'));
  });
});

describe('before there is a list', () => {
  it('loading, then an error with a Retry that reads again', async () => {
    svc.fetchProducts.mockReset().mockRejectedValueOnce(new Error('down')).mockResolvedValue(FIXTURE);
    show();
    expect(screen.getByTestId('artifacts-loading')).toBeInTheDocument();
    expect(await screen.findByTestId('artifacts-error')).toHaveTextContent("Couldn't load what Swarm made.");
    fireEvent.click(screen.getByTestId('artifacts-retry'));
    expect(await screen.findByText('Weekly')).toBeInTheDocument();
    expect(svc.fetchProducts).toHaveBeenCalledTimes(2);
  });

  it('nothing made yet says what will show here', async () => {
    svc.fetchProducts.mockResolvedValue([]);
    show();
    expect(await screen.findByTestId('artifacts-empty')).toHaveTextContent('Nothing here yet.');
  });
});

describe('relativeTime', () => {
  it('minutes, hours, days, then the date; empty when it cannot be read', () => {
    const at = (min: number) => relativeTime(new Date(NOW - min * 60_000).toISOString(), NOW);
    expect([at(0), at(5), at(180), at(2 * 1440), at(10 * 1440)]).toEqual(['now', '5m', '3h', '2d', '2026-09-20']);
    expect(relativeTime('not-a-date', NOW)).toBe('');
  });
});
