/**
 * The Sources view's "Code review" group (BotReviewSources), against a mocked Bots service.
 *
 * Invariants under test:
 *   - each registered review source is a row with its state: GitHub says it uses the gh
 *     login, the internal review system says it is not set up, a failed read says it needs
 *     you, with its fix and why under the name;
 *   - the crux form sends the alias and host (trimmed) and says what the backend saved, then
 *     reads the list again;
 *   - a refused save says the backend's reason (422), and a failure with no reason a
 *     generic sentence; nothing claims it was saved;
 *   - Save is off until both fields have text; the form takes the focus; its button is off
 *     while the check runs, and the result stays after the form is closed;
 *   - "ready" only after a read worked: a source set up but not read says so;
 *   - a re-read of the list that fails keeps the rows on screen;
 *   - while the check runs the focused Save stays enabled (a second press sends nothing) and
 *     Escape does nothing; otherwise Escape closes the form and the focus goes to its button;
 *   - a source already set up says its saved pair is kept; a "saved" line goes once a later
 *     read fails; a failure with no fix and no why still says what to do;
 *   - "Also review my own changes" starts as the list says it is saved (off when the list
 *     does not say) and is sent with the alias and host; the saved line says it was read.
 * Made-up values only, the reserved host review.example.test.
 */
import { describe, it, expect, vi, beforeEach, afterEach, afterAll } from 'vitest';
import { render, screen, cleanup, fireEvent, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import i18n from '../../i18n';
import { ApiError } from '../../services/api';
import type { ReviewSource } from '../../services/bots';

const bots = vi.hoisted(() => ({
  reviewSources: vi.fn<() => Promise<ReviewSource[]>>(),
  setCrux: vi.fn(),
}));
vi.mock('../../services/bots', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/bots')>();
  return { ...actual, botsService: bots };
});

import { ReviewSourcesGroup } from './BotReviewSources';

const HOST = 'review.example.test';
const NOT_SET: ReviewSource[] = [
  { source: 'crux', configured: false, health: null },
  { source: 'github', configured: true, health: null },
];

beforeEach(async () => {
  await i18n.changeLanguage('en');
  bots.reviewSources.mockResolvedValue(NOT_SET);
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });
afterAll(async () => { await i18n.changeLanguage('en'); });

function renderGroup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><ReviewSourcesGroup /></QueryClientProvider>);
}

const fill = (alias: string, host: string) => {
  fireEvent.change(screen.getByTestId('bots-crux-alias'), { target: { value: alias } });
  fireEvent.change(screen.getByTestId('bots-crux-host'), { target: { value: host } });
};

describe('the Code review group', () => {
  it('lists each source with its state', async () => {
    bots.reviewSources.mockResolvedValue([
      { source: 'crux', configured: true, health: { ok: false, fix: 'run mwinit -f', why: 'login expired', at: '2026-12-08T10:00:00Z' } },
      { source: 'github', configured: true, health: { ok: true, fix: '', why: '', at: '2026-12-08T10:00:00Z' } },
    ]);
    renderGroup();
    const gh = await screen.findByTestId('bots-review-source-github');
    expect(gh.textContent).toContain('Uses your gh login');
    expect(within(gh).getByTestId('bots-review-source-state').textContent).toBe('Ready');
    expect(within(gh).queryByTestId('bots-crux-toggle')).toBeNull();
    const crux = screen.getByTestId('bots-review-source-crux');
    expect(crux.getAttribute('data-state')).toBe('failing');
    expect(within(crux).getByTestId('bots-review-source-state').textContent).toBe('Needs you');
    expect(within(crux).getByTestId('bots-review-source-fix').textContent).toBe('run mwinit -f');
    expect(within(crux).getByTestId('bots-review-source-why').textContent).toBe('login expired');
    expect(within(crux).getByTestId('bots-crux-toggle').textContent).toBe('Change');
  });

  it('says "not read yet", never "ready", for a source set up but not read', async () => {
    renderGroup();
    const gh = await screen.findByTestId('bots-review-source-github');
    expect(gh.getAttribute('data-state')).toBe('not_read');
    expect(within(gh).getByTestId('bots-review-source-state').textContent).toBe('Not read yet');
  });

  it('keeps the rows when a re-read fails', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><ReviewSourcesGroup /></QueryClientProvider>);
    await screen.findByTestId('bots-review-source-github');
    bots.reviewSources.mockRejectedValue(new Error('500'));
    await qc.invalidateQueries();
    await screen.findByTestId('bots-review-sources-stale');
    expect(screen.getByTestId('bots-review-source-github')).toBeTruthy();
    expect(screen.queryByTestId('bots-review-sources-error')).toBeNull();
  });

  it('says when gh is missing and when crux is not set up', async () => {
    bots.reviewSources.mockResolvedValue([
      { source: 'crux', configured: false, health: null }, { source: 'github', configured: false, health: null }]);
    renderGroup();
    const gh = await screen.findByTestId('bots-review-source-github');
    expect(within(gh).getByTestId('bots-review-source-state').textContent).toBe('gh is not installed');
    const crux = screen.getByTestId('bots-review-source-crux');
    expect(within(crux).getByTestId('bots-review-source-state').textContent).toBe('Not set up');
    expect(within(crux).getByTestId('bots-crux-toggle').textContent).toBe('Set up');
  });
});

describe('the crux form', () => {
  it('sends the alias and host and says what was saved', async () => {
    bots.setCrux.mockResolvedValue({ alias: 'tester', host: HOST, own_changes: false, configured: true });
    renderGroup();
    fireEvent.click(await screen.findByTestId('bots-crux-toggle'));
    const save = screen.getByTestId('bots-crux-save') as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fill(' Tester ', ` ${HOST} `);
    expect(save.disabled).toBe(false);
    bots.reviewSources.mockResolvedValue([{ ...NOT_SET[0], configured: true,
      health: { ok: true, fix: '', why: '', at: '2026-12-08T10:00:00Z' } }, NOT_SET[1]]);   // the save's read worked
    fireEvent.click(save);
    expect((await screen.findByTestId('bots-crux-saved')).textContent)
      .toBe(`Saved: your queue as tester on ${HOST} was read.`);
    expect(bots.setCrux).toHaveBeenCalledWith('Tester', HOST, false);
    expect(screen.queryByTestId('bots-crux-error')).toBeNull();
    await waitFor(() => expect(screen.getByTestId('bots-review-source-crux').getAttribute('data-state')).toBe('ready'));
  });

  it('says the reason a save was refused', async () => {
    bots.setCrux.mockRejectedValue(new ApiError({ code: 'not_saved', message: 'crux: an alias is lowercase letters, digits, \'-\' or \'_\'' }, 422));
    renderGroup();
    fireEvent.click(await screen.findByTestId('bots-crux-toggle'));
    fill('../x', HOST);
    fireEvent.click(screen.getByTestId('bots-crux-save'));
    expect((await screen.findByTestId('bots-crux-error')).textContent).toContain('an alias is lowercase letters');
    expect(screen.queryByTestId('bots-crux-saved')).toBeNull();
    expect(screen.getByTestId('bots-review-source-crux').getAttribute('data-state')).toBe('not_set_up');
  });

  it('cannot be closed while the check runs, and keeps the result after closing', async () => {
    let answer: (v: unknown) => void = () => {};
    bots.setCrux.mockImplementation(() => new Promise((resolve) => { answer = resolve; }));
    renderGroup();
    const toggle = await screen.findByTestId('bots-crux-toggle') as HTMLButtonElement;
    fireEvent.click(toggle);
    expect(document.activeElement).toBe(screen.getByTestId('bots-crux-alias'));
    expect(toggle.getAttribute('aria-controls')).toBe(screen.getByTestId('bots-crux-form').id);
    fill('tester', HOST);
    const save = screen.getByTestId('bots-crux-save') as HTMLButtonElement;
    save.focus();
    fireEvent.click(save);
    await waitFor(() => expect(toggle.disabled).toBe(true));
    // the focused control stays usable: the focus does not fall to the page
    expect(save.disabled).toBe(false);
    expect(document.activeElement).toBe(save);
    expect((screen.getByTestId('bots-crux-alias') as HTMLInputElement).readOnly).toBe(true);
    fireEvent.click(save);                                  // a second press sends nothing
    fireEvent.keyDown(save, { key: 'Escape' });             // nor does Escape close it mid-check
    expect(screen.getByTestId('bots-crux-form')).toBeTruthy();
    expect(bots.setCrux).toHaveBeenCalledTimes(1);
    answer({ alias: 'tester', host: HOST, configured: true });
    await screen.findByTestId('bots-crux-saved');
    expect(toggle.disabled).toBe(false);
    fireEvent.click(toggle);
    expect(screen.queryByTestId('bots-crux-form')).toBeNull();
    expect(screen.getByTestId('bots-crux-saved').textContent).toContain('tester');
  });

  it('closes on Escape and gives the focus back to its button', async () => {
    renderGroup();
    const toggle = await screen.findByTestId('bots-crux-toggle');
    fireEvent.click(toggle);
    fireEvent.keyDown(screen.getByTestId('bots-crux-alias'), { key: 'Escape' });
    expect(screen.queryByTestId('bots-crux-form')).toBeNull();
    expect(document.activeElement).toBe(toggle);
  });

  it('says the saved pair is kept on a source already set up', async () => {
    bots.reviewSources.mockResolvedValue([{ source: 'crux', configured: true, health: null }]);
    renderGroup();
    fireEvent.click(await screen.findByTestId('bots-crux-toggle'));
    expect(screen.getByTestId('bots-crux-kept').textContent).toContain('stay until a new pair checks out');
  });

  it('drops the saved line once a later read says the source fails', async () => {
    bots.setCrux.mockResolvedValue({ alias: 'tester', host: HOST, configured: true });
    const failing: ReviewSource[] = [{ source: 'crux', configured: true, health: { ok: false, fix: '', why: '', at: '2026-12-08T11:00:00Z' } }];
    renderGroup();
    fireEvent.click(await screen.findByTestId('bots-crux-toggle'));
    fill('tester', HOST);
    bots.reviewSources.mockResolvedValue(failing);
    fireEvent.click(screen.getByTestId('bots-crux-save'));
    await waitFor(() => expect(screen.getByTestId('bots-review-source-crux').getAttribute('data-state')).toBe('failing'));
    expect(screen.queryByTestId('bots-crux-saved')).toBeNull();
    // a failure with neither fix nor why still says what to do
    expect(screen.getByTestId('bots-review-source-why').textContent).toContain('Check the alias and host');
  });

  it('sends "Also review my own changes" with the alias and host', async () => {
    bots.setCrux.mockResolvedValue({ alias: 'tester', host: HOST, own_changes: true, configured: true });
    renderGroup();
    fireEvent.click(await screen.findByTestId('bots-crux-toggle'));
    const own = screen.getByTestId('bots-crux-own') as HTMLInputElement;
    expect(own.checked).toBe(false);                       // the list says nothing: off
    expect(screen.getByLabelText('Also review my own changes')).toBe(own);
    fill('tester', HOST);
    fireEvent.click(own);
    fireEvent.click(screen.getByTestId('bots-crux-save'));
    expect((await screen.findByTestId('bots-crux-saved')).textContent)
      .toBe(`Saved: your queue and your own changes as tester on ${HOST} were read.`);
    expect(bots.setCrux).toHaveBeenCalledWith('tester', HOST, true);
  });

  it('starts "Also review my own changes" as saved, and can turn it off', async () => {
    bots.reviewSources.mockResolvedValue([{ source: 'crux', configured: true, health: null, own_changes: true }]);
    bots.setCrux.mockResolvedValue({ alias: 'tester', host: HOST, own_changes: false, configured: true });
    renderGroup();
    fireEvent.click(await screen.findByTestId('bots-crux-toggle'));
    const own = screen.getByTestId('bots-crux-own') as HTMLInputElement;
    expect(own.checked).toBe(true);
    fill('tester', HOST);
    fireEvent.click(own);
    fireEvent.click(screen.getByTestId('bots-crux-save'));
    expect((await screen.findByTestId('bots-crux-saved')).textContent)
      .toBe(`Saved: your queue as tester on ${HOST} was read.`);
    expect(bots.setCrux).toHaveBeenCalledWith('tester', HOST, false);
  });

  it('says a generic sentence when the failure has no reason', async () => {
    bots.setCrux.mockRejectedValue(new Error('Network Error'));
    renderGroup();
    fireEvent.click(await screen.findByTestId('bots-crux-toggle'));
    fill('tester', HOST);
    fireEvent.click(screen.getByTestId('bots-crux-save'));
    expect((await screen.findByTestId('bots-crux-error')).textContent).toBe('Could not save. Try again.');
  });
});
