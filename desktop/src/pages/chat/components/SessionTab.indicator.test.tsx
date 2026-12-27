import { describe, it, expect, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { SessionTab } from './SessionTab';
import type { OpenTab } from '../types';
import type { TaskState } from '../taskState';
import type { TabTaskState } from '../useTaskStates';

// asks the backend; its own test is ../shortTitle.test.tsx
vi.mock('../shortTitle', () => ({ useShortTitle: () => null }));

const CSS = readFileSync(join(__dirname, '..', '..', '..', 'index.css'), 'utf8');

/**
 * One chat in the strip: how the current chat, an unread one and one that waits on the
 * person are told apart (the look itself is index.css .chat-tab, keyed on these).
 */
describe('SessionTab: the current chat and the others', () => {
  const tab: OpenTab = { id: 'tab-0', title: 'A long title that no code here may cut short', agentId: 'agent-1', isNew: false };
  const show = (over: Partial<Parameters<typeof SessionTab>[0]> = {}) => {
    render(<SessionTab tab={tab} index={0} isActive={false} onSelect={vi.fn()} onClose={vi.fn()} {...over} />);
    return screen.getByRole('tab');
  };

  it('only the current chat has a box, and it is there, unseen, on the others', () => {
    expect(show({ isActive: true })).toHaveAttribute('aria-selected', 'true');
    const base = CSS.match(/\.chat-tab\s*\{([^}]*)\}/)?.[1] ?? '';
    const on = CSS.match(/\.chat-tab\[aria-selected="true"\]\s*\{([^}]*)\}/)?.[1] ?? '';
    // the border is there on every tab, so choosing one never moves the strip
    expect(base).toMatch(/border:\s*[\d.]+px solid transparent/);
    expect(on).toMatch(/border-color:/);
    expect(on).toMatch(/background:/);
    expect(on).not.toMatch(/--color-primary|(?:^|\s)(?:height|border-width|margin):/);
  });

  it('keeps the whole title: the layout cuts it, not the text', () => {
    const el = show();
    expect(el.querySelector('.chat-tab-title')!.textContent).toBe(tab.title);
    expect(el.getAttribute('title')).toContain(tab.title);
  });

  it('an unread chat is marked until it is the current one', () => {
    expect(show({ status: 'complete_unread' })).toHaveAttribute('data-unread', 'true');
    cleanup();
    expect(show({ status: 'complete_unread', isActive: true })).not.toHaveAttribute('data-unread');
  });
});

describe('SessionTab: its task state', () => {
  const tab: OpenTab = { id: 'tab-bg', title: 'Work', agentId: 'agent-1', isNew: false, sessionId: 'sess-bg' };
  const items = [{ type: 'agent' as const, id: 'a', title: 'Review the parser' }, { type: 'command' as const, id: 'b', title: 'Build' },
    { type: 'run' as const, id: 'r', title: 'Port' }];
  const task = (state: TaskState): TabTaskState => ({ tabId: 'tab-bg', sessionId: 'sess-bg', title: 'Work', state, enteredAt: 1, runs: null });
  const renderTab = (state: TaskState | null, over: { status?: 'complete_unread' | 'error'; variant?: 'hive' } = {}) =>
    render(<SessionTab tab={tab} index={0} isActive={false} onSelect={vi.fn()} onClose={vi.fn()} task={state ? task(state) : undefined} {...over} />)
      .container.querySelector<HTMLElement>('[data-task-mark]');

  it('work that goes on: a working ring with what runs on this machine, on every kind of tab', () => {
    for (const variant of [undefined, 'hive'] as const) {
      const el = renderTab({ kind: 'background', items }, { variant });
      expect(el?.dataset.taskMark).toBe('background');
      expect(el?.textContent).toBe('2');            // the Hive run is counted by the runs mark
      expect(el?.getAttribute('title')).toContain('Review the parser');
    }
  });

  it('only Hive runs go on: the ring still shows, without a number', () => {
    const el = renderTab({ kind: 'background', items: [items[2]] });
    expect(el?.dataset.taskMark).toBe('background');
    expect(el?.textContent).toBe('');
  });

  it('one sign at a time: work that goes on before "not read", which the tab still carries', () => {
    const el = renderTab({ kind: 'background', items }, { status: 'complete_unread' });
    expect(screen.queryByLabelText('Unread messages')).toBeNull();
    expect(screen.getByRole('tab')).toHaveAttribute('data-unread', 'true');
    expect(el).not.toBeNull();
  });

  it('only the task state speaks: a tab status alone draws no mark', () => {
    expect(renderTab(null, { status: 'error' })).toBeNull();
    expect(renderTab({ kind: 'finished' }, { status: 'error' })).toBeNull();
  });
});
