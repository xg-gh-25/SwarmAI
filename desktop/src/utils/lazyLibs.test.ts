/**
 * lazyLibs: a library that only some content needs loads on first use and is the same
 * library after; KaTeX loads only for content holding math.
 */
import { describe, expect, it } from 'vitest';
import { renderHook, waitFor } from '@testing-library/react';
import { hasMath, loadHighlighter, loadedHighlighter, useHighlighter, useKatexPlugin } from './lazyLibs';

describe('lazyLibs', () => {
  it('highlight.js loads on first use and is the same library after', async () => {
    const { result } = renderHook(() => useHighlighter());
    await waitFor(() => expect(result.current).not.toBeNull());
    expect(loadedHighlighter()).toBe(result.current);
    expect(await loadHighlighter()).toBe(result.current);
    expect(typeof result.current?.highlight).toBe('function');
  });

  it('KaTeX is asked for only by content with math', async () => {
    expect(hasMath('no math, $5 and $6')).toBe(false);
    expect(hasMath('area $$\\pi r^2$$')).toBe(true);
    const plain = renderHook(() => useKatexPlugin('no math here'));
    expect(plain.result.current).toBeNull();
    const math = renderHook(() => useKatexPlugin('$$x^2$$'));
    await waitFor(() => expect(math.result.current).not.toBeNull());
    const [plugin, options] = math.result.current as [unknown, { strict: boolean }];
    expect(typeof plugin).toBe('function');
    expect(options).toEqual({ strict: false });
  });
});
