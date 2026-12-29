/** "Copied" is said for its moment, and nothing waits on a component that is gone. */
import { StrictMode } from 'react';
import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { COPIED_MS, useCopied, useLater } from '../useCopied';

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => { vi.useRealTimers(); });

describe('useCopied', () => {
  it('says what was copied, then stops', () => {
    const { result } = renderHook(() => useCopied(), { wrapper: StrictMode });
    act(() => result.current[1]('row-2'));
    expect(result.current[0]).toBe('row-2');
    act(() => { vi.advanceTimersByTime(COPIED_MS - 1); });
    expect(result.current[0]).toBe('row-2');
    act(() => { vi.advanceTimersByTime(1); });
    expect(result.current[0]).toBeNull();
  });

  it('says a second copy for its whole moment', () => {
    const { result } = renderHook(() => useCopied());
    act(() => result.current[1]());
    act(() => { vi.advanceTimersByTime(COPIED_MS - 100); });
    act(() => result.current[1]());
    act(() => { vi.advanceTimersByTime(COPIED_MS - 100); });
    expect(result.current[0]).not.toBeNull();
  });

  it('leaves no timer behind when the component goes', () => {
    const { result, unmount } = renderHook(() => useCopied());
    act(() => result.current[1]());
    unmount();
    expect(vi.getTimerCount()).toBe(0);
  });
});

describe('useLater', () => {
  it('starts nothing once the component is gone (a clipboard that answers late)', () => {
    const { result, unmount } = renderHook(() => useLater());
    const late = result.current;
    unmount();
    late(() => {}, 10);
    expect(vi.getTimerCount()).toBe(0);
  });
});
