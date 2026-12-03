/**
 * MarkdownRenderer — math renders with KaTeX, which loads only for content holding math
 * (utils/lazyLibs): `$$…$$` and a ```math fence, also when a streamed message gains its
 * first formula after it was first rendered.
 */
import { describe, it, expect } from 'vitest';
import { render, waitFor } from '@testing-library/react';
import MarkdownRenderer from '../MarkdownRenderer';
import { hasMath } from '../../../utils/lazyLibs';

describe('math in markdown', () => {
  it('knows which content holds math', () => {
    expect(hasMath('it costs $5 or $6')).toBe(false);
    expect(hasMath('area $$\\pi r^2$$')).toBe(true);
    expect(hasMath('text\n\n```math\nE = mc^2\n```\n')).toBe(true);
    expect(hasMath('text\n\n~~~ math\nx\n~~~\n')).toBe(true);
    expect(hasMath('```mathematica\nx\n```')).toBe(false);  // rehype-katex reads language-math only
    expect(hasMath('```ts\nconst math = 1;\n```')).toBe(false);
  });

  it('renders $$ math and a math fence with KaTeX', async () => {
    const view = render(<MarkdownRenderer content={'Area: $$\\pi r^2$$\n\n```math\nE = mc^2\n```\n'} />);
    await waitFor(() => expect(view.container.querySelectorAll('.katex').length).toBe(2), { timeout: 5000 });
  });

  it('a message that gains its first formula while streaming gets KaTeX', async () => {
    const view = render(<MarkdownRenderer content={'Working it out'} />);
    expect(view.container.querySelector('.katex')).toBeNull();
    view.rerender(<MarkdownRenderer content={'Working it out: $$a^2 + b^2$$'} />);
    await waitFor(() => expect(view.container.querySelector('.katex')).not.toBeNull(), { timeout: 5000 });
  });
});
