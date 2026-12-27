/**
 * BotOpenLoops — the Bot page's "still open" section, from the fixture page the backend
 * builds (__fixtures__/bot-page.json, kept equal to the API's answer by
 * backend/tests/test_bots_routes.py).
 *
 * Invariants under test:
 *   - two lists: what you promised and what you wait for, each row with the counterpart,
 *     what, the due date, the age and a Close;
 *   - a due date that has come stands out; one still ahead does not;
 *   - Close calls the caller-checked route for that loop, through the page;
 *   - no open loops: the section is not shown.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, cleanup, fireEvent, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { BotCard, BotDetail } from '../../services/bots';
import pageFixture from './__fixtures__/bot-page.json';

const svc = vi.hoisted(() => ({
  list: vi.fn<() => Promise<BotCard[]>>(),
  roster: vi.fn(),
  detail: vi.fn<(id: string) => Promise<BotDetail>>(),
  setPaused: vi.fn(),
  setGoal: vi.fn(),
  accept: vi.fn(),
  closeEscalation: vi.fn(),
  closeLoop: vi.fn(),
}));
vi.mock('../../services/bots', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/bots')>();
  return { ...actual, botsService: svc };
});

import { BotsContent } from '../bots/BotsContent';
import { BotOpenLoops } from './BotOpenLoops';

const PAGE = pageFixture as unknown as BotDetail;
const card = (d: BotDetail): BotCard => ({
  id: d.id, name: d.name, keeps: d.keeps, status: d.status, status_reason: d.status_reason,
  runtime: d.runtime, last_wake_at: d.last_wake_at, open_escalations: d.open_escalations,
});

/** What GET /bots/roster answers for these cards: each is one of the person's Bots. */
const asRoster = async () => ({ channels_readable: true, bots: (await svc.list()).map((c) => ({
  ...c, kind: 'bot' as const, group: 'work' as const, attention_count: c.attention_count ?? null, waits: {}, fresh: 0 })) });
beforeEach(() => { svc.roster.mockImplementation(asRoster); });

afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe('BotOpenLoops', () => {
  it('lists what you promised and what you wait for on the Bot page, and closes one', async () => {
    svc.list.mockResolvedValue([card(PAGE)]);
    svc.detail.mockResolvedValue(PAGE);
    svc.closeLoop.mockResolvedValue(undefined);
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><BotsContent close={() => {}} target={{ bot: PAGE.id }} /></QueryClientProvider>);
    const section = await screen.findByTestId('bot-open-loops');

    const promised = within(section).getByTestId('bot-loops-promised');
    const row = within(promised).getByTestId('bot-loop-p-0a1b2c3d4e5f');
    expect(row).toHaveTextContent('Priya');
    expect(row).toHaveTextContent('send the launch deck');
    expect(row).toHaveTextContent('2026-11-28');
    expect(within(promised).queryByText('share the risk list')).toBeNull();   // closed in the ledger

    const waiting = within(section).getByTestId('bot-loops-waiting');
    const wrow = within(waiting).getByTestId('bot-loop-w-1f2e3d4c5b6a');
    expect(wrow).toHaveTextContent('Lei');
    expect(wrow).toHaveTextContent('whether the pricing page is approved');

    fireEvent.click(within(wrow).getByTestId('bot-loop-close-w-1f2e3d4c5b6a'));
    window.dispatchEvent(new Event('pagehide'));      // written once its way back is over
    await waitFor(() => expect(svc.closeLoop).toHaveBeenCalledWith('inbox-bot', 'w-1f2e3d4c5b6a'));
  });

  it('shows each row with its age, and makes a due date that has come stand out', () => {
    const now = Date.parse('2026-11-28T12:00:00Z');
    render(<BotOpenLoops loops={PAGE.open_loops} busy={false} onClose={() => {}} now={now} />);
    expect(screen.getByTestId('bot-loop-age-w-1f2e3d4c5b6a').textContent).toMatch(/4/);
    expect(screen.getByTestId('bot-loop-due-p-0a1b2c3d4e5f').className).toMatch(/status-error/);
    cleanup();
    render(<BotOpenLoops loops={PAGE.open_loops} busy={false} onClose={() => {}}
      now={Date.parse('2026-11-26T12:00:00Z')} />);
    expect(screen.getByTestId('bot-loop-due-p-0a1b2c3d4e5f').className).not.toMatch(/status-error/);
  });

  it('is not shown when nothing is open', () => {
    const { container } = render(<BotOpenLoops loops={{ promised: [], waiting: [] }} busy={false} onClose={() => {}} />);
    expect(container).toBeEmptyDOMElement();
  });
});
