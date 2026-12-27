/**
 * The short title on a chat's tab: shown once the backend has one, with the first words
 * still on hover; the first words stay when there is none or it cannot be asked; a chat
 * that is not stored yet and a Hive session are never asked for.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { SessionTab } from './components/SessionTab';
import { chatService } from '../../services/chat';
import type { TabTaskState } from './useTaskStates';

vi.mock('../../services/chat', () => ({ chatService: { shortTitle: vi.fn() } }));
const ask = vi.mocked(chatService.shortTitle);
const FIRST = 'Look at the whole Bots experience and tell me what to simplify';

function show(over: { sessionId?: string; variant?: 'hive' } = { sessionId: 's1' }) {
  const { variant, ...tab } = over;
  render(
    <QueryClientProvider client={new QueryClient()}>
      <SessionTab tab={{ id: 't', title: FIRST, agentId: 'a', isNew: false, ...tab }} variant={variant} isActive={false} onSelect={vi.fn()} onClose={vi.fn()} />
    </QueryClientProvider>,
  );
}
const shown = () => screen.getByRole('tab').querySelector('.chat-tab-title')!.textContent;
const settle = (ms = 0) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

afterEach(() => { cleanup(); vi.useRealTimers(); ask.mockReset(); });

describe('useShortTitle', () => {
  it('shows the short title; the hover keeps the first words', async () => {
    vi.useFakeTimers();
    ask.mockResolvedValue('Bots redesign');
    show();
    expect(shown()).toBe(FIRST);
    await settle();
    expect(shown()).toBe('Bots redesign');
    expect(screen.getByRole('tab').getAttribute('title')).toContain(FIRST);
    await settle(120_000);
    expect(ask).toHaveBeenCalledTimes(1);
  });

  it('none yet: asked again a few times, then left alone', async () => {
    vi.useFakeTimers();
    ask.mockResolvedValue(null);
    show();
    await settle(600_000);
    expect(shown()).toBe(FIRST);
    expect(ask).toHaveBeenCalledTimes(3);
  });

  it('asked again when a turn ends and there is still none', async () => {
    vi.useFakeTimers();
    ask.mockResolvedValue(null);
    const client = new QueryClient();
    const tab = (working: boolean) => (
      <QueryClientProvider client={client}>
        <SessionTab tab={{ id: 't', title: FIRST, agentId: 'a', isNew: false, sessionId: 's1' }} isActive={false} onSelect={vi.fn()} onClose={vi.fn()}
          task={{ tabId: 't', sessionId: 's1', title: FIRST, state: { kind: working ? 'running' : 'finished' }, enteredAt: 1, runs: null } as TabTaskState} />
      </QueryClientProvider>);
    const { rerender } = render(tab(true));
    await settle(600_000);
    ask.mockResolvedValue('Bots redesign');
    rerender(tab(false));
    await settle();
    expect(shown()).toBe('Bots redesign');
  });

  it('cannot be asked: the first words stay, and it stops too', async () => {
    vi.useFakeTimers();
    ask.mockRejectedValue(new Error('offline'));
    show();
    await settle(600_000);
    expect(shown()).toBe(FIRST);
    expect(ask).toHaveBeenCalledTimes(3);
  });

  it('a chat not stored yet, and a Hive session, are not asked for', async () => {
    vi.useFakeTimers();
    show({});
    show({ sessionId: 's1', variant: 'hive' });
    await settle(60_000);
    expect(ask).not.toHaveBeenCalled();
  });
});
