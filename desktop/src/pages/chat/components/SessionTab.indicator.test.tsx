import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { SessionTab } from './SessionTab';
import type { OpenTab } from '../types';
import type { TaskState } from '../taskState';
import type { TabTaskState } from '../useTaskStates';

const CSS = readFileSync(join(__dirname, '..', '..', '..', 'index.css'), 'utf8');

/**
 * Render tests for SessionTab active-state styling (2026-10-24 piano keys).
 *
 * - Inactive: a key in the shared Nav key material (.session-tab), muted text.
 * - Active: .session-tab--active — the chat body colour, a 2px accent rule on top
 *   (inset shadow in --color-primary), full-strength text, and a foot that joins
 *   the chat below (checked against index.css).
 * - Both states carry a 1px border and the same 30px height, so selecting a tab
 *   never shifts the strip (GUI12).
 */
describe('SessionTab active-state styling', () => {
  const mockTab: OpenTab = {
    id: 'tab-0',
    title: 'Test Tab',
    agentId: 'agent-1',
    isNew: false,
  };

  const renderTab = (isActive: boolean) =>
    render(
      <SessionTab
        tab={mockTab}
        index={0}
        isActive={isActive}
        onSelect={vi.fn()}
        onClose={vi.fn()}
      />
    );

  it('active tab carries the joined-key class and full-strength text', () => {
    renderTab(true);
    const c = screen.getByRole('tab').className;
    expect(c).toContain('session-tab--active');
    expect(c).toContain('text-[var(--color-text)]');
  });

  it('inactive tab is a plain key, muted, without the active class', () => {
    renderTab(false);
    const c = screen.getByRole('tab').className;
    expect(c).toContain('session-tab');
    expect(c).not.toContain('session-tab--active');
    expect(c).toContain('text-[var(--color-text-muted)]');
  });

  it('the CSS gives the active tab the accent rule and the chat body colour', () => {
    const block = CSS.match(/\.session-tab--active\s*\{([^}]*)\}/)?.[1] ?? '';
    expect(block).toMatch(/background:\s*var\(--color-bg\)/);
    expect(block).toMatch(/inset 0 2px 0 var\(--color-primary\)/);
    // the foot reaches the strip's bottom edge: padding-box bottom + 1px border + 5px
    expect(CSS).toMatch(/\.session-tab--active::before\s*\{[^}]*top:\s*100%[^}]*height:\s*6px/);
    // inactive tabs use the shared key material
    expect(CSS).toMatch(/\.session-tab\s*\{[^}]*background:\s*var\(--nav-key-face\)/);
  });

  it('both states have the same border and height (no shift on select)', () => {
    const { unmount } = renderTab(true);
    const a = screen.getByRole('tab').className.split(/\s+/);
    unmount();
    renderTab(false);
    const b = screen.getByRole('tab').className.split(/\s+/);
    for (const cls of ['border', 'h-[30px]']) {
      expect(a).toContain(cls);
      expect(b).toContain(cls);
    }
  });
});

describe('SessionTab: its task state', () => {
  const tab: OpenTab = { id: 'tab-bg', title: 'Work', agentId: 'agent-1', isNew: false, sessionId: 'sess-bg' };
  const items = [{ type: 'agent' as const, id: 'a', title: 'Review the parser' }, { type: 'command' as const, id: 'b', title: 'Build' },
    { type: 'run' as const, id: 'r', title: 'Port' }];
  const task = (state: TaskState): TabTaskState => ({ tabId: 'tab-bg', sessionId: 'sess-bg', title: 'Work', state, enteredAt: 1, runs: null });
  const renderTab = (state: TaskState | null, over: { status?: 'complete_unread' | 'error'; variant?: 'swarm-out' | 'hive' } = {}) =>
    render(<SessionTab tab={tab} index={0} isActive={false} onSelect={vi.fn()} onClose={vi.fn()} task={state ? task(state) : undefined} {...over} />)
      .container.querySelector<HTMLElement>('[data-task-mark]');

  it('work that goes on: a working ring with what runs on this machine, on every kind of tab', () => {
    for (const variant of [undefined, 'swarm-out', 'hive'] as const) {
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

  it('the unread mark stays, next to the state', () => {
    const el = renderTab({ kind: 'background', items }, { status: 'complete_unread' });
    expect(screen.getByLabelText('Unread messages')).toBeTruthy();
    expect(el).not.toBeNull();
  });

  it('only the task state speaks: a tab status alone draws no mark', () => {
    expect(renderTab(null, { status: 'error' })).toBeNull();
    expect(renderTab({ kind: 'finished' }, { status: 'error' })).toBeNull();
  });
});
