/**
 * What an answer leaves undone (its ```left block), as the answer shows and copies it.
 *
 * Questions: is it a titled plain-text list, never the raw block, not clickable, on an
 * earlier answer (its own bubble, or before a later turn in the same one) and while agents
 * still run too; is it held back while the answer streams; are at most 5 lines shown, a
 * long one cut by the layout with the whole in its tooltip, the rest counted and still there
 * for a screen reader; does Copy take every line whole and the next steps not at all.
 */
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import i18n from '../../../../i18n';
import type { ContentBlock, Message } from '../../../../types';
import { MessageBubble } from '../MessageBubble';

const copied = vi.hoisted(() => vi.fn());
vi.mock('../../../../utils/clipboard', () => ({ copyToClipboard: copied }));
vi.mock('../../../../services/chat', () => ({ chatService: { compactSession: vi.fn() } }));
vi.mock('../../../../contexts/ToastContext', () => ({ useToast: () => ({ addToast: vi.fn() }) }));
vi.mock('../../../../contexts/HealthContext', () => ({ useHealth: () => ({ triggerHealthCheck: vi.fn() }) }));

const show = (text: string | unknown[], over: { isLastAssistant?: boolean; isStreaming?: boolean; waitingOnAgents?: boolean } = {}) => {
  const message: Message = { id: 'm1', role: 'assistant', timestamp: '2026-12-01T10:00:00Z',
    content: (typeof text === 'string' ? [{ type: 'text', text }] : text) as ContentBlock[] };
  return render(<MessageBubble message={message} isLastAssistant isStreaming={false} sessionId="s1" onContinue={vi.fn()} {...over} />);
};
const ENDING = '```left\nPush the **branch**: waits for you\nThe nightly run: waits for CI\n```';
const lines = () => within(screen.getByTestId('left-list')).getAllByRole('listitem');

beforeAll(async () => { await i18n.changeLanguage('en'); });
beforeEach(() => { copied.mockClear(); });
afterEach(async () => { cleanup(); await i18n.changeLanguage('en'); });

describe('what an answer leaves undone', () => {
  it('a titled plain-text list in place of the block, nothing to click', () => {
    const { container } = show(`Ported.\n\n${ENDING}\n\n\`\`\`next-steps\nPush the parser\n\`\`\``);
    const list = screen.getByRole('group', { name: 'Still open' });
    expect(lines().map((l) => l.textContent)).toEqual(['Push the **branch** waits for you', 'The nightly run waits for CI']);
    // what waits is said quieter than what is not done
    expect(within(list).getByText('waits for CI').className).toContain('--color-text-muted');
    expect(within(list).queryAllByRole('button')).toEqual([]);
    expect(within(list).queryAllByRole('link')).toEqual([]);
    expect(container.textContent).not.toContain('```');
    expect(container.querySelector('pre')).toBeNull();
    expect(list.compareDocumentPosition(screen.getByTestId('next-steps')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('at the turn\'s end: after what was done, before the next steps', () => {
    const file = { path: 'a.py', absolutePath: '/r/a.py', repo: 'r', status: 'modified', added: 1, deleted: 0, binary: false, diffable: true, gitRoot: '/r', start: 'a', end: 'b' };
    show([{ type: 'text', text: `Ported.\n\n${ENDING}\n\n\`\`\`next-steps\nPush the parser\n\`\`\`` },
      { type: 'turn_changes', files: [file] }, { type: 'turn_outcome', ended: 'completed' }]);
    const order = ['output-card', 'left-list', 'next-steps'].map((id) => screen.getByTestId(id));
    for (let i = 1; i < order.length; i += 1) {
      expect(order[i - 1].compareDocumentPosition(order[i]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    }
    expect(screen.getAllByTestId('left-list')).toHaveLength(1);
  });

  it('stays on an earlier answer, and while background agents still run', () => {
    show(`Ported.\n\n${ENDING}`, { isLastAssistant: false });
    expect(lines()).toHaveLength(2);
    cleanup();
    show(`Ported.\n\n${ENDING}`, { waitingOnAgents: true });
    expect(lines()).toHaveLength(2);
  });

  it('stays when a later turn answers in the same bubble, where its text went, and Copy takes both', () => {
    const end = { type: 'turn_outcome', ended: 'completed' };
    const { container } = show([{ type: 'text', text: `Ported.\n\n${ENDING}` }, end, { type: 'text', text: 'The agent is back.' }, end]);
    expect(lines()).toHaveLength(2);
    expect(container.textContent).not.toContain('```');
    expect(container.querySelector('pre')).toBeNull();
    fireEvent.click(screen.getByTitle('Copy message'));
    expect(copied).toHaveBeenCalledWith('Ported.\n\nStill open\n- Push the **branch**: waits for you\n- The nightly run: waits for CI\n\nThe agent is back.');
  });

  it('held back while the answer streams', () => {
    const { container } = show(`Ported.\n\n${ENDING}`, { isStreaming: true });
    expect(screen.queryByTestId('left-list')).toBeNull();
    expect(container.textContent).not.toContain('waits for you');
  });

  it('five lines at most, a long one cut, the rest counted; nothing at all without the block', () => {
    const long = `Port ${'x'.repeat(200)}`;
    show(`Ported.\n\`\`\`left\n${long}\nb\nc\nd\ne\nf\ng\n\`\`\``);
    expect(lines().map((l) => l.classList.contains('sr-only'))).toEqual([false, false, false, false, false, true, true]);
    expect(lines()[0].title).toBe(long);
    expect(lines()[0].querySelector('.line-clamp-3')?.textContent).toBe(long);
    expect(screen.getByTestId('left-more').textContent).toBe('2 more');
    expect(screen.getByTestId('left-more').title).toBe('f\ng');
    cleanup();
    show('Ported.');
    expect(screen.queryByTestId('left-list')).toBeNull();
  });

  it('Copy takes the answer and every line whole, not the next steps', () => {
    const long = `Port ${'x'.repeat(200)}`;
    show(`Ported.\n\n\`\`\`left\n${long}\nb\nc\nd\ne\nf\n\`\`\`\n\n\`\`\`next-steps\nPush the parser\n\`\`\``);
    fireEvent.click(screen.getByTitle('Copy message'));
    expect(copied).toHaveBeenCalledWith(`Ported.\n\nStill open\n- ${long}\n- b\n- c\n- d\n- e\n- f`);
    cleanup();
    show(ENDING);                    // an answer that is only the list
    expect(lines()).toHaveLength(2);
    fireEvent.click(screen.getByTitle('Copy message'));
    expect(copied).toHaveBeenLastCalledWith('Still open\n- Push the **branch**: waits for you\n- The nightly run: waits for CI');
    cleanup();
    show([{ type: 'text', text: 'Ported the parser.' }, { type: 'tool_use', id: 'a', name: 'Bash', summary: 'Running: ls' }, { type: 'text', text: '```left\nPush it\n```' }]);
    fireEvent.click(screen.getByTitle('Copy message'));
    expect(copied).toHaveBeenLastCalledWith('Ported the parser.\n\nStill open\n- Push it');
    cleanup();                       // no answer after the last call: all of the text, still no raw block
    const end = { type: 'turn_outcome', ended: 'completed' };
    show([{ type: 'text', text: 'Ported.\n```left\nPush it\n```\n```next-steps\nPush the parser\n```' }, end, { type: 'text', text: 'Checking.' },
      { type: 'tool_use', id: 'a', name: 'Bash', summary: 'Running: ls' }, end]);
    fireEvent.click(screen.getByTitle('Copy message'));
    expect(copied).toHaveBeenLastCalledWith('Ported.\n\nStill open\n- Push it\n\nChecking.');
  });

  it('in Chinese', async () => {
    await i18n.changeLanguage('zh');
    show('做完了解析器。\n\n```left\n推送分支：等你\n```');
    expect(screen.getByRole('group', { name: '待跟进' })).toBeTruthy();
  });
});
