/**
 * MarkdownRenderer — a code block shown before highlight.js has loaded is plain, and
 * is coloured once it is in (highlight.js is not in the startup chunk: utils/lazyLibs).
 * Its own file: the library must not have been loaded by another test of this module.
 */
import { describe, it, expect } from 'vitest';
import { render, waitFor } from '@testing-library/react';
import MarkdownRenderer from '../MarkdownRenderer';
import { loadedHighlighter } from '../../../utils/lazyLibs';

const coloured = (c: HTMLElement) => !!c.querySelector('code[data-highlighted="yes"], code.hljs');

describe('code block before highlight.js has loaded', () => {
  it('shows the code plain, then coloured once the library is in', async () => {
    expect(loadedHighlighter()).toBeNull();
    const view = render(<MarkdownRenderer content={'```ts\nconst early = 1;\n```\n'} />);
    expect(view.container.textContent).toContain('const early = 1;');
    expect(coloured(view.container)).toBe(false);
    await waitFor(() => expect(coloured(view.container)).toBe(true), { timeout: 5000 });
    expect(loadedHighlighter()).not.toBeNull();
  });
});
