/**
 * CodeGraph fills the pane it is embedded in (`relative h-full w-full`), in every state:
 * never a fullscreen (`fixed`) container.
 *
 * react-force-graph-2d is canvas-based (jsdom has no canvas), so we mock it at the
 * boundary — the test is about the OUTER container class, not the graph render.
 */
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { act, render, screen, cleanup, waitFor } from '@testing-library/react';

vi.mock('react-force-graph-2d', () => ({
  default: ({ width, height }: { width: number; height: number }) => <div data-testid="force-graph" data-size={`${width}x${height}`} />,
}));
vi.mock('../../services/codeIntel', () => ({
  getCodeIntelGraph: vi.fn(),
}));
import { getCodeIntelGraph } from '../../services/codeIntel';
import { CodeGraph } from './CodeGraph';

const GRAPH_OK = {
  nodes: [{ id: 'a', name: 'a', module: 'core', type: 'function' }],
  edges: [],
};

// jsdom measures nothing: what is watched, and how it is told of a new size
const watched = new Map<Element, (e: unknown[]) => void>();
class Observer {
  private readonly told: (e: unknown[]) => void;
  constructor(told: (e: unknown[]) => void) { this.told = told; }
  observe(el: Element) { watched.set(el, this.told); }
  unobserve() {}
  disconnect() {}
}

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', Observer);
  (getCodeIntelGraph as ReturnType<typeof vi.fn>).mockResolvedValue(GRAPH_OK);
});
afterEach(() => { cleanup(); vi.clearAllMocks(); vi.unstubAllGlobals(); watched.clear(); });

// The outer container is the first child rendered; we read its className.
function outerClass(container: HTMLElement): string {
  return (container.firstElementChild as HTMLElement)?.className ?? '';
}

describe('CodeGraph container', () => {
  it('is a relative, parent-filling container (not fixed)', async () => {
    const { container } = render(<CodeGraph project="SwarmAI" />);
    await waitFor(() => expect(screen.getByTestId('force-graph')).toBeInTheDocument());
    const cls = outerClass(container);
    expect(cls).toContain('relative');
    expect(cls).toContain('h-full');
    expect(cls).not.toContain('fixed');
  });

  it('the canvas takes its pane\'s size and follows it, though the pane is drawn only after the read', async () => {
    const { container } = render(<CodeGraph project="SwarmAI" />);
    const graph = await screen.findByTestId('force-graph');
    const resize = watched.get(container.firstElementChild!);
    expect(resize, 'the pane is measured').toBeDefined();
    for (const [width, height] of [[1280, 720], [500, 300]]) {
      act(() => resize!([{ contentRect: { width, height } }]));
      expect(graph.dataset.size).toBe(`${width}x${height}`);
    }
  });

  it('the loading state is also non-fixed (no fullscreen flash inside a pane)', async () => {
    // Never resolves → stays in loading branch.
    (getCodeIntelGraph as ReturnType<typeof vi.fn>).mockReturnValue(new Promise(() => {}));
    const { container } = render(<CodeGraph project="SwarmAI" />);
    const cls = outerClass(container);
    expect(cls).toContain('relative');
    expect(cls).not.toContain('fixed');
  });
});
