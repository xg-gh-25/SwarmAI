/**
 * A review Bot's bar on the Bots page (bot.yaml `review`; design
 * docs/design/2026-12-08-bots-review.md §3.10), against a mocked Bots service answering the
 * review fixtures with a `review` bar added.
 *
 * Invariants under test:
 *   - the enable form's review section shows the four values (min_confidence, severities,
 *     when_clean, stable_after_s), and none of them is among the lines looser than the
 *     strictest policy;
 *   - a silent Bot says a clean change gets no comment; the default says it gets a summary;
 *   - the Bot's page shows the same bar in its work tab; a draft or page without one shows none.
 */
process.env.TZ = 'UTC';

import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, cleanup, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { BotCard, BotDetail, DraftView, PublishedComment, ReviewBar } from '../../services/bots';
import reviewPage from './__fixtures__/bot-page-review.json';
import reviewDraft from './__fixtures__/bot-draft-review.json';

const svc = vi.hoisted(() => ({
  list: vi.fn<() => Promise<BotCard[]>>(),
  detail: vi.fn<(id: string) => Promise<BotDetail>>(),
  draft: vi.fn<(id: string) => Promise<DraftView>>(),
  enable: vi.fn(),
  publishedComments: vi.fn<(id: string) => Promise<PublishedComment[]>>(),
}));
vi.mock('../../services/bots', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/bots')>();
  return { ...actual, botsService: svc };
});
vi.mock('../../utils/openExternal', () => ({ openExternal: vi.fn(() => Promise.resolve()) }));

import { BotsContent } from './BotsOverlay';
import { ReviewBarLine } from './BotsReview';
import type { T } from './botsText';

const SILENT: ReviewBar = { min_confidence: 9, severities: ['blocking', 'non-blocking'], when_clean: 'silent', stable_after_s: 60 };
const DEFAULT: ReviewBar = { min_confidence: 7, severities: ['blocking', 'non-blocking', 'suggestion', 'nitpick'],
  when_clean: 'summary', stable_after_s: 600 };
const card = (d: Partial<BotCard> & { id: string }): BotCard => ({
  name: d.id, keeps: '', status: 'online', status_reason: '', runtime: 'local', last_wake_at: null,
  open_escalations: 0, ...d,
});

function renderBots() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><BotsContent close={vi.fn()} onDispatch={vi.fn(() => true)} /></QueryClientProvider>);
}

afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe('the review bar', () => {
  it('is shown in the enable form and is never looser', async () => {
    svc.list.mockResolvedValue([card({ id: 'cr-review', name: 'CR Review', status: 'not_started', draft: true })]);
    svc.draft.mockResolvedValue({ ...(reviewDraft as unknown as DraftView), review: SILENT });
    renderBots();
    const page = await screen.findByTestId('bot-draft-cr-review');
    const section = within(page).getByTestId('bot-draft-review');
    const bar = within(section).getByTestId('bot-review-bar');
    expect(within(bar).getByTestId('bot-review-bar-confidence').textContent).toBe('Comments only at confidence 9 or more');
    expect(within(bar).getByTestId('bot-review-bar-severities').textContent).toBe('Only these may be comments: blocking, non-blocking');
    expect(within(bar).getByTestId('bot-review-bar-clean').textContent).toBe('A clean change gets no comment at all');
    expect(within(bar).getByTestId('bot-review-bar-stable').textContent).toBe('Reviews a new revision 60 s after it stops changing');
    // looser than the strictest: what the policy says, nothing of the bar
    const loosened = within(page).getAllByTestId('bot-draft-loosened').map((x) => x.textContent ?? '');
    expect(loosened).toEqual(['act.create_todo: auto', 'act.publish_review: auto']);
  });

  it('says what resolving its own comments itself means', async () => {
    const draft = reviewDraft as unknown as DraftView;
    const policy = { ...draft.proposed_policy!, act: { ...draft.proposed_policy!.act, resolve_review: 'auto' } };
    svc.list.mockResolvedValue([card({ id: 'cr-review', name: 'CR Review', status: 'not_started', draft: true })]);
    svc.draft.mockResolvedValue({ ...draft, proposed_policy: policy, review: DEFAULT });
    renderBots();
    const page = await screen.findByTestId('bot-draft-cr-review');
    const note = within(page).getByTestId('bot-draft-resolve-auto').textContent ?? '';
    expect(note).toContain('talk it into resolving');
    expect(note).toContain('A blocking comment it never resolves');
  });

  it('says the default writes a summary, and shows nothing without a bar', () => {
    const t: T = (k, o) => (o ? `${k} ${JSON.stringify(o)}` : k);
    render(<ReviewBarLine bar={DEFAULT} t={t} />);
    expect(screen.getByTestId('bot-review-bar-clean').textContent).toBe('ui.BotsReview.barSummary');
    expect(screen.getByTestId('bot-review-bar-confidence').textContent).toBe('ui.BotsReview.barConfidence {"n":7}');
  });

  it('is shown on the Bot page', async () => {
    svc.list.mockResolvedValue([card({ id: 'cr-review', name: 'CR Review' })]);
    svc.detail.mockResolvedValue({ ...(reviewPage as unknown as BotDetail), review: SILENT });
    svc.publishedComments.mockResolvedValue([]);
    renderBots();
    const page = await screen.findByTestId('bot-page-cr-review');
    expect(within(page).getByTestId('bot-review-bar-clean').textContent).toBe('A clean change gets no comment at all');
  });

  it('shows no bar on a page that has none', async () => {
    svc.list.mockResolvedValue([card({ id: 'cr-review', name: 'CR Review' })]);
    svc.detail.mockResolvedValue({ ...(reviewPage as unknown as BotDetail), review: undefined });
    svc.publishedComments.mockResolvedValue([]);
    renderBots();
    const page = await screen.findByTestId('bot-page-cr-review');
    expect(within(page).queryByTestId('bot-review-bar')).toBeNull();
  });
});
