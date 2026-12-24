/**
 * Continue is a send of its own (turnControls.withComposerText): does it send its text and
 * nothing the person has in the composer, and leave that untouched, also when it cannot go?
 */
import { describe, it, expect, vi } from 'vitest';
import { sendMessage, withComposerText, type TurnControlDeps } from '../turnControls';

describe('withComposerText', () => {
  it('sends the given text alone; the composer is neither read nor written', async () => {
    const composer = { text: vi.fn(() => 'a draft'), attachments: vi.fn(() => [{ name: 'f' }]), clear: vi.fn(), clearText: vi.fn(), restore: vi.fn() };
    const buildContent = vi.fn(async () => []);       // nothing to send: the send gives up and would restore
    const tab = { id: 'A', sessionId: 's', localSending: false, activity: 'idle', isStreaming: false };
    const d = { composer, buildContent, agentId: () => 'agent', activeTabId: () => 'A', tabs: () => new Map([['A', tab]]),
      setLocalSending: vi.fn(), options: () => ({}) } as unknown as TurnControlDeps;
    await sendMessage(withComposerText(d, 'continue'));
    expect(buildContent).toHaveBeenCalledWith('continue', []);
    for (const f of Object.values(composer)) expect(f).not.toHaveBeenCalled();
  });
});
