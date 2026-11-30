/**
 * A plan card that fails to load or render is its own failure (design
 * docs/design/2026-11-30-plan-dag-in-chat.md §4.10, V13): the rest of the turn stays, and
 * nothing of the error shows inside the chat (AssistantMessageView wraps the lazy card
 * in an ErrorBoundary whose fallback is nothing), as for the Swarm Run card.
 */
import { describe, it, expect, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { AssistantMessageView } from '../AssistantMessageView';
import { ToastProvider } from '../../../../contexts/ToastContext';
import type { Message, ContentBlock } from '../../../../types';

vi.mock('react-i18next', () => ({
  initReactI18next: { type: '3rdParty', init: () => {} },
  useTranslation: () => ({ t: (k: string, o?: { defaultValue?: string }) => String(o?.defaultValue ?? k) }),
}));
vi.mock('../../../../contexts/HealthContext', () => ({
  useHealth: () => ({ health: { status: 'connected', lastCheckedAt: null, consecutiveFailures: 0 }, triggerHealthCheck: vi.fn() }),
}));
vi.mock('../PlanCard', () => ({
  PlanCard: () => { throw new Error('the plan card broke'); },
}));

describe('a plan card that fails', () => {
  it('leaves the rest of the turn and shows no error', async () => {
    const logged = vi.spyOn(console, 'error').mockImplementation(() => {});
    const content = [
      { type: 'tool_use', id: 'b1', name: 'Bash', summary: 'Running: swarm_out dispatch-many', category: 'bash' },
      { type: 'tool_result', toolUseId: 'b1', content: 'ok', isError: false, truncated: false },
      { type: 'swarm_out_plan', cardId: 'pc_5d1e0a9c3b72', planId: 'pl_0123abcd', title: 'r6', did: 'sent', compact: false,
        sent: [{ wp: 'W1', dispatchId: 'so_000000000001', attempt: 1 }], notSent: [], dirty: [], at: '2026-11-30T15:20:04+08:00' },
      { type: 'text', text: 'Both went out; I follow them here.' },
    ] as unknown as ContentBlock[];
    const message: Message = { id: 'm1', role: 'assistant', content, timestamp: '2026-11-30T15:20:05+08:00', isError: false };
    const { container } = render(<ToastProvider><AssistantMessageView message={message} isStreaming={false} isLastAssistant sessionId="s1" /></ToastProvider>);
    await waitFor(() => expect(screen.getByText('Both went out; I follow them here.')).toBeTruthy());
    await waitFor(() => expect(logged).toHaveBeenCalled());
    expect(screen.queryByTestId('plan-card')).toBeNull();
    const zone = container.querySelector('[data-zone="dispatch"]');
    expect(zone).toBeTruthy();
    expect((zone!.textContent || '').trim()).toBe('');
    expect(document.body.textContent).not.toContain('the plan card broke');
    expect(screen.queryAllByRole('alert')).toHaveLength(0);
  });
});
