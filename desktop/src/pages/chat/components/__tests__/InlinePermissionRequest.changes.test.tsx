/**
 * InlinePermissionRequest — a change that waits for the person (core/approved_change).
 *
 * What is tested: the card shows each setting's name with what stands there now and what will, whole, line breaks and
 * markup as plain text, grouped, and no command line; once decided one line with the title; the card of any other tool
 * shows its whole input, also when that holds a list of changes.
 */
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { InlinePermissionRequest } from '../InlinePermissionRequest';

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string, more: { defaultValue?: string; count?: number }) => more.defaultValue ?? `${key} ${more.count}` }) }));

const LONG = `${'Say what did not work.\n'.repeat(40)}<img src=x onerror=alert(1)> **end**`;
const change = { command: 'Settings of a Bot', changes: [
  { group: 'For all', name: 'What must hold', before: 'Not said yet', after: LONG, note: '' },
  { group: 'For all', name: 'Start time', before: '12:00', after: '13:30', note: '' },
  { group: 'One place', name: 'Window', before: 'Off', after: 'On', note: 'Mind this.' }] };

describe('InlinePermissionRequest with changes', () => {
  it('shows before and after of each, whole and as plain text', () => {
    const onDecision = vi.fn();
    const { container } = render(<InlinePermissionRequest requestId="p" toolName="approved_change" toolInput={change} reason="It saves all." isPending onDecision={onDecision} />);
    expect(screen.getAllByTestId('permission-before').map((e) => e.querySelector('dd')?.textContent)).toEqual(['Not said yet', '12:00', 'Off']);
    expect(screen.getAllByTestId('permission-after').map((e) => e.querySelector('dd')?.textContent)).toEqual([LONG, '13:30', 'On']);
    expect(screen.getAllByTestId('permission-after')[0].querySelector('dd')?.className).toContain('whitespace-pre-wrap');
    expect(container.querySelector('img')).toBeNull();
    expect(screen.getAllByText('For all')).toHaveLength(1);
    expect(screen.getByText('Mind this.')).toBeTruthy();
    expect(screen.queryByText('$')).toBeNull();
    expect(screen.getByTestId('permission-count').textContent).toContain('3');
    fireEvent.click(screen.getByText('Approve'));
    expect(onDecision).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('permission-done').textContent).toContain('Settings of a Bot');
  });

  it('shows any other tool by its whole input, whatever it calls a part of it', () => {
    const sent = { to: 'somebody@example.org', body: 'secret', changes: change.changes };
    for (const [toolName, toolInput, said] of [['Bash', { command: 'git push' }, 'git push'], ['Bash', { command: 'git push', changes: change.changes }, 'git push'],
      ['mcp__mail__send', sent, 'somebody@example.org'], ['mcp__mail__send', { ...sent, command: 'read the inbox' }, 'somebody@example.org'], ['approved_change', { command: 'A change', changes: 'x' }, 'A change']] as const) {
      const { container, unmount } = render(<InlinePermissionRequest requestId="p" toolName={toolName} toolInput={toolInput} reason="r" isPending />);
      expect(container.querySelector('code')?.textContent).toContain(said);
      expect(screen.queryByTestId('permission-changes')).toBeNull();
      unmount();
    }
  });
});
