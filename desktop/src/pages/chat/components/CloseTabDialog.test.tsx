/** The close dialog: what each kind of work becomes, and the one action allowed. */
import { describe, it, expect, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { CloseTabDialog, type CloseAsk } from './CloseTabDialog';

const work = { streaming: true, agents: ['review X'], runs: [{ dispatchId: 'so_1', title: 'fix the build' }], leadRuns: [], runsUnknown: false };

function show(ask: CloseAsk) {
  const cb = { onConfirm: vi.fn(), onOpenSwarmOut: vi.fn(), onCancel: vi.fn() };
  render(<CloseTabDialog ask={ask} busy={false} {...cb} />);
  return cb;
}

describe('CloseTabDialog', () => {
  it('a delete names the session and offers hand-over-then-delete', () => {
    const cb = show({ action: 'delete', tabId: '', tabTitle: 'Old work', sessionId: 's1', work, verdict: { kind: 'handover', to: 's2' } });
    expect(screen.getByText('Old work still has runs out')).toBeTruthy();
    expect(screen.getByTestId('close-tab-runs').textContent).toContain('Before the delete');
    fireEvent.click(screen.getByRole('button', { name: 'Hand to Swarm Out and delete' }));
    expect(cb.onConfirm).toHaveBeenCalled();
  });

  it('a delete the backend refused for runs it cannot list says so, without a delete button', () => {
    show({ action: 'delete', tabId: '', tabTitle: 'Old work', sessionId: 's1', work: { ...work, runs: [], runsUnknown: true },
      verdict: { kind: 'block', reason: 'refused' }, failed: 'left' });
    expect(screen.getByTestId('close-tab-refused').textContent).toContain('cannot be listed');
    expect(screen.queryByTestId('close-tab-failed')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Delete' })).toBeNull();
  });

  it('a refused delete says it cannot be deleted, with the way to Swarm Out', () => {
    show({ action: 'delete', tabId: '', tabTitle: 'Old work', sessionId: 's1', work, verdict: { kind: 'block', reason: 'no_heir' } });
    expect(screen.getByText('Old work cannot be deleted yet')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Delete' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Open Swarm Out' })).toBeTruthy();
  });

  it('a hand-over names the tab, the runs and the other work, with the hand-over action', () => {
    const cb = show({ action: 'close', tabId: 't1', tabTitle: 'Release fixes', sessionId: 's1', work, verdict: { kind: 'handover', to: 's2' } });
    expect(screen.getByText('Release fixes is still working')).toBeTruthy();
    expect(screen.getByTestId('close-tab-runs').textContent).toContain('fix the build');
    expect(screen.getByTestId('close-tab-streaming')).toBeTruthy();
    expect(screen.getByTestId('close-tab-agents').textContent).toContain('review X');
    fireEvent.click(screen.getByRole('button', { name: 'Hand to Swarm Out and close' }));
    expect(cb.onConfirm).toHaveBeenCalled();
  });

  it('a refused close offers no close, only the way to Swarm Out, and lists every run', () => {
    const cb = show({ action: 'close', tabId: 't1', tabTitle: 'Pipeline', sessionId: 's1',
      work: { ...work, leadRuns: [{ dispatchId: 'so_2', title: 'part W1' }, { dispatchId: 'so_3', title: '' }] },
      verdict: { kind: 'block', reason: 'lead' } });
    expect(screen.getByTestId('close-tab-lead').textContent).toContain('part W1');
    expect(screen.getByTestId('close-tab-lead').textContent).toContain('Untitled');
    expect(screen.getByTestId('close-tab-runs').textContent).toContain('fix the build');
    expect(screen.queryByRole('button', { name: 'Close anyway' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Hand to Swarm Out and close' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Open Swarm Out' }));
    expect(cb.onOpenSwarmOut).toHaveBeenCalled();
    expect(cb.onConfirm).not.toHaveBeenCalled();
  });

  it('a hand-over that did not end the matter says so', () => {
    show({ action: 'close', tabId: 't1', tabTitle: '', sessionId: 's1', work, verdict: { kind: 'handover', to: 's2' }, failed: 'left' });
    expect(screen.getByTestId('close-tab-failed').textContent).toContain('could not be handed');
    expect(screen.getByText('This tab is still working')).toBeTruthy();
  });
});
