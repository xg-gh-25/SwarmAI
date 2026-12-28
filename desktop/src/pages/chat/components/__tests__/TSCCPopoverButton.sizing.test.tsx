/**
 * Regression tests for TSCC popover sizing at the edges of the viewport.
 *
 * The panel is as wide as the "safe region" (the space left after the left-nav and the tab
 * bar) allows, up to 880px, and never higher than that region, so it can never overlap the
 * chrome. Two failure modes have to stay distinguished:
 *
 * - A DEGENERATE viewport (innerWidth ~0 during Tauri boot frames) reports
 *   nothing real, so the last good box must be kept rather than thrashing the
 *   panel closed.
 * - A REAL viewport that is too small must CLEAR the box. An early return there
 *   retains the previous, larger box, which then overlaps the left-nav and tab
 *   bar — contradicting the no-overlap guarantee.
 *
 * Testing methodology: React Testing Library, driving window.innerWidth/Height
 * and dispatching resize, with the tscc service layer mocked so the panel body
 * issues no requests.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, act } from '@testing-library/react';
import { TSCCPopoverButton } from '../TSCCPopoverButton';
import type { SystemPromptMetadata } from '../../../../types';

vi.mock('../../../../services/tscc', () => ({
  getSystemPromptMetadata: () => new Promise(() => {}),
  getRecallSnapshot: () => new Promise(() => {}),
  getSecurityScan: () => new Promise(() => {}),
}));

const metadata: SystemPromptMetadata = {
  parts: [{ id: 'swarmai', group: 'works', nameKey: 'swarmai', file: 'SWARMAI.md', tokens: 100, text: '', missing: false, facts: {} }],
  totalTokens: 100,
  window: 1_000_000,
  degraded: '',
};

const originalW = window.innerWidth;
const originalH = window.innerHeight;

function setViewport(w: number, h: number) {
  Object.defineProperty(window, 'innerWidth', { value: w, configurable: true, writable: true });
  Object.defineProperty(window, 'innerHeight', { value: h, configurable: true, writable: true });
}

/** jsdom returns an all-zero rect from getBoundingClientRect, which would put
 *  the anchor at the far window edge and make the safe region negative for any
 *  viewport. Report a plausible button position instead: bottom-right of the
 *  current viewport, where the composer's TSCC button actually sits. */
const originalRect = Element.prototype.getBoundingClientRect;
function stubButtonRect() {
  Element.prototype.getBoundingClientRect = function (): DOMRect {
    const right = window.innerWidth - 20;
    const top = window.innerHeight - 60;
    return {
      x: right - 32, y: top, width: 32, height: 32,
      top, right, bottom: top + 32, left: right - 32,
      toJSON: () => ({}),
    } as DOMRect;
  };
}

const panel = () => screen.queryByRole('dialog', { name: 'What Swarm sees in this chat' });

beforeEach(() => {
  setViewport(1600, 1000);
  stubButtonRect();
});
afterEach(() => {
  setViewport(originalW, originalH);
  Element.prototype.getBoundingClientRect = originalRect;
});

describe('TSCC popover sizing', () => {
  it('opens sized within the safe region', () => {
    render(<TSCCPopoverButton sessionId="s1" metadata={metadata} />);
    fireEvent.click(screen.getByLabelText('What Swarm sees in this chat'));

    const el = panel();
    expect(el).toBeInTheDocument();
    // no wider than it is meant to be, and no higher than the space under the tab bar
    expect(el!.style.width).toBe('880px');
    expect(parseInt(el!.style.bottom, 10) + parseInt(el!.style.maxHeight, 10)).toBe(1000 - 74 - 12);
  });

  it('takes the space beside the left nav when there is less than its width', () => {
    setViewport(900, 640);
    render(<TSCCPopoverButton sessionId="s1" metadata={metadata} />);
    fireEvent.click(screen.getByLabelText('What Swarm sees in this chat'));
    const el = panel()!;
    expect(900 - parseInt(el.style.right, 10) - parseInt(el.style.width, 10)).toBe(160 + 12);
  });

  it('follows its button when the Canvas beside the chat moves it, without a window resize', () => {
    let changed = () => {};
    const seen: Element[] = [];
    vi.stubGlobal('ResizeObserver', class { constructor(f: () => void) { changed = f; } observe(e: Element) { seen.push(e); } unobserve() {} disconnect() {} });
    render(<TSCCPopoverButton sessionId="s1" metadata={metadata} />);
    fireEvent.click(screen.getByLabelText('What Swarm sees in this chat'));
    expect(seen).toContain(document.body);
    Element.prototype.getBoundingClientRect = () => ({ x: 468, y: 940, left: 468, top: 940, right: 500, bottom: 972, width: 32, height: 32, toJSON: () => ({}) }) as DOMRect;
    act(() => changed());
    expect(panel()!.style.right).toBe('1100px');
    expect(panel()!.style.width).toBe(`${500 - 172}px`);
    vi.unstubAllGlobals();
  });

  it('closes instead of keeping an oversized box when the window gets too small', () => {
    render(<TSCCPopoverButton sessionId="s1" metadata={metadata} />);
    fireEvent.click(screen.getByLabelText('What Swarm sees in this chat'));
    const before = parseInt(panel()!.style.width, 10);
    expect(before).toBeGreaterThan(120);

    // A real, tiny window: the safe region can no longer hold a usable panel.
    act(() => {
      setViewport(200, 180);
      window.dispatchEvent(new Event('resize'));
    });

    expect(panel()).not.toBeInTheDocument();
  });

  it('keeps the last good box through a degenerate boot-frame viewport', () => {
    render(<TSCCPopoverButton sessionId="s1" metadata={metadata} />);
    fireEvent.click(screen.getByLabelText('What Swarm sees in this chat'));
    const before = panel()!.style.width;

    // Tauri reports 0x0 for a frame or two during startup — not a real resize.
    act(() => {
      setViewport(0, 0);
      window.dispatchEvent(new Event('resize'));
    });

    expect(panel()).toBeInTheDocument();
    expect(panel()!.style.width).toBe(before);
  });

  it('reopens at the right size after the window grows back', () => {
    render(<TSCCPopoverButton sessionId="s1" metadata={metadata} />);
    fireEvent.click(screen.getByLabelText('What Swarm sees in this chat'));

    act(() => {
      setViewport(200, 180);
      window.dispatchEvent(new Event('resize'));
    });
    expect(panel()).not.toBeInTheDocument();

    // Still flagged open, so a resize back must re-derive a box and show it —
    // clearing the box must not strand the panel permanently closed.
    act(() => {
      setViewport(1600, 1000);
      window.dispatchEvent(new Event('resize'));
    });
    expect(panel()).toBeInTheDocument();
  });
});
