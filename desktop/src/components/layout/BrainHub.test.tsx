/**
 * Tests for the real DDD Brain Hub (BrainHub.tsx) — Run 1.
 *
 * Covers:
 *   AC3 — Gallery renders real cards with six-section presence + lifecycle + 4
 *         health signals, and NO recall-heat/crown/ref_count number anywhere.
 *   AC4 — Brain view renders the six sections; empty ③Gates is explicitly
 *         "complete, not broken" (R31); 7-type chips + decay-colored entries;
 *         clicking a member opens the file preview.
 *   AC5 — the overlay (BrainHubDemoOverlay) renders the real <BrainHub/> on the
 *         swarm:show-brain-hub event, NOT an iframe.
 *
 * Service + heavy children are mocked at the boundary (ddd.ts, agents, the file
 * preview modal) — the components under test are our own code, exercised directly.
 */
import { render, screen, waitFor, fireEvent, act } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import type { BrainSummary, BrainDetail } from '../../services/ddd';

// The knowledge view uses the real useQueryClient (react-query) to invalidate sibling
// caches after a withdrawal. The test doesn't mount a QueryClientProvider (the ddd
// hooks are mocked), so mock useQueryClient to a spy.
const mockInvalidate = vi.fn();
vi.mock('@tanstack/react-query', () => ({
  useQueryClient: () => ({ invalidateQueries: mockInvalidate }),
  // the Hub home's 30-day pipeline analytics: none in these tests
  useQuery: () => ({ data: undefined }),
}));

const mockGetBrains = vi.fn();
const mockGetPinned = vi.fn<[], string[]>(() => []);  // default: no pins → flat-grid fallback
const mockGetGeneral = vi.fn<[], unknown>(() => null);  // the built-in General Brain (null: an old daemon)
const mockRunner = vi.fn<[], unknown>(() => ({ data: null }));  // useRunnerAgent's query result
const mockGetBrainDetail = vi.fn();
const mockGetKnowledge = vi.fn();
const mockGetDistribution = vi.fn();
const mockBrainRecall = vi.fn();
const mockGetSpecs = vi.fn();
const mockGetSpecDoc = vi.fn();
const mockGetLocalRoots = vi.fn();
const mockRemoveLocalRoot = vi.fn();
// BrainHub now consumes React Query HOOKS (run_cfb460ac), not raw fetchers. We mock
// the hooks at the boundary with a tiny useState+useEffect wrapper over the same
// mock fns — this keeps every existing fixture/assertion working AND exercises the
// real component's caching-shaped consumption (data/error/refetch). A hook returns
// {data, error, refetch}; error is an Error (component stringifies .message).
vi.mock('../../services/ddd', async () => {
  const React = await import('react');
  // Generic: run an async producer, expose {data, error, refetch}. Re-runs when `key`
  // changes (mirrors useQuery re-keying on name) and on refetch().
  function useAsync<T>(producer: () => Promise<T>, key: unknown) {
    const [data, setData] = React.useState<T | undefined>(undefined);
    const [error, setError] = React.useState<Error | undefined>(undefined);
    const [tick, setTick] = React.useState(0);
    React.useEffect(() => {
      let alive = true;
      setData(undefined); setError(undefined);
      Promise.resolve(producer()).then(
        (d) => { if (alive) setData(d); },
        (e) => { if (alive) setError(e instanceof Error ? e : new Error(String(e))); },
      );
      return () => { alive = false; };
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [key, tick]);
    return { data, error, refetch: () => setTick((t) => t + 1) };
  }
  return {
    useBrainsWithPinned: () =>
      useAsync(async () => ({ brains: await mockGetBrains(), pinned: mockGetPinned(), general: mockGetGeneral() }), 'brains'),
    useBrainDetail: (name: string | null) =>
      useAsync(() => (name ? mockGetBrainDetail(name) : Promise.resolve(undefined)), name),
    useBrainKnowledge: (name: string | null, since = 'week') =>
      useAsync(() => (name ? mockGetKnowledge(name, since) : Promise.resolve(undefined)), `${name}:${since}`),
    useDistribution: (name: string | null) =>
      useAsync(() => (name ? mockGetDistribution(name) : Promise.resolve(undefined)), name),
    brainRecall: (...a: unknown[]) => mockBrainRecall(...a),
    getLocalRoots: (...a: unknown[]) => mockGetLocalRoots(...a),
    removeLocalRoot: (...a: unknown[]) => mockRemoveLocalRoot(...a),
    useRunnerAgent: () => mockRunner(),
    confirmProjectAgent: vi.fn(),
    editProjectAgent: vi.fn(),
    useBrainSpecs: (name: string, enabled: boolean) =>
      useAsync(() => (enabled ? mockGetSpecs(name) : Promise.resolve(undefined)), `${name}:${enabled}`),
    useBrainSpecDoc: (name: string, repo: string, path: string) =>
      useAsync(() => mockGetSpecDoc(name, repo, path), `${name}:${repo}:${path}`),
    // pure aggregation helper — real impl (no spy needed; contract-new export, R27)
    aggregateTypeCounts: (sections: { entries: { entryType: string }[] }[]) => {
      const c: Record<string, number> = {
        guideline: 0, pitfall: 0, decision: 0, model: 0, process: 0, principle: 0, correction: 0,
      };
      let total = 0;
      for (const s of sections) for (const e of s.entries) { c[e.entryType] = (c[e.entryType] ?? 0) + 1; total += 1; }
      return total > 0 ? c : undefined;
    },
  };
});

vi.mock('../../services/agents', () => ({
  agentsService: { getDefault: () => Promise.resolve({ id: 'agent-1' }) },
}));

// Mock the heavy read-only file viewer — assert it's invoked, don't render it.
const mockPreview = vi.fn();
vi.mock('../workspace/FilePreviewModal', () => ({
  FilePreviewModal: (props: { isOpen: boolean; file: { path: string } | null }) => {
    mockPreview(props);
    return props.isOpen && props.file
      ? <div data-testid="file-preview-open">{props.file.path}</div>
      : null;
  },
}));

// Mock the heavy force-graph CodeGraph (Run 4 #10) — assert the props it receives
// (esp. project === current brain name, NOT a hardcoded literal), don't render the canvas.
const mockCodeGraph = vi.fn();
vi.mock('../code-intel/CodeGraph', () => ({
  CodeGraph: (props: { project: string; inline?: boolean; onClose?: () => void }) => {
    mockCodeGraph(props);
    return <div data-testid="code-graph-mock">{props.project}</div>;
  },
}));

// codeIntel service — CodeGraph (mocked above) is the only consumer now; keep both
// exports mocked so nothing hits the real API.
vi.mock('../../services/codeIntel', () => ({
  getCodeIntelSummary: vi.fn(),
  getCodeIntelGraph: vi.fn(),
  getCodeIntelGraphs: vi.fn(() => Promise.resolve([])),
  triggerReindex: vi.fn(),
}));
import { getCodeIntelGraphs, getCodeIntelSummary, triggerReindex } from '../../services/codeIntel';

// The Brain detail content is now the real Projects/<name> file tree (run_a75197d9).
// Mock LibraryTree at the boundary — assert it's rooted at Projects/<name> and that
// its onFileOpen is wired; the tree's own render is tested in LibraryTree.test.tsx.
const mockLibraryTree = vi.fn();
// treeCommit.run, when set, runs from the tree's layout effect: inside the commit that
// mounts the Brain (DDD) tab, after the search box is in the DOM and before that
// commit's passive effects have run (React runs layout effects first). The search-box
// test uses it to type into the box in exactly that window.
const treeCommit = vi.hoisted(() => ({ run: null as (() => void) | null }));
vi.mock('./LibraryTree', async () => {
  const React = await import('react');
  return {
  LibraryTree: (props: { rootPath?: string; onFileOpen?: (p: string) => void; showAllFiles?: boolean; maxWidth?: string }) => {
    mockLibraryTree(props);
    React.useLayoutEffect(() => { treeCommit.run?.(); }, []);
    return (
      <div data-testid="library-tree-mock" data-rootpath={props.rootPath}>
        <button data-testid="tree-file-click"
          onClick={() => props.onFileOpen?.(`${props.rootPath}/2-understanding/TECH.md`)}>
          open a file
        </button>
      </div>
    );
  },
  };
});

import { BrainHub } from './BrainHub';

const GALLERY: BrainSummary[] = [
  {
    name: 'SwarmAI', kind: 'code-repo',
    sectionsPresent: { identity: true, knowledge: true, gates: false, capabilities: true, delivery: true, refresher: true },
    lifecycleStage: 'GROW',
    health: { pending: 0, liveRun: true, lastChangeRelative: '2h ago' },
  },
  {
    name: 'AIDLC', kind: 'knowledge',
    sectionsPresent: { identity: true, knowledge: true, gates: false, capabilities: false, delivery: true, refresher: true },
    lifecycleStage: 'CREATE',
    health: { pending: 2, liveRun: false, lastChangeRelative: '5d ago' },
    pendingBySource: { escalation: 2 },
  },
];

const DETAIL: BrainDetail = {
  name: 'SwarmAI', kind: 'code-repo',
  sections: [
    { key: 'identity', num: '①', label: 'Identity & Manifest', ownGovern: 'OWN', curator: 'Owner',
      members: [{ path: 'AGENTS.md', gitStatus: 'clean' }], entries: [], completeNotBroken: false },
    { key: 'knowledge', num: '②', label: 'Knowledge', ownGovern: 'OWN', curator: 'PM',
      members: [{ path: '2-understanding/TECH.md', gitStatus: 'modified' }],
      entries: [
        { title: 'Two repos push', entryType: 'guideline', section: 'Arch', source: '', file: '2-understanding/TECH.md' },
        { title: 'Old auto note', entryType: 'pitfall', section: 'Arch', source: 'auto', file: '2-understanding/TECH.md' },
      ], completeNotBroken: false },
    { key: 'gates', num: '③', label: 'Gates', ownGovern: 'OWN', curator: 'Tech Lead',
      members: [], entries: [], completeNotBroken: true },
    { key: 'capabilities', num: '④', label: 'Capabilities', ownGovern: 'OWN', curator: 'Tech Lead',
      members: [{ path: '4-capabilities/s_ddd-manager', gitStatus: 'clean' }], entries: [], completeNotBroken: false },
    { key: 'delivery', num: '⑤', label: 'Delivery Contract', ownGovern: 'GOVERN', curator: 'TPM',
      members: [{ path: 'bindings.yaml', gitStatus: 'clean' }], entries: [], completeNotBroken: false },
    { key: 'refresher', num: '⑥', label: 'Refresher', ownGovern: 'GOVERN', curator: 'TPM',
      members: [{ path: 'REFRESHER.md', gitStatus: 'clean' }], entries: [], completeNotBroken: false },
  ],
  specs: ['channels.spec.md', 'pipeline.spec.md'],
  hasCodeIntel: true,
  health: {
    escalationPending: 2,
    recall: { value: null, experimental: true },
  },
};

// what SwarmAI learned this week: one decision written into TECH.md
const ITEM = {
  anchor: 'Projects/SwarmAI/2-understanding/TECH.md#Architecture#cand:c1.unit', unit_id: 'c1.unit',
  doc: 'TECH.md', path: 'Projects/SwarmAI/2-understanding/TECH.md', section: 'Architecture',
  type: 'decision', layer: 'cognitive' as const, title: 'Ship repos as a thin bundle',
  text: '- [decision] **Ship repos as a thin bundle** Pack only base..HEAD.',
  written_at: new Date().toISOString(), collected: false, source: 'S7', source_ref: 'sess-1', adds_to: null,
};
const KNOWLEDGE = {
  brain: 'SwarmAI', since: 'week',
  layers: [{ layer: 'meta', items: [] }, { layer: 'cognitive', items: [ITEM] }, { layer: 'operational', items: [] }],
  counts: { week: 1, all: 1 }, withdrawn: { count: 0, items: [] },
};

beforeEach(() => {
  vi.clearAllMocks();
  mockGetBrains.mockResolvedValue(GALLERY);
  mockGetPinned.mockReturnValue([]);  // default: flat-grid fallback (existing assertions)
  mockGetGeneral.mockReturnValue(null);
  mockRunner.mockReturnValue({ data: null });
  mockGetBrainDetail.mockResolvedValue(DETAIL);
  mockGetLocalRoots.mockResolvedValue([]);
  (getCodeIntelSummary as ReturnType<typeof vi.fn>).mockResolvedValue(null);  // no graph status
  mockGetKnowledge.mockResolvedValue(KNOWLEDGE);
  mockBrainRecall.mockResolvedValue([]);  // default: no hits (search idle)
  mockGetDistribution.mockResolvedValue({
    declared_targets: ['open-plugin'], visibility: 'internal',
    distributable: true, declared: true, warnings: [],
    has_output: false, output_path: null, last_distribute_time: null,
    source_changed_since: false,
  });
});

describe('BrainHub — Gallery (AC3)', () => {
  it('renders one card per real brain', async () => {
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-SwarmAI')).toBeTruthy());
    expect(screen.getByTestId('dddcard-AIDLC')).toBeTruthy();
  });

  it('renders a FLAT card wall — no needs/calm zones, no pinned hero (run_d0cd4414 AC1)', async () => {
    // R27 migration: the two-zone partition + hero row are GONE. Every brain is an
    // equal card in ONE grid; a needs card (pending>0) self-signals via its amber
    // left-border in-wall, not a separate zone.
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-AIDLC')).toBeTruthy());
    // the flat wall exists; the removed zone/hero surfaces do NOT
    const wall = screen.getByTestId('brainhub-card-wall');
    expect(screen.queryByTestId('brainhub-needs-zone')).toBeNull();
    expect(screen.queryByTestId('brainhub-calm-zone')).toBeNull();
    expect(screen.queryByTestId('brainhub-pinned-row')).toBeNull();
    // BOTH brains are direct cards in the one wall (no zone wrapper between)
    expect(wall.querySelector('[data-testid="dddcard-SwarmAI"]')).toBeTruthy();
    expect(wall.querySelector('[data-testid="dddcard-AIDLC"]')).toBeTruthy();
  });

  it('SwarmAI carries the SELF marker; a normal brain does not (AC2)', async () => {
    mockGetPinned.mockReturnValue(['SwarmAI']);
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-SwarmAI')).toBeTruthy());
    expect(screen.getByTestId('hub-card-SwarmAI').querySelector('[data-testid="dddcard-self-tag"]')).toBeTruthy();
    expect(screen.getByTestId('hub-card-AIDLC').querySelector('[data-testid="dddcard-self-tag"]')).toBeNull();
  });

  it('a brain with escalations says so on its card; cards keep an alphabetical place (Hub home)', async () => {
    mockGetBrains.mockResolvedValue([{ ...GALLERY[1], name: 'Zeta' }, GALLERY[0], GALLERY[1]]);
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-AIDLC')).toBeTruthy());
    // AIDLC pending=2 -> its one status is the escalations, urgent
    expect(screen.getByTestId('hub-signal-AIDLC').textContent).toBe('2 escalations to decide');
    expect(screen.getByTestId('hub-signal-AIDLC').getAttribute('data-tone')).toBe('urgent');
    // Zeta has the same escalations yet stays last: what waits is in the attention band
    const ids = [...screen.getByTestId('brainhub-card-wall').children].map((c) => c.getAttribute('data-testid'));
    expect(ids).toEqual(['hub-card-AIDLC', 'hub-card-SwarmAI', 'hub-card-Zeta']);
    expect(screen.getByTestId('hub-open-count').textContent).toBe('4 open items');
    expect(screen.getByTestId('hub-chip-escalations').textContent).toBe('4 escalations to decide');
  });

  it('the front page has one action, New Brain: adding knowledge belongs to a Brain', async () => {
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-AIDLC')).toBeTruthy());
    expect(screen.getByTestId('hub-new-brain')).toBeTruthy();
    expect(screen.queryByTestId('hub-add-knowledge')).toBeNull();
    expect(screen.queryByTestId('hub-filter-need')).toBeNull();   // the filter strip is gone
  });

  it('a CALM gallery card no longer shows the redundant-ink widgets (presence / 2×2 cheap grid)', async () => {
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-SwarmAI')).toBeTruthy());
    // SwarmAI is pending==0 → calm card → presence bar + boxed cheap grid are GONE
    expect(screen.queryByTestId('presence-SwarmAI-knowledge')).toBeNull();
    expect(screen.getByTestId('dddcard-SwarmAI').textContent).not.toContain('sinking');
    // a Run in progress is not the Brain's status (Pipelines / Swarm Out): no signal line
    expect(screen.getByTestId('dddcard-SwarmAI').textContent).not.toContain('Run in progress');
  });

  it('renders NO recall-heat / crown / ref_count number anywhere (R30#4)', async () => {
    const { container } = render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-SwarmAI')).toBeTruthy());
    const html = container.innerHTML.toLowerCase();
    for (const banned of ['ref_count', 'refcount', 'recall', 'crown', 'heat', '×']) {
      expect(html).not.toContain(banned);
    }
  });

  it('deep-link: swarm:show-brain-hub with detail.brain opens THAT brain (Brain Home calm-click)', async () => {
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-SwarmAI')).toBeTruthy());
    // starts on Gallery
    expect(screen.queryByTestId('brainhub-brain')).toBeNull();
    // fire the deep-link event carrying a target brain
    window.dispatchEvent(new CustomEvent('swarm:show-brain-hub', { detail: { brain: 'AIDLC' } }));
    await waitFor(() => expect(screen.getByTestId('brainhub-brain')).toBeTruthy());
    // routed to the AIDLC brain detail (master→detail: the selected name now lives
    // in the breadcrumb/switcher, not a false-peer top tab).
    expect(screen.getByTestId('brainhub-breadcrumb').textContent).toContain('AIDLC');
  });

  it('a target recorded before the Hub mounted (agent: show-brain-hub with a Brain) opens that Brain', async () => {
    const { setOverlayTarget } = await import('../../utils/overlayTarget');
    setOverlayTarget('brain-hub', 'AIDLC');
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('brainhub-switcher').textContent).toContain('AIDLC'));
  });

  it('deep-link with NO detail.brain leaves Gallery as the default view', async () => {
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-SwarmAI')).toBeTruthy());
    window.dispatchEvent(new CustomEvent('swarm:show-brain-hub'));
    // no target → stays on Gallery, does not jump to a brain view
    expect(screen.queryByTestId('brainhub-brain')).toBeNull();
  });

  it('show-brain-hub with NO target on an open Brain goes back to the Hub home (the host title click)', async () => {
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-SwarmAI')).toBeTruthy());
    fireEvent.click(screen.getByTestId('dddcard-SwarmAI'));
    await waitFor(() => expect(screen.getByTestId('brainhub-brain')).toBeTruthy());
    act(() => { window.dispatchEvent(new CustomEvent('swarm:show-brain-hub')); });
    await waitFor(() => expect(screen.queryByTestId('brainhub-brain')).toBeNull());
    expect(screen.getByTestId('dddcard-SwarmAI')).toBeTruthy();
  });

  it('the Back to Brain Hub button on a Brain returns to the Hub home', async () => {
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-SwarmAI')).toBeTruthy());
    fireEvent.click(screen.getByTestId('dddcard-SwarmAI'));
    await waitFor(() => expect(screen.getByTestId('brainhub-brain')).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: 'Back to Brain Hub' }));
    await waitFor(() => expect(screen.getByTestId('dddcard-SwarmAI')).toBeTruthy());
    expect(screen.queryByTestId('brainhub-brain')).toBeNull();
  });
});


describe('BrainHub — Brain detail: fixed [Overview | Browse] sub-tabs (run_6c68088f)', () => {
  async function openBrain() {
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-SwarmAI')).toBeTruthy());
    fireEvent.click(screen.getByTestId('dddcard-SwarmAI'));
    await waitFor(() => expect(screen.getByTestId('brainhub-brain')).toBeTruthy());
  }
  // Browse is the SECOND sub-tab now — the tree lives there, not in the default view.
  // (master→detail: the 4 detail views are unified under brainhub-tab-* peer tabs.)
  async function openBrowse() {
    await openBrain();
    // files are part of the Brain (DDD) tab
    await waitFor(() => expect(screen.getByTestId('brainhub-browse')).toBeTruthy());
  }

  // ── the tabs mirror the Brain map, then Distribute; Brain (DDD) holds knowledge + files ──
  it('the tabs are the parts of the Brain map plus Distribute; Brain (DDD) shows the docs, then the files', async () => {
    await openBrain();
    const tabs = screen.getAllByRole('tab').map((t) => t.textContent?.replace(/\d+$/, ''));
    expect(tabs).toEqual(['Overview', 'Needs you', 'Brain (DDD)', 'Project Agent', 'What it learned', 'Eval', 'Distribute']);
    expect(screen.getByTestId('brainhub-overview')).toBeTruthy();
    expect(screen.getByTestId('brainhub-browse')).toBeTruthy();
    // search sits in this tab, next to what it searches; the tab bar is navigation only
    expect(screen.getByTestId('brainhub-brain').querySelector('[data-testid="brainhub-search-input"]')).toBeTruthy();
    expect(screen.getByTestId('brainhub-detail-nav').querySelector('[data-testid="brainhub-search-input"]')).toBeNull();
    // Add knowledge is this tab's action, closed until asked for
    expect(screen.getByTestId('bm-add-open')).toBeTruthy();
    expect(screen.queryByTestId('bm-add')).toBeNull();
    fireEvent.click(screen.getByTestId('bm-add-open'));
    expect(screen.getByTestId('bm-add')).toBeTruthy();
  });

  it('header: a Brain being born says what learning waits for its setup', async () => {
    mockGetBrains.mockResolvedValue([{ ...GALLERY[0], setupState: 'setting-up', setupParked: 2,
      setupProgress: { done: 4, total: 9, next: '② Knowledge/content' } }, GALLERY[1]]);
    await openBrain();
    expect(screen.getByTestId('brainhub-status').textContent)
      .toContain('Being born · next: write the first knowledge (4/9) · 2 learned items waiting');
  });

  it('header: name switches Brain, description under it; Distribute is the last tab, not in More', async () => {
    mockGetPinned.mockReturnValue(['SwarmAI']);
    await openBrain();
    expect(screen.getByTestId('brainhub-breadcrumb').textContent).toContain('SELF');
    expect(screen.getByTestId('brainhub-desc')).toBeTruthy();
    const tabs = screen.getByTestId('brainhub-detail-nav').querySelectorAll('[role="tab"]');
    expect(tabs[tabs.length - 1].getAttribute('data-testid')).toBe('brainhub-tab-distribute');
    fireEvent.click(screen.getByTestId('brainhub-more'));
    expect(screen.queryByTestId('brainhub-more-distribute')).toBeNull();
    fireEvent.click(screen.getByTestId('brainhub-more'));
    fireEvent.click(screen.getByTestId('brainhub-switcher'));
    fireEvent.click(screen.getByTestId('brainhub-switch-AIDLC'));
    await waitFor(() => expect(screen.getByTestId('brainhub-switcher').textContent).toContain('AIDLC'));
    fireEvent.click(screen.getByTestId('brainhub-tab-distribute'));
    await waitFor(() => expect(screen.getByTestId('brainhub-distribute')).toBeTruthy());
    // switching Brain keeps the Distribute tab open
    fireEvent.click(screen.getByTestId('brainhub-switcher'));
    fireEvent.click(screen.getByTestId('brainhub-switch-SwarmAI'));
    await waitFor(() => expect(screen.getByTestId('brainhub-tab-distribute').getAttribute('aria-selected')).toBe('true'));
  });

  // Helper: assert the fixed §①→③ order via the STABLE slot testids (ontology
  // slot / core-docs). Uses brainhub-ontology (the always-present §① slot), NOT
  // brainhub-healthstrip (which only appears when the detail metrics are present).
  // The former §② Knowledge upkeep block is gone (entries no longer decay).
  function assertFixedOrder() {
    const ov = screen.getByTestId('brainhub-overview');
    const order = ['brainhub-ontology', 'brainhub-coredocs']
      .map((id) => Array.from(ov.querySelectorAll('[data-testid]')).findIndex((el) => el.getAttribute('data-testid') === id));
    expect(order[0]).toBeGreaterThanOrEqual(0);   // §① slot present
    expect(order[1]).toBeGreaterThan(order[0]);    // §③ after §①
    expect(ov.querySelector('[data-testid="brainhub-upkeep"]')).toBeNull();
  }

  it('AC1 fixed order in Overview: ① ontology slot → ③ core-docs (healthy brain)', async () => {
    await openBrain();
    assertFixedOrder();
    expect(screen.getByTestId('brainhub-healthstrip')).toBeTruthy();  // health.escalationPending → strip tier
  });

  // Gate-2 HIGH: the §① slot must be FIXED for EVERY brain, incl. degenerate ones.
  // Before the fix, gating all of §① on the detail metrics let it VANISH (old
  // daemon / partial health) → §② became first → per-brain structural drift.
  it('AC1 fixed order holds for a DEGENERATE brain (health undefined — old daemon)', async () => {
    const { health: _omit, ...noHealth } = DETAIL;
    mockGetBrainDetail.mockResolvedValue(noHealth);
    await openBrain();
    // §① slot still present + still FIRST (renders ontology-only from entries)
    assertFixedOrder();
    expect(screen.queryByTestId('brainhub-healthstrip')).toBeNull();   // no strip tier...
    expect(screen.getByTestId('ddd-ontology')).toBeTruthy();           // ...but ontology still shows
  });

  it('AC1 fixed order holds for a brain with NO entries at all (muted anchor tier)', async () => {
    const sections = DETAIL.sections.map((s) => s.key === 'knowledge' ? { ...s, entries: [], members: [] } : { ...s, entries: [] });
    const { health: _omit, ...noHealth } = DETAIL;
    mockGetBrainDetail.mockResolvedValue({ ...noHealth, sections });
    await openBrain();
    assertFixedOrder();   // slot still occupies §① even with the muted "not yet computed" anchor
  });

  // ── AC6: Browse tab — tree + toggle moved verbatim (one extra click to reach) ──
  it('Browse tab content is the real Projects/<name> file tree (NOT the old section nav)', async () => {
    await openBrowse();
    const tree = await screen.findByTestId('library-tree-mock');
    expect(tree.getAttribute('data-rootpath')).toBe('Projects/SwarmAI');
    expect(screen.queryByTestId('nav-item-identity')).toBeNull();
  });

  it('AC4: clicking a tree file closes the overlay THEN opens it in Canvas (workspace-relative)', async () => {
    const onClose = vi.fn();
    const openFile = vi.fn();
    document.addEventListener('swarm:open-file', openFile as EventListener);
    render(<BrainHub defaultView="brain" onRequestClose={onClose} />);
    await waitFor(() => expect(screen.getByTestId('dddcard-SwarmAI')).toBeTruthy());
    fireEvent.click(screen.getByTestId('dddcard-SwarmAI'));
    await waitFor(() => expect(screen.getByTestId('brainhub-brain')).toBeTruthy());
    // files are part of the Brain (DDD) tab
    await screen.findByTestId('library-tree-mock');
    fireEvent.click(screen.getByTestId('tree-file-click'));
    expect(onClose).toHaveBeenCalled();
    await waitFor(() => expect(openFile).toHaveBeenCalled());
    const evt = openFile.mock.calls[0][0] as CustomEvent<{ path: string }>;
    expect(evt.detail.path).toBe('Projects/SwarmAI/2-understanding/TECH.md');
    document.removeEventListener('swarm:open-file', openFile as EventListener);
  });

  it('AC6: Browse tree HIDES infra (showAllFiles=false) inside a "Files" card frame (run_d0cd4414)', async () => {
    await openBrowse();
    await screen.findByTestId('library-tree-mock');
    // run_d0cd4414: infra is now HIDDEN by default — showAllFiles is dropped, so the
    // tree gets its Library-default filter (isNoiseNode hides .db/.lock/.artifacts/dotfiles).
    const props = mockLibraryTree.mock.calls.at(-1)![0];
    expect(props.showAllFiles).toBeFalsy();   // infra hidden (was `true`/dimmed)
    // the tree is now WRAPPED in a card frame with a "Files" header (peer to Code Graph)
    const frame = screen.getByTestId('brainhub-browse-tree-frame');
    expect(frame).toBeTruthy();
    expect(frame.textContent).toContain('Files');
    expect(frame.querySelector('[data-testid="library-tree-mock"]')).toBeTruthy();  // tree inside the frame
    expect(screen.queryByTestId('brainhub-view-toggle')).toBeNull();
  });

  it('AC4: hasCodeIntel → Code Graph is a COLLAPSED disclosure below the tree; CodeGraph mounts ONLY on expand', async () => {
    await openBrowse();
    await screen.findByTestId('library-tree-mock');
    // Disclosure present but collapsed → CodeGraph NOT mounted (no getCodeIntelGraph fetch).
    expect(screen.getByTestId('brainhub-codegraph-disclosure')).toBeTruthy();
    expect(screen.queryByTestId('code-graph-mock')).toBeNull();
    expect(mockCodeGraph).not.toHaveBeenCalled();
    // Expand → NOW it mounts (lazy fetch), inline.
    fireEvent.click(screen.getByTestId('codegraph-toggle'));
    await waitFor(() => expect(screen.getByTestId('code-graph-mock')).toBeTruthy());
    expect(mockCodeGraph).toHaveBeenCalledWith(expect.objectContaining({ project: 'SwarmAI', inline: true }));
    // Tree stays visible alongside the graph (not swapped out).
    expect(screen.getByTestId('library-tree-mock')).toBeTruthy();
  });

  it('the code graph status and Re-index belong to the brain opened, not to a fixed project', async () => {
    (getCodeIntelSummary as ReturnType<typeof vi.fn>).mockResolvedValue({
      symbolCount: 1234, edgeCount: 0, fileCount: 3, languages: {}, lastIndexedAt: null,
      indexedCommit: null, freshnessStatus: 'unknown',
    });
    (triggerReindex as ReturnType<typeof vi.fn>).mockResolvedValue(undefined);
    mockGetBrainDetail.mockResolvedValue({ ...DETAIL, name: 'AIDLC' });
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-AIDLC')).toBeTruthy());
    fireEvent.click(screen.getByTestId('dddcard-AIDLC'));
    await waitFor(() => expect(screen.getByTestId('brainhub-browse')).toBeTruthy());
    // collapsed: nothing fetched
    expect(getCodeIntelSummary).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('codegraph-toggle'));
    const status = await screen.findByTestId('codeintel-status');
    expect(getCodeIntelSummary).toHaveBeenCalledWith('AIDLC');
    expect(status.textContent).toContain('1,234 symbols');
    expect(status.textContent).toContain('never indexed');
    fireEvent.click(screen.getByTestId('codeintel-reindex'));
    expect(triggerReindex).toHaveBeenCalledWith('AIDLC');
  });

  it('a Brain with two graphs gets a repository picker that the status and the graph follow', async () => {
    (getCodeIntelGraphs as ReturnType<typeof vi.fn>).mockResolvedValue(['app', 'lib']);
    (getCodeIntelSummary as ReturnType<typeof vi.fn>).mockResolvedValue({
      symbolCount: 5, edgeCount: 0, fileCount: 1, languages: {}, lastIndexedAt: null,
      indexedCommit: null, freshnessStatus: 'fresh',
    });
    await openBrowse();
    fireEvent.click(await screen.findByTestId('codegraph-toggle'));
    const pick = await screen.findByTestId('codegraph-repo') as HTMLSelectElement;
    expect(Array.from(pick.options).map((o) => o.value)).toEqual(['app', 'lib']);
    await waitFor(() => expect(getCodeIntelSummary).toHaveBeenCalledWith('SwarmAI', 'app'));
    expect(mockCodeGraph).toHaveBeenLastCalledWith(expect.objectContaining({ repo: 'app' }));
    fireEvent.change(pick, { target: { value: 'lib' } });
    await waitFor(() => expect(getCodeIntelSummary).toHaveBeenCalledWith('SwarmAI', 'lib'));
    expect(mockCodeGraph).toHaveBeenLastCalledWith(expect.objectContaining({ repo: 'lib' }));
    (getCodeIntelGraphs as ReturnType<typeof vi.fn>).mockResolvedValue([]);
  });

  it('a graph an older parser wrote reads "rebuilding for a new parser", not its age', async () => {
    (getCodeIntelSummary as ReturnType<typeof vi.fn>).mockResolvedValue({
      symbolCount: 10, edgeCount: 0, fileCount: 1, languages: {}, lastIndexedAt: null,
      indexedCommit: null, freshnessStatus: 'rebuilding',
    });
    await openBrowse();
    fireEvent.click(await screen.findByTestId('codegraph-toggle'));
    const age = await screen.findByTestId('codeintel-age');
    expect(age.textContent).toContain('rebuilding for a new parser');
    expect(age.textContent).not.toContain('never indexed');
  });

  it('hasSpecs → Repo documents is a collapsed disclosure; opening it lists tier 1 first and fetches a document on click', async () => {
    mockGetBrainDetail.mockResolvedValue({ ...DETAIL, hasSpecs: true });
    mockGetSpecs.mockResolvedValue({ available: true, repos: [{
      repo: 'acme', head: 'abc', api_contracts: [],
      docs: [
        { path: 'README.md', tier: 1, signals: ['root-readme'] },
        { path: 'docs/adr/0001.md', tier: 2, signals: ['numbered-adr'] },
        { path: 'ARCH.md', tier: 1, signals: ['architecture-doc'], flags: ['prompt_injection:x'] },
      ] }] });
    mockGetSpecDoc.mockResolvedValue('# Acme readme');
    await openBrowse();
    await screen.findByTestId('brainhub-specs-disclosure');
    expect(mockGetSpecs).not.toHaveBeenCalled();             // nothing fetched while collapsed
    fireEvent.click(screen.getByTestId('specs-toggle'));
    await waitFor(() => expect(screen.getAllByTestId('spec-doc').length).toBe(3));
    expect(screen.getByTestId('specs-toggle').textContent).toContain('2 to read first');
    const tier2 = screen.getByTestId('spec-tier-2');
    expect(tier2.hasAttribute('open')).toBe(false);           // design records wait behind disclosure
    expect(screen.getAllByLabelText('flagged').length).toBe(1);
    fireEvent.click(screen.getAllByTestId('spec-doc')[0]);
    await waitFor(() => expect(screen.getByTestId('spec-doc-view').textContent).toContain('# Acme readme'));
    expect(mockGetSpecDoc).toHaveBeenCalledWith('SwarmAI', 'acme', 'README.md');
  });

  it('a brain without a survey shows no Repo documents disclosure', async () => {
    mockGetBrainDetail.mockResolvedValue({ ...DETAIL, hasSpecs: false });
    await openBrowse();
    await screen.findByTestId('library-tree-mock');
    expect(screen.queryByTestId('brainhub-specs-disclosure')).toBeNull();
  });

  it('a local repository is listed with who added it, and Remove takes it back', async () => {
    const root = { path: '/Users/me/code/app', state: 'confirmed', source: 'new-brain', graphBuilt: false };
    mockGetLocalRoots.mockResolvedValue([root]);
    mockRemoveLocalRoot.mockResolvedValue([]);
    await openBrowse();
    const card = await screen.findByTestId('local-roots-card');
    expect(mockGetLocalRoots).toHaveBeenCalledWith('SwarmAI');
    expect(card.textContent).toContain('/Users/me/code/app');
    expect(card.textContent).toContain('added when this Brain was created');
    expect(card.textContent).toContain('building its code graph');
    expect(screen.queryByText('Confirm')).toBeNull();          // nothing to approve
    fireEvent.click(screen.getByTestId('local-root-remove'));
    expect(mockRemoveLocalRoot).toHaveBeenCalledWith('SwarmAI', '/Users/me/code/app');
    await waitFor(() => expect(screen.queryByTestId('local-roots-card')).toBeNull());
  });

  it('a refused Remove says why and keeps the repository listed', async () => {
    mockGetLocalRoots.mockResolvedValue([{ path: '/x', state: 'confirmed', source: 'agent', graphBuilt: true }]);
    mockRemoveLocalRoot.mockRejectedValue({ response: { data: { detail: 'managed on the desktop' } } });
    await openBrowse();
    expect((await screen.findByTestId('local-roots-card')).textContent).toContain('added by the agent');
    fireEvent.click(screen.getByTestId('local-root-remove'));
    await waitFor(() => expect(screen.getByTestId('local-roots-card').textContent)
      .toContain('managed on the desktop'));
    expect(screen.getByTestId('local-root')).toBeTruthy();
  });

  it('a brain with no local repositories shows no card', async () => {
    await openBrowse();
    await waitFor(() => expect(mockGetLocalRoots).toHaveBeenCalledWith('SwarmAI'));
    expect(screen.queryByTestId('local-roots-card')).toBeNull();
  });

  it('a brain with NO code_intel shows the tree only in Browse — no disclosure, no graph', async () => {
    mockGetBrainDetail.mockResolvedValue({ ...DETAIL, hasCodeIntel: false });
    await openBrowse();
    expect(screen.getByTestId('library-tree-mock')).toBeTruthy();
    expect(screen.queryByTestId('brainhub-codegraph-disclosure')).toBeNull();
    expect(screen.queryByTestId('code-graph-mock')).toBeNull();
  });

  // ── AC2: § Ontology RELOCATED into Overview (not rebuilt) ──
  it('AC2: the ontology/needs-you health strip is KEPT — relocated into Overview (default)', async () => {
    await openBrain();
    expect(screen.getByTestId('brainhub-healthstrip')).toBeTruthy();
  });
});

describe('BrainHub — detail search box (run_d0cd4414, AC7)', () => {
  async function openBrain() {
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-SwarmAI')).toBeTruthy());
    fireEvent.click(screen.getByTestId('dddcard-SwarmAI'));
    await waitFor(() => expect(screen.getByTestId('brainhub-brain')).toBeTruthy());
  }

  it('typing a query calls brainRecall + renders hits; clicking a hit dispatches swarm:open-file', async () => {
    mockBrainRecall.mockResolvedValue([
      { domain: 'ddd', title: 'TECH.md § Recall', source: 'Projects/SwarmAI/2-understanding/TECH.md', content: 'recall is pure-filesystem...' },
    ]);
    const openFileSpy = vi.fn();
    document.addEventListener('swarm:open-file', openFileSpy as EventListener);
    try {
      await openBrain();
      // the search row is present at the shell level (spans all sub-tabs)
      const input = screen.getByTestId('brainhub-search-input');
      // The search is debounced (350ms): pass that time with fake timers, so the test
      // does not depend on how fast the runner is. (Its CI failures with no recall
      // call were a mount-time reset wiping the query: see the test below.)
      vi.useFakeTimers();
      try {
        fireEvent.change(input, { target: { value: 'recall' } });
        expect(mockBrainRecall).not.toHaveBeenCalled();
        await act(async () => { await vi.advanceTimersByTimeAsync(350); });
      } finally {
        vi.useRealTimers();
      }
      // debounced → brainRecall fires with (name, q) and hits render
      expect(mockBrainRecall).toHaveBeenCalledWith('SwarmAI', 'recall');
      await waitFor(() => expect(screen.getByTestId('brainhub-search-results')).toBeTruthy());
      const hit = screen.getByTestId('brainhub-search-hit');
      expect(hit.textContent).toContain('TECH.md § Recall');
      // clicking a hit opens the file via swarm:open-file (shell-local openFile)
      fireEvent.click(hit);
      await waitFor(() => expect(openFileSpy).toHaveBeenCalled());
      const evt = openFileSpy.mock.calls[0][0] as CustomEvent<{ path: string }>;
      expect(evt.detail.path).toBe('Projects/SwarmAI/2-understanding/TECH.md');
    } finally {
      document.removeEventListener('swarm:open-file', openFileSpy as EventListener);
    }
  });

  // A query typed after the box appears but before its mount effects run is kept. On a
  // loaded CI runner the tab's commit and its passive effects can land in separate
  // tasks, so the test above could type in that window; a reset-on-[name] effect then
  // ran after onChange and wiped the query (no recall call). This test opens the
  // window on every run, so a mount-time reset turns it red.
  it('keeps a query typed before the search box mount effects have run', async () => {
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-SwarmAI')).toBeTruthy());
    let typedDuringCommit = false;
    treeCommit.run = () => {
      const input = document.querySelector<HTMLInputElement>('[data-testid="brainhub-search-input"]');
      if (!input || typedDuringCommit) return;
      typedDuringCommit = true;
      // a keystroke as the browser delivers it: the native value setter (so React's
      // value tracker sees the change) and an input event, NOT fireEvent: its act()
      // would nest inside this commit and React would drop that flush
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, 'recall');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    };
    try {
      fireEvent.click(screen.getByTestId('dddcard-SwarmAI'));
      await waitFor(() => expect(screen.getByTestId('brainhub-brain')).toBeTruthy());
    } finally {
      treeCommit.run = null;
    }
    expect(typedDuringCommit).toBe(true);
    expect(screen.getByTestId('brainhub-search-input')).toHaveValue('recall');
    await waitFor(() => expect(mockBrainRecall).toHaveBeenCalledWith('SwarmAI', 'recall'));
  });

  it('empty query renders NO results panel and makes NO recall call', async () => {
    await openBrain();
    expect(screen.getByTestId('brainhub-search-input')).toBeTruthy();
    // idle (empty q): no panel, no fetch
    expect(screen.queryByTestId('brainhub-search-results')).toBeNull();
    expect(mockBrainRecall).not.toHaveBeenCalled();
  });
});

describe('BrainHub — Overview §② Need-You + §③ core-doc cards + Weekly (run_6c68088f)', () => {
  async function openOverview(detailOverride?: Partial<BrainDetail>, galleryOverride?: BrainSummary[]) {
    if (galleryOverride) mockGetBrains.mockResolvedValue(galleryOverride);
    if (detailOverride) mockGetBrainDetail.mockResolvedValue({ ...DETAIL, ...detailOverride });
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-SwarmAI')).toBeTruthy());
    fireEvent.click(screen.getByTestId('dddcard-SwarmAI'));
    await waitFor(() => expect(screen.getByTestId('brainhub-overview')).toBeTruthy());
  }

  // AC4/AC5 — 4 core-doc cards + signal marking
  it('AC4: renders one card per canonical doc; clicking opens it in Canvas', async () => {
    const openFile = vi.fn();
    document.addEventListener('swarm:open-file', openFile as EventListener);
    // DETAIL knowledge section has only TECH.md member by default — give it all 4
    const members = [
      { path: '2-understanding/PRODUCT.md', gitStatus: 'clean', mtime: '5d ago', entryCount: 10 },
      { path: '2-understanding/TECH.md', gitStatus: 'modified', mtime: '2h ago', entryCount: 40 },
      { path: '2-understanding/IMPROVEMENT.md', gitStatus: 'clean', mtime: '1d ago', entryCount: 25 },
      { path: '2-understanding/PROJECT.md', gitStatus: 'clean', mtime: '3h ago', entryCount: 8 },
    ];
    const sections = DETAIL.sections.map((s) => s.key === 'knowledge' ? { ...s, members } : s);
    await openOverview({ sections });
    expect(screen.getByTestId('coredoc-PRODUCT.md')).toBeTruthy();
    expect(screen.getByTestId('coredoc-TECH.md')).toBeTruthy();
    expect(screen.getByTestId('coredoc-IMPROVEMENT.md')).toBeTruthy();
    expect(screen.getByTestId('coredoc-PROJECT.md')).toBeTruthy();
    fireEvent.click(screen.getByTestId('coredoc-TECH.md'));
    await waitFor(() => expect(openFile).toHaveBeenCalled());
    const evt = openFile.mock.calls[0][0] as CustomEvent<{ path: string }>;
    expect(evt.detail.path).toBe('Projects/SwarmAI/2-understanding/TECH.md');
    document.removeEventListener('swarm:open-file', openFile as EventListener);
  });

  it('AC5: a doc CDF wrote into this week is visually marked (TECH.md has a new entry)', async () => {
    // KNOWLEDGE has a TECH.md entry this week → TECH.md card marked
    await openOverview();
    expect(mockGetKnowledge).toHaveBeenCalledWith('SwarmAI', 'week');
    // DETAIL default knowledge members = only TECH.md
    expect(screen.getByTestId('coredoc-mark-TECH.md')).toBeTruthy();
  });

  // AC7 — Weekly Report, current-DDD-only, in-overlay (no file)
  it('AC7: [Weekly Report] toggles a current-DDD panel; no file (no swarm:open-file)', async () => {
    const openFile = vi.fn();
    document.addEventListener('swarm:open-file', openFile as EventListener);
    await openOverview();
    expect(screen.queryByTestId('brainhub-weekly-panel')).toBeNull();
    fireEvent.click(screen.getByTestId('coredocs-weekly'));
    await waitFor(() => expect(screen.getByTestId('brainhub-weekly-panel')).toBeTruthy());
    // it's the current DDD only, NOT a file open; no section-trust line
    expect(screen.getByTestId('brainhub-weekly-panel').textContent).toContain('SwarmAI');
    expect(screen.queryByTestId('weekly-trust-dist')).toBeNull();
    expect(openFile).not.toHaveBeenCalled();
    document.removeEventListener('swarm:open-file', openFile as EventListener);
  });
});

describe('BrainHub — a wall card opens its brain (run_d0cd4414, was AC6 hero)', () => {
  it('clicking the SwarmAI card (self, first in the wall) opens its brain view', async () => {
    // R27 migration: the full-density pinned HERO is gone. SwarmAI is now a normal
    // (self-marked) compact card in the flat wall; clicking it still opens the brain.
    mockGetPinned.mockReturnValue(['SwarmAI']);
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('brainhub-card-wall')).toBeTruthy());
    expect(screen.queryByTestId('brainhub-pinned-row')).toBeNull();  // hero gone
    fireEvent.click(screen.getByTestId('dddcard-SwarmAI'));
    await waitFor(() => expect(screen.getByTestId('brainhub-brain')).toBeTruthy());
  });
});


// BrainHubDemoOverlay (AC5) describe removed 2026-08-04 (M5): the legacy overlay
// wrapper was deleted — brain-hub renders through the OverlayHost registry now
// (overlaySurfaces registers `brain-hub` → <BrainHub/>). The "renders the real
// BrainHub, not an iframe" guarantee is covered by the Gallery/Brain-view blocks
// above (they render <BrainHub/> directly) + OverlayHost.test (mount/geometry).

describe('BrainHub — What it learned tab (design 2026-10-30-brain-change-feed)', () => {
  it('the tab shows what the Brain learned from its knowledge records, with no count badge', async () => {
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-SwarmAI')).toBeTruthy());
    fireEvent.click(screen.getByTestId('dddcard-SwarmAI'));
    await waitFor(() => expect(screen.getByTestId('brainhub-tab-reflect')).toBeTruthy());
    // what it learned asks nothing of the person: no count on its tab
    expect(screen.queryByTestId('brainhub-tab-reflect-count')).toBeNull();
    fireEvent.click(screen.getByTestId('brainhub-tab-reflect'));
    await waitFor(() => expect(screen.getByTestId('brainhub-learned')).toBeTruthy());
    expect(screen.getAllByTestId('learned-entry-title').map((e) => e.textContent)).toEqual(['Ship repos as a thin bundle']);
    expect(screen.queryByTestId('brainhub-review')).toBeNull();
  });
});

describe('BrainHub — Distribute tab (Run 3, AC4)', () => {
  async function openDistribute() {
    const view = render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-SwarmAI')).toBeTruthy());
    fireEvent.click(screen.getByTestId('dddcard-SwarmAI'));
    await waitFor(() => expect(screen.getByTestId('brainhub-tab-distribute')).toBeTruthy());
    fireEvent.click(screen.getByTestId('brainhub-tab-distribute'));
    await waitFor(() => expect(screen.getByTestId('brainhub-distribute')).toBeTruthy());
    return view;
  }

  it('renders declared targets for a distributable brain', async () => {
    await openDistribute();
    const rows = screen.getAllByTestId('distribute-target-row');
    expect(rows.length).toBe(1);
    expect(rows[0].textContent).toContain('open-plugin');
  });

  // ── run_8d2ec26c AC1: per-target repo-TYPE mapping (read-only, derived in-UI) ──
  it('AC1: each target row shows its repo-TYPE label derived from (target, visibility)', async () => {
    mockGetDistribution.mockResolvedValue({
      declared_targets: ['aim-capabilities', 'open-plugin'], visibility: 'internal',
      distributable: true, declared: true, warnings: [],
      has_output: false, output_path: null, last_distribute_time: null,
      source_changed_since: false,
    });
    await openDistribute();
    const rows = screen.getAllByTestId('distribute-target-row');
    expect(rows.length).toBe(2);
    const all = rows.map((r) => r.textContent ?? '').join(' | ');
    // aim-capabilities → internal git package; open-plugin → external GitHub repo
    expect(all).toContain('internal git package');
    expect(all).toContain('external GitHub repo');
  });

  it('F2: null source_changed_since renders "freshness unknown", NOT "up to date"', async () => {
    // The tristate null (uncommitted output) must never fall into the "up to date"
    // branch — that was the exact re-buried-bug Gate-1 flagged. Spec-review gap-fix.
    mockGetDistribution.mockResolvedValue({
      declared_targets: ['open-plugin'], visibility: 'internal',
      distributable: true, declared: true, warnings: [],
      has_output: true, output_path: 'distribute', last_distribute_time: '2026-07-30T00:00:00+00:00',
      source_changed_since: null,
    });
    await openDistribute();
    const row = screen.getByTestId('distribute-target-row');
    expect(row.textContent).toContain('freshness unknown');
    expect(row.textContent).not.toContain('up to date');
  });

  it('shows honest not-distributable state (no fabricated targets)', async () => {
    mockGetDistribution.mockResolvedValue({
      declared_targets: [], visibility: 'internal',
      distributable: false, declared: false, warnings: [],
      has_output: false, output_path: null, last_distribute_time: null,
      source_changed_since: false,
    });
    await openDistribute();
    expect(screen.getByTestId('distribute-not-distributable')).toBeTruthy();
    expect(screen.queryByTestId('distribute-target-row')).toBeNull();
  });

  it('[Distribute a brain] copies the chat command, does NOT auto-run (HITL)', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    await openDistribute();
    fireEvent.click(screen.getByTestId('distribute-button'));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('distribute this ddd: SwarmAI'));
    // No server-side distribute call exists — the button only surfaces the command.
  });

  it('[Distribute a brain] a clipboard answer after unmount starts no reset timer', async () => {
    let answer: (value?: unknown) => void = () => {};
    const writeText = vi.fn(() => new Promise((r) => { answer = r; }));
    Object.assign(navigator, { clipboard: { writeText } });
    const view = await openDistribute();
    const set = vi.spyOn(globalThis, 'setTimeout');
    try {
      fireEvent.click(screen.getByTestId('distribute-button'));
      await waitFor(() => expect(writeText).toHaveBeenCalled());
      view.unmount();
      answer();
      await Promise.resolve();
      await Promise.resolve();
      expect(set.mock.calls.some((c) => c[1] === 2000 || c[1] === 2500)).toBe(false);
    } finally {
      set.mockRestore();
    }
  });

  it('[Distribute a brain] the "copied" reset is cleared when the panel unmounts', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    const view = await openDistribute();
    const set = vi.spyOn(globalThis, 'setTimeout');
    const clear = vi.spyOn(globalThis, 'clearTimeout');
    try {
      fireEvent.click(screen.getByTestId('distribute-button'));
      await waitFor(() => expect(set.mock.calls.some((c) => c[1] === 2000)).toBe(true));
      const timer = set.mock.results[set.mock.calls.findIndex((c) => c[1] === 2000)].value;
      view.unmount();
      expect(clear).toHaveBeenCalledWith(timer);
    } finally {
      set.mockRestore();
      clear.mockRestore();
    }
  });

  // ── Run 3 enrichment (run_037ecbfb) — guided steps + Open-aim.json ────────────
  it('AC2: a distributable brain shows Step 2 (confirm) + Step 3 (run) guided headers', async () => {
    await openDistribute();  // default fixture: distributable, open-plugin
    // distribute-step is a shared get-ALL marker (3 headers reuse it) → getAllByTestId;
    // data-step disambiguates a specific header (avoids the singular-getByTestId trap).
    const steps = screen.getAllByTestId('distribute-step');
    expect(steps.map((s) => s.getAttribute('data-step'))).toEqual(['2', '3']);
    expect(steps.some((s) => (s.textContent ?? '').includes('Step 2'))).toBe(true);
    expect(steps.some((s) => (s.textContent ?? '').includes('Step 3'))).toBe(true);
  });

  it('AC1: a NEVER-declared brain shows Step 1 (declare reach), not a re-declare label', async () => {
    mockGetDistribution.mockResolvedValue({
      declared_targets: [], visibility: 'internal', distributable: false, declared: false,
      warnings: [], has_output: false, output_path: null, last_distribute_time: null, source_changed_since: false,
    });
    await openDistribute();
    const step = screen.getByTestId('distribute-step');
    expect(step.textContent).toContain('Step 1');
    expect(screen.queryByTestId('distribute-redeclare')).toBeNull();  // not the orphaned label
  });

  it('AC5/Gate-1: an ORPHANED brain (has_output && !distributable) is labeled re-declare, NOT "Step 1"', async () => {
    // reach was declared + distributed once, then the block removed → the step header
    // must NOT lie "Step 1 · declare reach" above the orphaned-output warning.
    mockGetDistribution.mockResolvedValue({
      declared_targets: [], visibility: 'internal', distributable: false, declared: false,
      warnings: [], has_output: true, output_path: 'distribute', last_distribute_time: '2026-07-30T00:00:00+00:00',
      source_changed_since: null,
    });
    await openDistribute();
    expect(screen.getByTestId('distribute-redeclare')).toBeTruthy();
    // the honest orphaned warning is still shown, and NO plain "Step 1" header
    expect(screen.getByTestId('distribute-stale-output')).toBeTruthy();
    const step = screen.queryByTestId('distribute-step');
    expect(step?.textContent ?? '').not.toContain('Step 1');
  });

  it('AC3/AC4: [Open aim.json] on the not-declared branch closes overlay THEN opens Projects/<name>/aim.json in Canvas', async () => {
    mockGetDistribution.mockResolvedValue({
      declared_targets: [], visibility: 'internal', distributable: false, declared: false,
      warnings: [], has_output: false, output_path: null, last_distribute_time: null, source_changed_since: false,
    });
    const seq: string[] = [];
    const onRequestClose = vi.fn(() => seq.push('close'));
    const openEvents: CustomEvent[] = [];
    const onOpen = (e: Event) => { seq.push('open'); openEvents.push(e as CustomEvent); };
    document.addEventListener('swarm:open-file', onOpen);
    try {
      render(<BrainHub defaultView="brain" onRequestClose={onRequestClose} />);
      await waitFor(() => expect(screen.getByTestId('dddcard-SwarmAI')).toBeTruthy());
      fireEvent.click(screen.getByTestId('dddcard-SwarmAI'));
      await waitFor(() => expect(screen.getByTestId('brainhub-tab-distribute')).toBeTruthy());
      fireEvent.click(screen.getByTestId('brainhub-tab-distribute'));
      await waitFor(() => expect(screen.getByTestId('brainhub-distribute')).toBeTruthy());
      fireEvent.click(screen.getByTestId('distribute-open-aim'));
      await waitFor(() => expect(openEvents.length).toBe(1));
      // aim.json is PROJECT-relative → needs the Projects/<name>/ prefix (BrainView shape)
      expect(openEvents[0].detail.path).toBe('Projects/SwarmAI/aim.json');
      expect(seq).toEqual(['close', 'open']);
    } finally {
      document.removeEventListener('swarm:open-file', onOpen);
    }
  });

  // ── run_8d2ec26c AC2: [Edit aim.json] on the DISTRIBUTABLE branch ──────────────
  // R27 migration: the old test below asserted the distributable branch had NO edit
  // affordance. Plan A adds one (distinct testid distribute-edit-aim) so an owner can
  // tweak declared reach without leaving the panel. distribute-open-aim STAYS exclusive
  // to the not-distributable branch (its label/purpose differs: "declare" vs "edit").
  it('AC2: the DISTRIBUTABLE branch has [Edit aim.json] (distribute-edit-aim), NOT distribute-open-aim', async () => {
    await openDistribute();  // distributable fixture
    expect(screen.getByTestId('distribute-edit-aim')).toBeTruthy();
    expect(screen.queryByTestId('distribute-open-aim')).toBeNull();  // that id stays not-distributable-only
  });

  it('AC2: [Edit aim.json] on distributable closes overlay THEN opens Projects/<name>/aim.json', async () => {
    const seq: string[] = [];
    const onRequestClose = vi.fn(() => seq.push('close'));
    const openEvents: CustomEvent[] = [];
    const onOpen = (e: Event) => { seq.push('open'); openEvents.push(e as CustomEvent); };
    document.addEventListener('swarm:open-file', onOpen);
    try {
      render(<BrainHub defaultView="brain" onRequestClose={onRequestClose} />);  // default fixture = distributable
      await waitFor(() => expect(screen.getByTestId('dddcard-SwarmAI')).toBeTruthy());
      fireEvent.click(screen.getByTestId('dddcard-SwarmAI'));
      await waitFor(() => expect(screen.getByTestId('brainhub-tab-distribute')).toBeTruthy());
      fireEvent.click(screen.getByTestId('brainhub-tab-distribute'));
      await waitFor(() => expect(screen.getByTestId('distribute-edit-aim')).toBeTruthy());
      fireEvent.click(screen.getByTestId('distribute-edit-aim'));
      await waitFor(() => expect(openEvents.length).toBe(1));
      expect(openEvents[0].detail.path).toBe('Projects/SwarmAI/aim.json');
      expect(seq).toEqual(['close', 'open']);
    } finally {
      document.removeEventListener('swarm:open-file', onOpen);
    }
  });

  // ── run_8d2ec26c AC3: collapsed "How distribution works" guideline ────────────
  it('AC3: guideline is collapsed by default and expands on click (flow + emit≠publish + mapping)', async () => {
    await openDistribute();
    const toggle = screen.getByTestId('distribute-guideline-toggle');
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect(screen.queryByTestId('distribute-guideline-body')).toBeNull();  // collapsed → no body
    fireEvent.click(toggle);
    await waitFor(() => expect(screen.getByTestId('distribute-guideline-body')).toBeTruthy());
    const body = screen.getByTestId('distribute-guideline-body').textContent ?? '';
    expect(body).toContain('emit');       // emit ≠ publish rule
    expect(body).toContain('internal git package');  // target→repo mapping legend
    expect(screen.getByTestId('distribute-cloud-unsupported').textContent).toContain('not supported yet');
    expect(body.toLowerCase()).toContain('step');     // the 3-step flow
  });

  // Gate-2 meta-review MED: the guideline legend must be RENDERED FROM the same
  // TARGET_REPO_MAP the per-row label uses — no drift between the two. Assert the
  // legend row for a known target carries the SAME label the row does (single source).
  it('AC3: guideline mapping legend is derived from the same source as the row label (no drift)', async () => {
    mockGetDistribution.mockResolvedValue({
      declared_targets: ['aim-capabilities'], visibility: 'internal',
      distributable: true, declared: true, warnings: [],
      has_output: false, output_path: null, last_distribute_time: null,
      source_changed_since: false,
    });
    await openDistribute();
    const rowLabel = screen.getByTestId('distribute-target-row').textContent ?? '';
    fireEvent.click(screen.getByTestId('distribute-guideline-toggle'));
    await waitFor(() => expect(screen.getByTestId('distribute-guideline-body')).toBeTruthy());
    const legend = screen.getByTestId('distribute-guideline-body').textContent ?? '';
    // both the row and the legend say "internal git package" for aim-capabilities —
    // if TARGET_REPO_MAP changes, BOTH move together (they read the same map).
    expect(rowLabel).toContain('internal git package');
    expect(legend).toContain('internal git package');
    expect(legend).toContain('aim-capabilities');
    expect(legend).toContain('open-plugin');  // legend lists ALL known targets, not just declared
  });
});

describe('BrainHub — Detail HealthStrip (design 2026-08-04)', () => {
  async function openBrain() {
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-SwarmAI')).toBeTruthy());
    fireEvent.click(screen.getByTestId('dddcard-SwarmAI'));
    await waitFor(() => expect(screen.getByTestId('brainhub-brain')).toBeTruthy());
  }

  it('renders the redesigned body: verdict + full ontology + facts, but NOT needs-you (moved to §②)', async () => {
    // run_115aa182: the §① strip is ontologyOnly — its own needs-you block is
    // suppressed so it doesn't duplicate the dedicated §② NeedYouBlock. Verdict dot
    // (header) + ontology + Trust/Activity facts stay; ddd-needs-you is GONE here.
    await openBrain();
    await waitFor(() => expect(screen.getByTestId('brainhub-healthstrip')).toBeTruthy());
    const strip = screen.getByTestId('brainhub-healthstrip');
    expect(strip.querySelector('[data-testid="ddd-verdict"]')).toBeTruthy();
    expect(strip.querySelector('[data-testid="ddd-needs-you"]')).toBeNull();  // moved to §②
    expect(strip.querySelector('[data-testid="ddd-fact-trust"]')).toBeNull();
    expect(strip.querySelector('[data-testid="ddd-fact-activity"]')).toBeTruthy();
  });

  it('verdict dot reads pending only (needs decision when escalations > 0), NOT "healthy"', async () => {
    await openBrain();
    const strip = await screen.findByTestId('brainhub-healthstrip');
    const v = strip.querySelector('[data-testid="ddd-verdict"]');
    // DETAIL fixture has escalationPending=2 → needs decision
    expect(v?.textContent?.toLowerCase()).toMatch(/needs decision|decision/i);
    expect(v?.textContent?.toLowerCase()).not.toContain('healthy');
  });

  it('NO needs-you block in the Brain (DDD) tab: the ontology strip has none, and no upkeep block', async () => {
    await openBrain();
    await waitFor(() => expect(screen.getByTestId('brainhub-overview')).toBeTruthy());
    expect(screen.queryAllByTestId('ddd-needs-you')).toHaveLength(0);
    expect(screen.queryAllByTestId('brainhub-needyou')).toHaveLength(0);
    expect(screen.queryAllByTestId('brainhub-upkeep')).toHaveLength(0);
  });

  it('diagnostics WALL is deleted (no per-section score dump)', async () => {
    await openBrain();
    await waitFor(() => expect(screen.getByTestId('brainhub-healthstrip')).toBeTruthy());
    expect(screen.queryByTestId('health-diagnostics')).toBeNull();
  });

  it('renders NOTHING when health is undefined (daemon-skew guard)', async () => {
    const { health: _omit, ...noHealth } = DETAIL;
    mockGetBrainDetail.mockResolvedValueOnce(noHealth);
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-SwarmAI')).toBeTruthy());
    fireEvent.click(screen.getByTestId('dddcard-SwarmAI'));
    await waitFor(() => expect(screen.getByTestId('brainhub-brain')).toBeTruthy());
    expect(screen.queryByTestId('brainhub-healthstrip')).toBeNull();
  });

  it('renders NOTHING (no crash) when health is a PARTIAL object missing escalationPending (O023 boundary, Gate-2 MED)', async () => {
    // A partial/old daemon could send `health` present but the required `escalationPending`
    // field absent — a wire-type violation the runtime must survive, not TypeError.
    mockGetBrainDetail.mockResolvedValueOnce({ ...DETAIL, health: {} as BrainDetail['health'] });
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-SwarmAI')).toBeTruthy());
    fireEvent.click(screen.getByTestId('dddcard-SwarmAI'));
    await waitFor(() => expect(screen.getByTestId('brainhub-brain')).toBeTruthy());
    expect(screen.queryByTestId('brainhub-healthstrip')).toBeNull();
  });
});


// ── the built-in General Brain (design 2026-10-29-default-brains-and-project-agent-standard) ──

const GENERAL = { name: 'General', description: 'General research, reports and answers that belong to no project',
  library: { files: 52, bytes: 812345 }, projectAgentStatus: 'invalid', shadowed: false };

describe('BrainHub — the built-in General Brain', () => {
  it('is the second card, after SwarmAI, and says when its Runner Agent has problems (F1)', async () => {
    mockGetPinned.mockReturnValue(['SwarmAI']);
    mockGetGeneral.mockReturnValue(GENERAL);
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-builtin-general')).toBeTruthy());
    // the two built-in Brains in their own row, SwarmAI first; the person's own after
    const builtIn = [...screen.getByTestId('brainhub-builtin-wall').children].map((c) => c.getAttribute('data-testid'));
    expect(builtIn).toEqual(['hub-card-SwarmAI', 'hub-card-builtin-general']);
    const own = [...screen.getByTestId('brainhub-card-wall').children].map((c) => c.getAttribute('data-testid'));
    expect(own).toEqual(['hub-card-AIDLC']);
    expect(screen.getByTestId('hub-signal-builtin-general').textContent).toBe('Runner Agent has problems');
    expect(screen.getByTestId('hub-signal-builtin-general').getAttribute('data-tone')).toBe('review');
    expect(screen.queryByTestId('hub-runner')).toBeNull();             // the old footer entry is gone
  });

  it('opens its own page: no DDD tabs, no request for /brains/General (F3)', async () => {
    mockGetGeneral.mockReturnValue(GENERAL);
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-builtin-general')).toBeTruthy());
    fireEvent.click(screen.getByTestId('dddcard-builtin-general'));
    await waitFor(() => expect(screen.getByTestId('general-brain')).toBeTruthy());
    expect(screen.getByTestId('general-library-count').textContent).toContain('52 Markdown documents');
    expect(screen.queryByTestId('brainhub-breadcrumb')).toBeNull();
    expect(mockGetBrainDetail).not.toHaveBeenCalledWith('General');
    fireEvent.click(screen.getByTestId('general-back'));
    await waitFor(() => expect(screen.getByTestId('brainhub-card-wall')).toBeTruthy());
  });

  it('a Projects/ Brain with the same name keeps its own detail page (F3)', async () => {
    mockGetBrains.mockResolvedValue([...GALLERY, { ...GALLERY[1], name: 'General' }]);
    mockGetGeneral.mockReturnValue({ ...GENERAL, shadowed: true });
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-General')).toBeTruthy());
    fireEvent.click(screen.getByTestId('dddcard-General'));
    await waitFor(() => expect(screen.getByTestId('brainhub-breadcrumb').textContent).toContain('General'));
    expect(mockGetBrainDetail).toHaveBeenCalledWith('General');
    expect(screen.queryByTestId('general-brain')).toBeNull();
  });

  it('show-brain-hub with the exact name General opens its page, also as a target recorded before mount', async () => {
    mockGetGeneral.mockReturnValue(GENERAL);
    const { unmount } = render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-builtin-general')).toBeTruthy());
    window.dispatchEvent(new CustomEvent('swarm:show-brain-hub', { detail: { brain: 'General' } }));
    await waitFor(() => expect(screen.getByTestId('general-brain')).toBeTruthy());
    expect(mockGetBrainDetail).not.toHaveBeenCalledWith('General');
    unmount();
    const { setOverlayTarget } = await import('../../utils/overlayTarget');
    setOverlayTarget('brain-hub', 'General');
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('general-brain')).toBeTruthy());
  });

  it('its page is the way to its knowledge: the Library overlay', async () => {
    mockGetGeneral.mockReturnValue(GENERAL);
    const openLibrary = vi.fn();
    render(<BrainHub defaultView="brain" onOpenLibrary={openLibrary} />);
    await waitFor(() => expect(screen.getByTestId('dddcard-builtin-general')).toBeTruthy());
    fireEvent.click(screen.getByTestId('dddcard-builtin-general'));
    await waitFor(() => expect(screen.getByTestId('general-open-library')).toBeTruthy());
    fireEvent.click(screen.getByTestId('general-open-library'));
    expect(openLibrary).toHaveBeenCalledTimes(1);
  });

  it('its page tells loading and a failed read apart from a missing Runner Agent', async () => {
    mockGetGeneral.mockReturnValue(GENERAL);
    const refetch = vi.fn();
    mockRunner.mockReturnValue({ data: undefined, isLoading: true });
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-builtin-general')).toBeTruthy());
    fireEvent.click(screen.getByTestId('dddcard-builtin-general'));
    await waitFor(() => expect(screen.getByTestId('general-agent-loading')).toBeTruthy());
    expect(screen.queryByTestId('general-no-agent')).toBeNull();
    mockRunner.mockReturnValue({ data: undefined, isError: true, refetch });
    fireEvent.click(screen.getByTestId('general-back'));
    await waitFor(() => expect(screen.getByTestId('dddcard-builtin-general')).toBeTruthy());
    fireEvent.click(screen.getByTestId('dddcard-builtin-general'));
    await waitFor(() => expect(screen.getByTestId('general-agent-error')).toBeTruthy());
    fireEvent.click(screen.getByTestId('general-agent-retry'));
    expect(refetch).toHaveBeenCalled();
  });

  it('counts itself among the Brains, and a Projects/ Brain carrying its name is told to rename', async () => {
    mockGetBrains.mockResolvedValue([...GALLERY, { ...GALLERY[1], name: 'general', health: { ...GALLERY[1].health, pending: 0 }, pendingBySource: {} }]);
    mockGetGeneral.mockReturnValue({ ...GENERAL, shadowed: true });
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-general')).toBeTruthy());
    expect(screen.getByTestId('hub-count').textContent).toBe('4 Brains');
    expect(screen.getByTestId('hub-signal-general').textContent).toContain('built-in name General');
    expect(screen.getByTestId('hub-signal-AIDLC').textContent).not.toContain('built-in name');
  });

  it('its Runner Agent is never a Need You row: the agent fixes it (F2)', async () => {
    mockGetGeneral.mockReturnValue(GENERAL);
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-builtin-general')).toBeTruthy());
    expect(screen.queryByTestId('hub-chip-agent')).toBeNull();
    expect(screen.queryByTestId('hub-need-builtin-general-agent')).toBeNull();
  });

  it('without a Runner Agent the card warns: a task that belongs to no Brain cannot go out', async () => {
    mockGetGeneral.mockReturnValue({ ...GENERAL, projectAgentStatus: null });
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('hub-signal-builtin-general').textContent).toBe('No Runner Agent yet'));
    expect(screen.getByTestId('hub-signal-builtin-general').getAttribute('data-tone')).toBe('review');
  });

  it('a confirmed Runner Agent waits on nobody: no status on its card, no open item', async () => {
    mockGetGeneral.mockReturnValue({ ...GENERAL, projectAgentStatus: 'ready' });
    render(<BrainHub defaultView="brain" />);
    await waitFor(() => expect(screen.getByTestId('dddcard-builtin-general')).toBeTruthy());
    expect(screen.queryByTestId('hub-signal-builtin-general')).toBeNull();
    fireEvent.click(screen.getByTestId('hub-needs-toggle'));       // AIDLC's escalations keep the band
    await waitFor(() => expect(screen.getByTestId('hub-needs')).toBeTruthy());
    expect(screen.queryByTestId('hub-need-builtin-general-agent')).toBeNull();
  });
});
