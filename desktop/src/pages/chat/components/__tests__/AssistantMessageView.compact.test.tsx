/**
 * The Compact button under the last answer: it says "Compacted!" only when the backend
 * compacted; when it answers that it did not, the button is itself again and why is said.
 */
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import i18n from '../../../../i18n';
import type { Message } from '../../../../types';
import { MessageBubble } from '../MessageBubble';

const compact = vi.hoisted(() => vi.fn());
vi.mock('../../../../services/chat', () => ({ chatService: { compactSession: compact } }));
vi.mock('../../../../contexts/ToastContext', () => ({ useToast: () => ({ addToast: vi.fn() }) }));
vi.mock('../../../../contexts/HealthContext', () => ({ useHealth: () => ({ triggerHealthCheck: vi.fn() }) }));

const message: Message = { id: 'm1', role: 'assistant', timestamp: '2026-12-01T10:00:00Z', content: [{ type: 'text', text: 'Done.' }] };
const press = async () => {
  render(<MessageBubble message={message} isLastAssistant isStreaming={false} sessionId="s1" onContinue={vi.fn()}
    contextWarning={{ level: 'warn', pct: 80 } as never} />);
  const button = screen.getByRole('button', { name: 'Compact Context' });
  await act(async () => { fireEvent.click(button); });
  return { button, note: screen.getByTestId('message-action-note') };
};

beforeAll(async () => { await i18n.changeLanguage('en'); });
beforeEach(() => { compact.mockReset(); });
afterEach(cleanup);

describe('Compact', () => {
  it('says so when the session was compacted', async () => {
    compact.mockResolvedValue({ status: 'compacted', message: 'ok' });
    const { button, note } = await press();
    expect(button.textContent).toContain('Compacted!');
    expect(note.getAttribute('role')).toBe('status');
  });

  it('never says so when nothing was compacted', async () => {
    compact.mockResolvedValue({ status: 'not_found', message: 'No active subprocess' });
    const { button, note } = await press();
    expect(button.textContent).not.toContain('Compacted!');
    expect((button as HTMLButtonElement).disabled).toBe(false);
    expect(note.getAttribute('role')).toBe('alert');
    expect(note.textContent).toContain('Not compacted.');
  });
});
