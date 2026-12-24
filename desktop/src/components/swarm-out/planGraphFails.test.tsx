/**
 * The plan's drawing loads on its own (lazy, design docs/design/2026-11-30-plan-dag-in-chat.md
 * §4.10): when it fails to load or render, the Swarm Run card's plan keeps its head and
 * verdict, and a folded run-board group keeps its head; nothing of the error shows.
 */
import { beforeAll, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import i18n from '../../i18n';
import type { DispatchPlanView } from '../../services/swarmOut';
import { PlanView } from './PlanView';
import { RunGroupView } from './RunGroup';

vi.mock('./PlanGraph', () => ({ PlanGraph: () => { throw new Error('the drawing broke'); } }));

beforeAll(async () => { await i18n.changeLanguage('en'); });

const plan: DispatchPlanView = {
  kind: 'plan', plan: 'pl_0123abcd', title: 'Trust boundary r6', owner: 's1', done: false, ready: ['W1'], notes: [], text: '',
  layers: [['W1']], longest: { chain: [], seconds: 60 },
  packages: [{ wp: 'W1', title: 'parser', after: [], layer: 0, dispatches: 0, sent: false, state: 'ready', seconds: null }],
};

describe('a plan drawing that fails', () => {
  it('leaves the Swarm Run card’s plan head and verdict', async () => {
    const logged = vi.spyOn(console, 'error').mockImplementation(() => {});
    logged.mockClear();
    render(<PlanView plan={plan} runs={[]} onOpenRun={() => undefined} />);
    await waitFor(() => expect(logged).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.getByTestId('so-plan-verdict').textContent).toBe('Ready to dispatch: W1');
    expect(document.body.textContent).not.toContain('the drawing broke');
  });

  it('leaves a folded group and its head', async () => {
    const logged = vi.spyOn(console, 'error').mockImplementation(() => {});
    logged.mockClear();
    window.localStorage.setItem('so-group-folded', JSON.stringify(['plan:pl_0123abcd']));
    render(<RunGroupView runs={[]} now={Date.now()} renderCard={() => null} onOpenRun={() => undefined}
      group={{ key: 'plan:pl_0123abcd', kind: 'plan', id: 'pl_0123abcd', plan, items: [], you: false, done: 0, total: 1, dropped: 0, changedAt: 0 }} />);
    expect(screen.getByTestId('so-group-layers')).toBeTruthy();       // folded: the drawing is asked for
    await waitFor(() => expect(logged).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.getByTestId('so-group').dataset.folded).toBe('true');
    expect(screen.getByRole('heading', { name: 'Trust boundary r6' })).toBeTruthy();
    expect(document.body.textContent).not.toContain('the drawing broke');
  });
});
