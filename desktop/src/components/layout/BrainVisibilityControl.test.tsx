/**
 * Save errors are said where the person saves (the Bots settings changed from chat task):
 *
 * - Brain Hub's Bot visibility control is read only: the value is changed in Settings >
 *   Human settings, whose row says the backend's reason when a save fails
 *   (HumanSettingsTab.test.tsx);
 * - the Bots page says next to "Save the policy" what the save came to: saved, or the
 *   reason it was not (the page's error line sits at the top, out of sight);
 * - the approval card keeps the reason's line breaks, so a card listing several Bot
 *   setting changes shows one per line.
 *
 * The Bots service is mocked at its boundary; the components are the real ones.
 */
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ApiError } from '../../services/api';
import type { BotCard, BotDetail } from '../../services/bots';
import pageFixture from './__fixtures__/bot-page.json';

const svc = vi.hoisted(() => ({
  list: vi.fn(),
  detail: vi.fn(),
  setPolicy: vi.fn(),
  brainVisibility: vi.fn(),
  setBrainVisibility: vi.fn(),
}));
vi.mock('../../services/bots', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/bots')>();
  return { ...actual, botsService: svc };
});
const inboxSvc = vi.hoisted(() => {
  const empty = () => Promise.resolve([]);
  return {
    counts: () => Promise.resolve({ reply: 0, proposed: 0, aware: 0, trend: 0, sends_need_you: 0, skipped: 0,
      unhealthy_sources: [], updated_at: new Date().toISOString() }),
    items: empty, sources: empty, listFeeds: empty, availableSources: empty, refresh: () => Promise.resolve(),
    sends: () => Promise.resolve({ need_you: [], sent: [], total_7d: 0, auto_7d: 0 }),
  };
});
vi.mock('../../services/inbox', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/inbox')>();
  return { ...actual, inboxService: inboxSvc };
});

import { BrainVisibilityControl } from './BrainHub';
import { BotsContent } from './BotsOverlay';
import { InlinePermissionRequest } from '../../pages/chat/components/InlinePermissionRequest';

afterEach(() => { cleanup(); vi.clearAllMocks(); });

const withQuery = (node: React.ReactNode) => {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{node}</QueryClientProvider>);
};

describe('Brain Hub visibility control', () => {
  it('is read only: it shows the stored value and links to Human settings', async () => {
    svc.list.mockResolvedValue([{ id: 'helper' }]);
    svc.brainVisibility.mockResolvedValue({ Beta: 'internal-ok' });
    const opened: unknown[] = [];
    const onOpen = (e: Event) => opened.push((e as CustomEvent<{ tab?: string }>).detail?.tab);
    window.addEventListener('swarm:open-settings', onOpen);
    withQuery(<BrainVisibilityControl name="Beta" />);
    await waitFor(() => expect(screen.getByTestId('brain-bot-visibility-value').textContent)
      .toBe('you and people inside your organisation'));
    expect(screen.queryByRole('combobox')).toBeNull();
    fireEvent.click(screen.getByTestId('brain-bot-visibility-change'));
    expect(opened).toEqual(['human-settings']);
    expect(svc.setBrainVisibility).not.toHaveBeenCalled();
    window.removeEventListener('swarm:open-settings', onOpen);
  });

  it('is not shown while no Bot exists: it decides nothing then', async () => {
    svc.list.mockResolvedValue([]);
    svc.brainVisibility.mockResolvedValue({ Beta: 'internal-ok' });
    withQuery(<BrainVisibilityControl name="Beta" />);
    await waitFor(() => expect(svc.list).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.queryByTestId('brain-bot-visibility')).toBeNull();
    expect(svc.brainVisibility).not.toHaveBeenCalled();
  });
});

describe('Bots page policy save', () => {
  const PAGE = pageFixture as unknown as BotDetail;
  const card = (d: BotDetail): BotCard => ({
    id: d.id, name: d.name, keeps: d.keeps, status: d.status, status_reason: d.status_reason,
    runtime: d.runtime, last_wake_at: d.last_wake_at, open_escalations: d.open_escalations,
  });

  it('says next to the button whether the policy was saved', async () => {
    svc.list.mockResolvedValue([card(PAGE)]);
    svc.detail.mockResolvedValue(PAGE);
    svc.setPolicy.mockRejectedValueOnce(
      new ApiError({ code: 'invalid_policy', message: 'read holds brains and personal' }, 422));
    withQuery(<BotsContent close={() => {}} />);
    fireEvent.click(await screen.findByTestId('bots-page-settings'));
    const input = await screen.findByTestId('bot-policy-input');
    fireEvent.change(input, { target: { value: '{"read": {"x": 1}}' } });
    fireEvent.click(screen.getByTestId('bot-policy-save'));
    const note = await screen.findByTestId('bot-policy-note');
    expect(note.textContent).toContain('read holds brains and personal');
    svc.setPolicy.mockResolvedValueOnce(undefined);
    fireEvent.click(screen.getByTestId('bot-policy-save'));
    await waitFor(() => expect(screen.getByTestId('bot-policy-note').textContent).not.toContain('read holds'));
    expect(svc.setPolicy).toHaveBeenCalledTimes(2);
  });
});

describe('approval card', () => {
  it('keeps one listed change per line', () => {
    const reason = 'Change Bot settings:\n• Brain "SecDLC", visibility to Bots: owner-only → internal-ok\n• Code-review source crux: off → on';
    render(<InlinePermissionRequest requestId="perm_1" toolName="Bash" isPending
      toolInput={{ command: '"$SWARM_BACKEND_BIN" bots change --brain SecDLC=internal-ok --own-changes on' }}
      reason={reason} onDecision={() => {}} />);
    const shown = screen.getByText((_, el) => el?.tagName === 'P' && (el.textContent ?? '').startsWith('Change Bot settings'));
    expect(shown.textContent).toBe(reason);
    expect(shown.className).toContain('whitespace-pre-line');
  });
});
