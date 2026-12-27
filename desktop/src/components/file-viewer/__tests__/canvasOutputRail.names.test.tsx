/**
 * What the Canvas list calls its files. Questions a person has of it:
 * - is a file called the same here and on the Outputs page (both rendered from the same
 *   record: the page's own list, and this chat's row of it);
 * - are two rows of one name told apart;
 * - is a file being looked at named like the outputs too, and a source file by its file name;
 * - does the folded header say the same name as the row.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import type { Product } from '../../../services/radar';
import type { SessionArtifact } from '../../../services/canvasSession';

const svc = vi.hoisted(() => ({ fetchProducts: vi.fn(), setStarred: vi.fn(), fetchOutputSession: vi.fn() }));
vi.mock('../../../services/radar', () => ({ radarService: svc }));
vi.mock('../../swarm-out/live', async (orig) => ({ ...(await orig<typeof import('../../swarm-out/live')>()), useRuns: () => ({ data: { runs: [] }, failed: false, reload: () => {} }) }));
vi.mock('../../../services/pollinate', async (orig) => ({ ...(await orig<object>()), pollinateService: { fetchWorks: () => Promise.resolve({ works: [], skipped: 0 }) } }));
vi.mock('../FileViewer', () => ({ default: () => <div /> }));

import { CanvasOutputRail } from '../CanvasOutputRail';
import FileViewerPanel from '../FileViewerPanel';
import { OutputsPage } from '../../places/outputs/OutputsPage';
import { groupArtifacts } from '../../../hooks/useReferencedFiles';

const at = '2026-12-26T10:00:00Z';
const product = (path: string, extra: Partial<Product> = {}): Product => ({
  path, role: 'Deliverables', kind: 'content', gitignored: false, firstProduced: at, lastTouched: at,
  displayLabel: path.split('/').pop(), title: null, ...extra,
});
/** the same file as this chat's row, as the backend gives it (one test holds the fields equal:
 *  backend/tests/test_canvas_session.py) */
const artifact = (p: Product): SessionArtifact => ({
  path: p.path, absolutePath: `/ws/${p.path}`, role: p.role, product: true, starred: false, displayLabel: p.displayLabel ?? '',
  title: p.title, firstAt: at, lastAt: at, writes: 1, deleted: false, exists: true,
});
const files = (...ps: Product[]) => groupArtifacts(ps.map(artifact), 's1');
const within_ = (ui: ReactNode) => {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
};
const rows = () => screen.getAllByTestId('canvas-output-row');
const rowOf = (file: string) => rows().find((r) => r.dataset.file === file)!;

beforeEach(() => { svc.fetchProducts.mockReset().mockResolvedValue([]); });

describe('the Canvas list', () => {
  it.each([
    ['a page with a title', product('Projects/A/deliverables/2026-12-27-nav/index.html', { title: '导航重设计' })],
    ['a page without one', product('Projects/A/deliverables/2026-12-27-nav/index.html')],
    ['a dated document', product('Knowledge/Reports/2026-12-20-weekly-review.md')],
    ['a pipeline report', product('Projects/A/.artifacts/runs/run_1/REPORT.md', { role: 'Pipeline', displayLabel: 'Fix the data root' })],
    ['a note', product('Knowledge/Notes/idea-list.md', { role: 'Knowledge' })],
  ])('calls %s what the Outputs page calls it', async (_what, p) => {
    svc.fetchProducts.mockResolvedValue([p]);
    const page = within_(<OutputsPage view="artifacts" onView={() => {}} close={() => {}} onDispatch={() => false} />);
    fireEvent.change(await screen.findByTestId('outputs-search'), { target: { value: p.path.toLowerCase() } });
    const there = (await waitFor(() => { const e = page.container.querySelector('[data-testid="outputs-file"] b, .ou-title'); expect(e).toBeTruthy(); return e!; })).textContent;
    page.unmount();
    within_(<CanvasOutputRail files={files(p)} />);
    expect(there).toBeTruthy();
    expect(within(rows()[0]).getByText(there!)).toBeInTheDocument();
    expect(rows()[0]).toHaveAttribute('title', `${there}\n${p.path}`);
    expect(rows()[0]).not.toHaveTextContent(p.path.slice(0, p.path.lastIndexOf('/')));
  });

  it('tells two rows of one name apart, and says no folder otherwise', () => {
    within_(<CanvasOutputRail files={files(product('Projects/A/Reports/weekly.md'), product('Projects/A/Designs/weekly.md'), product('Knowledge/Reports/plan.md'))} />);
    expect(rows().map((r) => within(r).queryByTestId('canvas-row-apart')?.textContent ?? null).sort()).toEqual(['Designs', 'Reports', null].sort());
    expect(within(rowOf('plan.md')).queryByTestId('canvas-row-apart')).toBeNull();
  });

  it('what tells two rows apart keeps its start and its end when it is cut', () => {
    within_(<CanvasOutputRail files={files(product('Projects/Atlas/deliverables/release-v1.2/index.html', { title: 'X' }), product('Projects/Borealis/deliverables/release-v1.2/index.html', { title: 'X' }))} />);
    for (const a of screen.getAllByTestId('canvas-row-apart')) {
      expect(a.textContent).toMatch(/^(Atlas|Borealis)\/deliverables\/release-v1\.2$/);
      const [start, end] = a.firstElementChild!.children;
      expect(start.className).toContain('truncate');
      expect(end).toHaveTextContent('release-v1.2');
      expect(end.className).toContain('shrink-0');
    }
  });

  it('names an earlier output being looked at like the Outputs page, apart from a row of the same name', async () => {
    const earlier = product('Projects/B/Reports/q3.html', { title: 'Weekly' });
    svc.fetchProducts.mockResolvedValue([earlier]);
    within_(<CanvasOutputRail files={files(product('Knowledge/Reports/weekly.md'))} selectedPath={earlier.path} />);
    await waitFor(() => expect(within(screen.getByTestId('canvas-browsing-row')).getByText('Weekly')).toBeInTheDocument());
    expect(within(screen.getByTestId('canvas-browsing-row')).getByTestId('canvas-row-apart')).toHaveTextContent('B/Reports');
    expect(within(rows()[0]).getByTestId('canvas-row-apart')).toHaveTextContent('Knowledge/Reports');
    expect(rows()).toHaveLength(1);
  });

  it('keeps the file name of a file that is no output, and asks nothing for one outside the workspace', async () => {
    const { rerender } = within_(<CanvasOutputRail files={files()} selectedPath="/repo/src/useCanvasHost.ts" />);
    expect(screen.getByTestId('canvas-browsing-row')).toHaveTextContent('useCanvasHost.ts');
    expect(svc.fetchProducts).not.toHaveBeenCalled();
    rerender(<QueryClientProvider client={new QueryClient()}><CanvasOutputRail files={files()} selectedPath="src/index.ts" /></QueryClientProvider>);
    await waitFor(() => expect(svc.fetchProducts).toHaveBeenCalled());
    expect(screen.getByTestId('canvas-browsing-row')).toHaveTextContent('index.ts');
  });
});

describe('the unsaved-changes question', () => {
  it('asks with the names of the list', () => {
    const [a, b] = [product('Projects/A/deliverables/nav/index.html', { title: '导航重设计' }), product('Projects/A/deliverables/bots/index.html')];
    const noop = () => {};
    within_(<FileViewerPanel tabScopeKey="t1" onClose={noop} pinned={false} onTogglePin={noop} referencedFiles={files(a, b)}
      collapse={{ railed: false, outputsCollapsed: false }} setCollapse={noop} isOpen onRevealCanvas={noop} onResolvePending={noop}
      initialFile={{ filePath: a.path, fileName: 'index.html' }} pendingOpen={{ filePath: b.path, fileName: 'index.html' }} />);
    expect(screen.getByTestId('canvas-pending-open')).toHaveTextContent('导航重设计');
    expect(screen.getByTestId('canvas-pending-discard')).toHaveTextContent('Bots');
  });

  it('tells two files of one name apart', () => {
    const [a, b] = [product('Projects/A/Reports/weekly.md'), 'Projects/B/Reports/weekly.md'];
    const noop = () => {};
    svc.fetchProducts.mockResolvedValue([product(b)]);
    within_(<FileViewerPanel tabScopeKey="t1" onClose={noop} pinned={false} onTogglePin={noop} referencedFiles={files(a)}
      collapse={{ railed: false, outputsCollapsed: false }} setCollapse={noop} isOpen onRevealCanvas={noop} onResolvePending={noop}
      initialFile={{ filePath: a.path, fileName: 'weekly.md' }} pendingOpen={{ filePath: b, fileName: 'weekly.md' }} />);
    return waitFor(() => {
      expect(screen.getByTestId('canvas-pending-open')).toHaveTextContent('Weekly (A/Reports)');
      expect(screen.getByTestId('canvas-pending-discard')).toHaveTextContent('Weekly (B/Reports)');
    });
  });
});

describe('the folded header', () => {
  it('says the name of the row, with the path on hover', () => {
    const p = product('Projects/A/deliverables/2026-12-27-nav/index.html', { title: '导航重设计' });
    const noop = () => {};
    within_(<FileViewerPanel tabScopeKey="t1" onClose={noop} pinned={false} onTogglePin={noop} referencedFiles={files(p)}
      collapse={{ railed: false, outputsCollapsed: true }} setCollapse={noop} isOpen onRevealCanvas={noop}
      initialFile={{ filePath: p.path, fileName: 'index.html' }} />);
    expect(screen.getByTestId('canvas-current-file')).toHaveTextContent('导航重设计');
    expect(screen.getByTestId('canvas-current-file')).toHaveAttribute('title', `导航重设计\n${p.path}`);
    expect(within(rowOf('index.html')).getByText('导航重设计')).toBeInTheDocument();
  });
});
