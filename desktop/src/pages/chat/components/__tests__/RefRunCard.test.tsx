/**
 * RefRunCard: the big card of a dispatch an id in a reply names.
 *
 * Questions: does a listed run's card open at once and say so; does a run the poll does not
 * list, or a poll that fails, open Swarm Out instead of nothing; does a run that leaves the
 * list while its card is open only close it?
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';

const poll = vi.hoisted(() => ({ answer: { data: null as unknown, failed: false }, reload: vi.fn() }));
vi.mock('../../../../components/swarm-out/runsPoll', () => ({ useSharedRuns: () => poll.answer, reloadRuns: poll.reload }));
vi.mock('../TimedOverlay', () => ({ TimedOverlay: (p: { id: string }) => <div data-testid="overlay" data-id={p.id} /> }));

import { setOverlayCtxBridge } from '../../../../components/layout/overlayRegistry';
import { RefRunCard } from '../RefRunCard';

const SO = 'so_0123456789ab';
const listing = (...ids: string[]) => ({ data: { runs: ids.map((dispatch_id) => ({ dispatch_id })) }, failed: false });
const showSwarmOut = vi.fn();
const onShown = vi.fn();
const onClose = vi.fn();
const card = () => <RefRunCard dispatchId={SO} onShown={onShown} onClose={onClose} />;

beforeEach(() => {
  vi.clearAllMocks();
  setOverlayCtxBridge({ showSwarmOut } as unknown as Parameters<typeof setOverlayCtxBridge>[0]);
});

describe('RefRunCard', () => {
  it('opens a listed run, and only closes when the run leaves the list', () => {
    poll.answer = listing(SO);
    const { rerender } = render(card());
    expect(screen.getByTestId('overlay').dataset.id).toBe(SO);
    expect(onShown).toHaveBeenCalledTimes(1);
    poll.answer = listing();
    rerender(card());
    expect(onClose).toHaveBeenCalled();
    expect(showSwarmOut).not.toHaveBeenCalled();
  });

  it('asks once for a run the last answer does not have, then opens Swarm Out', () => {
    poll.answer = listing('so_other');
    const { rerender } = render(card());
    expect(poll.reload).toHaveBeenCalledTimes(1);
    expect(showSwarmOut).not.toHaveBeenCalled();
    poll.answer = listing('so_other');
    rerender(card());
    expect(showSwarmOut).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('opens Swarm Out at once when the runs cannot be read', () => {
    poll.answer = { data: null, failed: false };
    const { rerender } = render(card());
    expect(showSwarmOut).not.toHaveBeenCalled();
    poll.answer = { data: null, failed: true };
    rerender(card());
    expect(showSwarmOut).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('asks again after a poll that failed before the click, and gives up in the end', () => {
    vi.useFakeTimers();
    poll.answer = { ...listing('so_other'), failed: true };
    const { rerender, unmount } = render(card());
    expect(poll.reload).toHaveBeenCalledTimes(1);
    expect(showSwarmOut).not.toHaveBeenCalled();
    poll.answer = listing(SO);
    rerender(card());
    expect(screen.getByTestId('overlay')).toBeTruthy();
    expect(showSwarmOut).not.toHaveBeenCalled();
    unmount();
    poll.answer = { data: null, failed: true };
    render(card());
    vi.advanceTimersByTime(8_000);
    expect(showSwarmOut).toHaveBeenCalledTimes(1);
    vi.useRealTimers();
  });
});
