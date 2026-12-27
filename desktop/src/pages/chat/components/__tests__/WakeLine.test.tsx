/**
 * A Swarm Out wake in the chat (design "the runs this session dispatched, visible in
 * the dispatching tab" r2 §3 ③, invariant 6).
 *
 * Questions: is a user row whose metadata says origin wake shown as one system line
 * naming the runs (not a bubble with the marker text); does every run having come back
 * say so; is a message the person typed a bubble even when it starts with the marker
 * text, and is a wake from before the metadata left as it was; does a wake about a silent
 * Hive say that instead of "changed"; does a wake about a running run with no new events
 * say that, not "changed" nor "not answering". A continuation after a restart
 * (`origin: restart`): one system line in both languages, never a bubble; the same text
 * typed by the person is a bubble.
 */
import { describe, it, expect, beforeAll } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MessageBubble } from '../MessageBubble';
import type { Message } from '../../../../types';
import en from '../../../../i18n/locales/en.json';
import zh from '../../../../i18n/locales/zh.json';

const MARKER = '[Swarm Out auto-continue] Runs you dispatched need you (listed above).';
const user = (text: string, metadata?: Message['metadata']): Message => ({
  id: 'm1', role: 'user', content: [{ type: 'text', text }], timestamp: '2026-11-24T06:00:00Z',
  ...(metadata ? { metadata } : {}),
} as Message);

// the user bubble watches its width (jsdom has no ResizeObserver)
beforeAll(() => {
  globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;
});

describe('a continuation after a restart', () => {
  const TEXT = '[SwarmAI restarted] SwarmAI restarted while you were working. Continue that work.';

  it('is one system line, not a message the person typed', () => {
    render(<MessageBubble message={user(TEXT, { client_id: 'restart-continue-1', origin: 'restart', restart: { kind: 'turn' } })} />);
    const line = screen.getByTestId('restart-line');
    expect(line.textContent).toContain('Continued after a restart');
    expect(line.getAttribute('title')).toBe(TEXT);
    expect(screen.queryByText(TEXT)).toBeNull();
    expect(screen.queryByTestId('wake-line')).toBeNull();
  });

  it('has its words in both languages', () => {
    expect(en.chat.restartContinued).toBe('Continued after a restart');
    expect(zh.chat.restartContinued).toMatch(/重启/);
    expect(zh.ui.ChatErrorMessage.restarted).toMatch(/重启/);
    expect(zh.ui.ChatErrorMessage.restartedMessage).toMatch(/重启/);
  });

  it("the person's own message with that text stays a bubble", () => {
    render(<MessageBubble message={user(TEXT, { client_id: 'local-1' })} />);
    expect(screen.queryByTestId('restart-line')).toBeNull();
    expect(screen.getByText(TEXT)).toBeTruthy();
  });
});

describe('a wake row', () => {
  it('is a system line naming the runs, not a bubble with the marker', () => {
    render(<MessageBubble message={user(MARKER, { client_id: 'swarm-out-wake-x', origin: 'wake',
      wake: { kind: 'runs', dispatches: [{ id: 'so_1', title: 'H7 Fix login', stage: 'awaiting' }] } })} />);
    const line = screen.getByTestId('wake-line');
    expect(line.textContent).toContain('「H7 Fix login」');
    expect(line.textContent).toContain('came back');
    expect(line.getAttribute('title')).toBe(MARKER);      // what the agent read, on hover
    expect(screen.queryByText(MARKER)).toBeNull();
  });

  it('a run that did not come back is said to have changed', () => {
    render(<MessageBubble message={user(MARKER, { origin: 'wake',
      wake: { kind: 'mixed', dispatches: [{ id: 'so_1', title: 'A', stage: 'awaiting' }, { id: 'so_2', title: 'B', stage: 'stopped' }] } })} />);
    const line = screen.getByTestId('wake-line');
    expect(line.textContent).toContain('「A」');
    expect(line.textContent).toContain('「B」');
    expect(line.textContent).toContain('changed');
  });

  it('a wake because the Hive is silent says so, not that the run changed', () => {
    render(<MessageBubble message={user(MARKER, { origin: 'wake',
      wake: { kind: 'hive_silent', dispatches: [{ id: 'so_1', title: 'A', stage: 'running' }] } })} />);
    const line = screen.getByTestId('wake-line');
    expect(line.textContent).toContain('「A」');
    expect(line.textContent).toContain('not answering');
    expect(line.textContent).not.toContain('changed');
    expect(line.getAttribute('data-kind')).toBe('hive_silent');
  });

  it("Swarm's own Needs You item and a job's work say what they are, in both languages", () => {
    const own = (kind: string, title: string) => user('[Needs You] …', { origin: 'wake',
      wake: { kind, dispatches: [{ id: '', title, stage: null }] } });
    const { unmount } = render(<MessageBubble message={own('needs_you', 'A health check fails')} />);
    expect(screen.getByTestId('wake-line').textContent).toContain('its own item from Needs You: 「A health check fails」');
    unmount();
    render(<MessageBubble message={own('job', 'nightly sweep')} />);
    expect(screen.getByTestId('wake-line').textContent).toContain('The scheduled job 「nightly sweep」 handed over work');
    expect(zh.sessionRuns.wakeNeedsYou).toContain('{{names}}');
    expect(zh.sessionRuns.wakeJob).toContain('{{names}}');
  });

  it('one still in the queue is the same line and says that it waits', () => {
    const row = user('[Needs You] …', { origin: 'wake', wake: { kind: 'needs_you', dispatches: [{ id: '', title: 'A', stage: null }] } });
    const { unmount } = render(<MessageBubble message={{ ...row, isQueued: true }} />);
    expect(screen.getByTestId('wake-line').textContent).toContain('「A」· waits for this turn to end');
    unmount();
    render(<MessageBubble message={row} />);
    expect(screen.getByTestId('wake-line').textContent).not.toContain('waits');
  });

  it('a wake because a running run had no new events says so', () => {
    render(<MessageBubble message={user(MARKER, { origin: 'wake',
      wake: { kind: 'run_quiet', dispatches: [{ id: 'so_1', title: 'A', stage: 'running' }] } })} />);
    const line = screen.getByTestId('wake-line');
    expect(line.textContent).toContain('「A」');
    expect(line.textContent).toContain('no new events');
    expect(line.textContent).not.toContain('changed');
    expect(line.textContent).not.toContain('not answering');
    expect(line.getAttribute('data-kind')).toBe('run_quiet');
  });

  it("a person's message with the marker text stays a bubble", () => {
    render(<MessageBubble message={user(MARKER, { client_id: 'c1' })} />);
    expect(screen.queryByTestId('wake-line')).toBeNull();
    expect(screen.getByText(MARKER)).toBeTruthy();
  });

  it('a row of another origin is not a wake', () => {
    render(<MessageBubble message={user('hello', { origin: 'host' })} />);
    expect(screen.queryByTestId('wake-line')).toBeNull();
  });
});
