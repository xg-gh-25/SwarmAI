/**
 * BotKeptComments: a review Bot's comments kept for the person are shown grouped by change,
 * each with where it goes and its text; none kept shows nothing.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, cleanup, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import i18n from '../../i18n';
import { BotKeptComments } from './BotKeptComments';

const bots = vi.hoisted(() => ({ keptComments: vi.fn() }));
vi.mock('../../services/bots', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/bots')>();
  return { ...actual, botsService: { ...actual.botsService, ...bots } };
});

function renderIt() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><BotKeptComments botId="review-bot" /></QueryClientProvider>);
}

beforeEach(async () => { await i18n.changeLanguage('en'); });
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe('BotKeptComments', () => {
  it('shows each kept comment under its change, with where it goes', async () => {
    bots.keptComments.mockResolvedValue([
      { change: 'CR-1', url: 'javascript:alert(1)', revision: 2, at: '2026-12-08T10:00:00+00:00', file: '', line: 0,
        end_line: 0, blocking: false, body: "The Bot's view: comments" },
      { change: 'CR-1', url: null, revision: 2, at: '2026-12-08T10:00:00+00:00', file: 'PkgA:src/x.py', line: 3,
        end_line: 5, blocking: true, body: 'The cache never evicts.' }]);
    renderIt();
    const group = await screen.findByTestId('bot-kept-CR-1@2');
    expect(group.textContent).toContain('CR-1 · rev 2');
    expect(group.textContent).toContain('the whole change');
    expect(group.textContent).toContain('PkgA:src/x.py:3-5 · blocking');
    expect(screen.getAllByTestId('bot-kept-body').map((b) => b.textContent)).toEqual(
      ["The Bot's view: comments", 'The cache never evicts.']);
    expect(group.querySelector('a')).toBeNull();
  });

  it('shows nothing when no comment was kept', async () => {
    bots.keptComments.mockResolvedValue([]);
    const { container } = renderIt();
    await waitFor(() => expect(bots.keptComments).toHaveBeenCalledWith('review-bot'));
    expect(container.textContent).toBe('');
  });
});
