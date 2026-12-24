/**
 * The plan card in a chat and its graph (design docs/design/2026-11-30-plan-dag-in-chat.md
 * §4.3-4.7, §6.1 V11 and V14). Questions:
 *  - V11: is amber only on the package that waits on the person (its ring, its word,
 *    its dot) and on the verdict line, never on a package the agent handles
 *    (``needs_answer`` / ``awaiting`` it answers for), the "sent before upstream" mark or
 *    the exception row? Does a sent node open its big card with the plan's sent
 *    dispatches in the graph's order, an unsent one its task? Does a read-only preview
 *    show no footer buttons, and a plan that cannot be read its title and what was sent?
 *  - V14: does a re-render that changes no structure never run the layout again, and a
 *    streamed token never render the card again?
 *  - a node narrower than 100px: its id and a state glyph only; a long chain folds only
 *    what was done when the graph mounted.
 */
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import i18n from '../../../../i18n';
import { swarmOutService, type DispatchPlanPackage, type DispatchPlanView, type SwarmOutRun } from '../../../../services/swarmOut';
import type { SwarmOutPlanContent } from '../../../../types';
import { _resetSharedPolls } from '../../../../components/swarm-out/runsPoll';
import * as poll from '../../../../components/swarm-out/runsPoll';
import * as layout from '../../../../components/swarm-out/planLayout';
import { PlanGraph } from '../../../../components/swarm-out/PlanGraph';
import { ReadOnlyContext } from '../../readOnlyContext';
import { PlanCard } from '../PlanCard';

const overlays: { id: string; order: string[]; places?: Map<string, { plan: string; wp: string }> }[] = [];
vi.mock('../../../../components/swarm-out/RunOverlay', () => ({
  RunOverlay: (p: { id: string; order: string[]; places?: Map<string, { plan: string; wp: string }> }) => {
    overlays.push(p);
    return <div data-testid="run-overlay" data-id={p.id} />;
  },
}));
vi.mock('../../../../services/swarmOut', () => ({
  swarmOutService: { runs: vi.fn(), plans: vi.fn(), fleet: vi.fn(), swarmRun: vi.fn() },
}));
vi.mock('../../../../components/swarm-out/planLayout', async (orig) => {
  const m = await orig<typeof import('../../../../components/swarm-out/planLayout')>();
  return { ...m, planLayout: vi.fn(m.planLayout) };
});
vi.mock('../../../../components/swarm-out/runsPoll', async (orig) => {
  const m = await orig<typeof import('../../../../components/swarm-out/runsPoll')>();
  return { ...m, usePlanView: vi.fn(m.usePlanView) };
});

const svc = vi.mocked(swarmOutService);
const SID = 's-abc123';
const PID = 'pl_b009c299';
const did = (n: number) => `so_${String(n).padStart(12, '0')}`;

beforeAll(async () => { await i18n.changeLanguage('en'); });
beforeEach(() => {
  vi.clearAllMocks();
  overlays.length = 0;
  _resetSharedPolls();
});

function pkg(wp: string, over: Partial<DispatchPlanPackage>): DispatchPlanPackage {
  return { wp, title: `title of ${wp}`, after: [], layer: 0, dispatches: 1, sent: true, state: 'sent', seconds: 1080, ...over };
}

/** The mock's case 2 and two packages the agent handles. */
function plan(over: Partial<DispatchPlanView> = {}): DispatchPlanView {
  const packages = [
    pkg('W1', { state: 'done', stage: 'accepted', dispatch_id: did(1), seconds: 2520 }),
    pkg('W2', { stage: 'needs_answer', dispatch_id: did(2) }),
    pkg('W3', { after: ['W1', 'W2'], layer: 1, sent: false, state: 'waiting', waits_for: ['W2'], dispatches: 0, seconds: null,
      task: 'run the restart regression', acceptance: 'two tests, one red without W2' }),
    pkg('W4', { stage: 'running', dispatch_id: did(4) }),
    pkg('W5', { after: ['W4'], layer: 1, sent: false, state: 'waiting', waits_for: ['W4'], dispatches: 0, seconds: null }),
    pkg('W6', { after: ['W1'], layer: 1, stage: 'awaiting', dispatch_id: did(6), early: ['W1'] }),
    pkg('W7', { stage: 'needs_answer', dispatch_id: did(7) }),
  ];
  return { kind: 'plan', plan: PID, title: 'Trust boundary r6', owner: SID, done: false, ready: [], notes: [], text: '',
    layers: [['W1', 'W2', 'W4', 'W7'], ['W3', 'W5', 'W6']], longest: { chain: [], seconds: 4320 }, packages, ...over };
}

function row(id: string, over: Partial<SwarmOutRun> = {}): SwarmOutRun {
  return { dispatch_id: id, hive_id: 'h1', hive: 'explorer', session_id: `hs-${id}`, title: id, origin: 'swarm-out',
    sent_at: new Date().toISOString(), state: 'running', stage: 'running', actions: [], result: null, dispatched_from: SID,
    needs_person: false, ...over } as SwarmOutRun;
}

const ROWS = () => [
  row(did(1), { state: 'stopped', stage: 'accepted' }),
  row(did(2), { state: 'waiting', stage: 'needs_answer', needs_person: true }),    // waits on the person
  row(did(4)),
  row(did(6), { state: 'stopped', stage: 'awaiting', needs_person: false }),       // the agent judges it
  row(did(7), { state: 'waiting', stage: 'needs_answer', needs_person: false }),   // the agent answers it
];

function block(over: Partial<SwarmOutPlanContent> = {}): SwarmOutPlanContent {
  return { type: 'swarm_out_plan', cardId: 'pc_5d1e0a9c3b72', planId: PID, title: 'Trust boundary r6', did: 'sent',
    sent: [{ wp: 'W2', dispatchId: did(2), attempt: 1 }, { wp: 'W4', dispatchId: did(4), attempt: 1 }],
    notSent: [], dirty: [{ wp: 'W4', count: 2 }], compact: false, at: '2026-11-30T15:20:04+08:00', ...over };
}

async function shown(b = block(), opts: { readOnly?: boolean } = {}) {
  svc.plans.mockResolvedValue([plan()]);
  svc.runs.mockResolvedValue({ runs: ROWS(), asks: [], answered: [] } as never);
  const ui = render(<ReadOnlyContext.Provider value={!!opts.readOnly}><PlanCard block={b} sessionId={SID} /></ReadOnlyContext.Provider>);
  await screen.findByTestId('so-plan-graph');
  await waitFor(() => expect(screen.getAllByTestId('so-plan-pkg').filter((e) => e.dataset.you)).toHaveLength(1));
  return ui;
}

const node = (wp: string) => screen.getAllByTestId('so-plan-pkg').find((e) => e.dataset.wp === wp) as HTMLElement;

describe('PlanCard (V11)', () => {
  it('turns amber only for the package that waits on the person', async () => {
    const { container } = await shown();
    expect(svc.plans).toHaveBeenCalledWith({ plan: PID });
    expect(screen.getAllByTestId('so-plan-pkg').filter((e) => e.dataset.you).map((e) => e.dataset.wp)).toEqual(['W2']);
    expect(node('W2').className).toContain('so-pg-node--you');
    const verdict = screen.getByTestId('plan-card-verdict');
    expect(verdict.dataset.kind).toBe('you');
    expect(verdict.textContent).toBe('W2 waits for you');
    // the agent's own waits run blue with a muted word: never amber
    for (const wp of ['W6', 'W7']) {
      expect(within(node(wp)).getByTestId('so-pg-word').dataset.tone).toBe('muted');
      expect(within(node(wp)).getByTestId('so-plan-dot').dataset.dot).toBe('busy');
    }
    expect(within(node('W7')).getByTestId('so-pg-word').textContent).toBe('Being answered');
    // every amber thing on the card: W2's dot and word, and the verdict
    const amber = [...container.querySelectorAll<HTMLElement>('[style]')]
      .filter((e) => (e.getAttribute('style') ?? '').includes('--color-status-warning'));
    expect(amber).toHaveLength(3);
    expect(amber.every((e) => node('W2').contains(e) || e === verdict)).toBe(true);
    expect(container.querySelectorAll('.text-\\[var\\(--color-status-warning\\)\\]')).toHaveLength(0);
    // the "sent before upstream" mark and the exception row are muted
    expect(within(node('W6')).getByTestId('so-plan-mark').className).toBe('so-pg-mark');
    const dirty = screen.getByTestId('plan-card-dirty');
    expect(dirty.textContent).toBe('⚠ W4: 2 uncommitted files here were not sent');
    expect(dirty.className).toContain('text-[var(--color-text-muted)]');
    // the head bar says what this call did
    expect(screen.getByTestId('plan-card-bar').textContent).toContain('✓ Dispatched W2, W4 to Hives');
  });

  it('opens a sent package’s big card, walking the plan’s sent packages in the graph’s order', async () => {
    await shown();
    fireEvent.click(node('W4'));
    expect(screen.getByTestId('run-overlay').dataset.id).toBe(did(4));
    const last = overlays[overlays.length - 1];
    expect(last.order).toEqual([did(1), did(2), did(4), did(6), did(7)]);
    expect(last.places?.get(did(4))).toEqual({ plan: 'Trust boundary r6', wp: 'W4' });
  });

  it('shows an unsent package’s task and acceptance in place, once', async () => {
    await shown();
    fireEvent.click(node('W3'));
    const d = screen.getByTestId('plan-card-detail');
    expect(d.textContent).toContain('run the restart regression');
    expect(d.textContent).toContain('two tests, one red without W2');
    expect(node('W3').getAttribute('aria-expanded')).toBe('true');
    fireEvent.click(node('W3'));
    expect(screen.queryByTestId('plan-card-detail')).toBeNull();
    expect(screen.queryByTestId('run-overlay')).toBeNull();
  });

  it('shows the Canvas button to the session that answers for the plan, and no button read-only', async () => {
    const { unmount } = await shown();
    expect(screen.getByTestId('plan-card-canvas')).toBeTruthy();
    unmount();
    _resetSharedPolls();
    await shown(block(), { readOnly: true });
    expect(screen.queryByTestId('plan-card-canvas')).toBeNull();
    expect(screen.queryByTestId('plan-card-swarm-out')).toBeNull();
    fireEvent.click(node('W4'));                                  // the big card opens all the same
    expect(screen.getByTestId('run-overlay')).toBeTruthy();
  });

  it('says what it can when the plan cannot be read, never a blank', async () => {
    svc.plans.mockRejectedValue(new Error('400: name one session'));
    render(<PlanCard block={block()} sessionId={SID} />);
    const unread = await screen.findByTestId('plan-card-unread');
    await waitFor(() => expect(unread.textContent).toContain("This plan's graph cannot be drawn"));
    expect(unread.textContent).toContain('Sent this time: W2, W4');
    expect(screen.getByTestId('plan-card-title').textContent).toBe('Trust boundary r6');
    expect(screen.queryByTestId('so-plan-graph')).toBeNull();
  });

  it('says "not sure" in amber and a compact card is its head line only', async () => {
    svc.plans.mockResolvedValue([plan()]);
    render(<PlanCard block={block({ did: 'unsure', sent: [{ wp: 'W3', dispatchId: did(3), attempt: 1 }], dirty: [] })} sessionId={SID} />);
    const head = within(screen.getByTestId('plan-card-bar')).getByText(/Not sure/);
    expect(head.textContent).toBe('? Not sure it was dispatched: W3');
    expect(head.dataset.tone).toBe('attention');
    vi.clearAllMocks();
    _resetSharedPolls();
    render(<PlanCard block={block({ cardId: 'pc_000000000002', compact: true, dirty: [] })} sessionId={SID} />);
    const compact = screen.getAllByTestId('plan-card').find((c) => c.dataset.compact) as HTMLElement;
    expect(within(compact).getByTestId('plan-card-above').textContent).toBe("· the plan's graph is above");
    expect(within(compact).queryByTestId('so-plan-graph')).toBeNull();
  });

  it('a later card of the plan brings what its call sent to the graph above it, compact or not', async () => {
    // the turn's first card: the plan just written, nothing out yet
    const unsent = plan({ packages: plan().packages.map((p) => ({ ...p, sent: false, state: 'ready' as const, dispatch_id: null })) });
    svc.plans.mockResolvedValue([unsent]);
    svc.runs.mockResolvedValue({ runs: ROWS(), asks: [], answered: [] } as never);
    render(<PlanCard block={block({ did: 'wrote', sent: [], dirty: [] })} sessionId={SID} />);
    await waitFor(() => expect(node('W4').dataset.state).toBe('ready'));
    // the same turn's `plan dispatch` card, compact, mounted at once (within FRESH_MS)
    svc.plans.mockResolvedValue([plan()]);
    render(<PlanCard block={block({ cardId: 'pc_000000000002', compact: true })} sessionId={SID} />);
    await waitFor(() => expect(node('W4').dataset.state).toBe('sent'));
    expect(svc.plans).toHaveBeenCalledTimes(2);
  });
});

describe('the drawing stays still (V14)', () => {
  it('runs the layout once however often the graph renders with the same structure', () => {
    const p = plan();
    const { rerender } = render(<PlanGraph plan={p} runs={ROWS()} onPick={() => undefined} width={940} />);
    vi.mocked(layout.planLayout).mockClear();
    for (let i = 0; i < 200; i++) {
      // a poll's answer: a new object, states changed, the same structure
      const next = { ...p, packages: p.packages.map((x) => ({ ...x, seconds: (x.seconds ?? 0) + i })) };
      rerender(<PlanGraph plan={next} runs={ROWS()} onPick={() => undefined} width={940} />);
    }
    expect(layout.planLayout).not.toHaveBeenCalled();
    rerender(<PlanGraph plan={p} runs={ROWS()} onPick={() => undefined} width={420} />);   // a new width: once
    expect(layout.planLayout).toHaveBeenCalledTimes(1);
  });

  it('never renders the card again for a streamed token', async () => {
    svc.plans.mockResolvedValue([plan()]);
    svc.runs.mockResolvedValue({ runs: ROWS(), asks: [], answered: [] } as never);
    const b = block();
    const { rerender } = render(<PlanCard block={b} sessionId={SID} />);
    await screen.findByTestId('so-plan-graph');
    const calls = vi.mocked(poll.usePlanView).mock.calls.length;
    for (let i = 0; i < 200; i++) rerender(<PlanCard block={{ ...b }} sessionId={SID} />);   // the message re-renders
    expect(vi.mocked(poll.usePlanView).mock.calls.length).toBe(calls);
  });
});

describe('PlanGraph', () => {
  it('draws a node narrower than 100px as its id and a state glyph, the title on hover', () => {
    const p = plan({
      packages: [
        pkg('W1', { state: 'done', stage: 'accepted', dispatch_id: did(1) }),
        pkg('W2', { state: 'closed', stage: 'closed', dispatch_id: did(2) }),
        ...Array.from({ length: 6 }, (_x, i) => pkg(`X${i}`, { after: ['W1', 'W2'], layer: 1, sent: false, state: 'waiting',
          waits_for: ['W2'], dispatches: 0, seconds: null })),
      ],
    });
    render(<PlanGraph plan={p} runs={[]} onPick={() => undefined} width={420} />);
    expect(screen.getByTestId('so-plan-graph').dataset.compact).toBe('true');
    expect(within(node('W1')).getByTestId('so-pg-glyph').textContent).toBe('✓');
    expect(within(node('W2')).getByTestId('so-pg-glyph').textContent).toBe('–');
    expect(node('W1').textContent).not.toContain('title of W1');
    expect(node('W1').getAttribute('title')).toContain('title of W1');
    expect(node('X0').getAttribute('aria-label')).toBe('X0 title of X0, waits for W2');
    expect(within(node('X0')).getByTestId('so-plan-dot').dataset.dot).toBe('hollow');
  });

  it('gives every compact state that is not just a colour its glyph, and says the marks aloud', () => {
    const p = plan({
      packages: [
        pkg('W1', { stage: 'stopped', dispatch_id: did(1) }),
        pkg('W2', { state: 'closed', stage: 'closed', dispatch_id: did(2) }),
        pkg('W3', { after: ['W2'], layer: 1, sent: false, state: 'upstream_closed', closed_upstream: ['W2'], dispatches: 0, seconds: null }),
        pkg('W4', { after: ['W1'], layer: 1, sent: false, state: 'waiting', waits_for: ['W1'], dispatches: 0, seconds: null }),
        pkg('W5', { after: ['W1'], layer: 1, sent: false, state: 'ready', dispatches: 0, seconds: null }),
        pkg('W6', { after: ['W1'], layer: 1, stage: 'running', dispatch_id: did(6), early: ['W1'] }),
        ...Array.from({ length: 4 }, (_x, i) => pkg(`Y${i}`, { after: ['W1'], layer: 1, stage: 'running', dispatch_id: did(20 + i) })),
      ],
    });
    render(<PlanGraph plan={p} runs={[]} onPick={() => undefined} width={420}
      notSent={[{ wp: 'W4', maybeSent: false }, { wp: 'W5', maybeSent: true }]} />);
    const glyph = (wp: string) => within(node(wp)).queryByTestId('so-pg-glyph')?.textContent ?? null;
    expect(['W1', 'W2', 'W3', 'W4', 'W5'].map(glyph)).toEqual(['■', '–', '✕', '✕', '?']);
    expect(node('W6').getAttribute('aria-label')).toContain('sent before W1 was done');
  });

  it('folds the leading done rows of a long chain when it mounts, and only then', () => {
    const chain = (done: number) => plan({
      packages: Array.from({ length: 8 }, (_x, i) => pkg(`W${i + 1}`, { after: i ? [`W${i}`] : [], layer: i,
        dispatch_id: did(i + 1), state: i < done ? 'done' : 'sent', stage: i < done ? 'accepted' : 'running' })),
    });
    const { rerender } = render(<PlanGraph plan={chain(3)} runs={[]} onPick={() => undefined} width={940} />);
    const ids = () => screen.getAllByTestId('so-plan-pkg').map((e) => e.dataset.wp);
    expect(ids()).toEqual(['W4', 'W5', 'W6', 'W7', 'W8']);
    expect(screen.getByTestId('so-pg-fold').textContent).toBe('✓ Layers 0–2: 3 packages done · show');
    rerender(<PlanGraph plan={chain(5)} runs={[]} onPick={() => undefined} width={940} />);      // a poll: no jump
    expect(ids()).toEqual(['W4', 'W5', 'W6', 'W7', 'W8']);
    fireEvent.click(screen.getByTestId('so-pg-fold'));
    expect(ids()).toHaveLength(8);
  });
});

describe('PlanCard: a dropped package', () => {
  it('says it will not go out, in the verdict and its detail, and outranks an old "did not go out"', async () => {
    const dropped = plan({ packages: [
      pkg('W1', { state: 'closed', stage: 'closed', dispatch_id: did(1), dropped: true, dropped_why: 'not needed' }),
      pkg('W3', { after: ['W1'], layer: 1, sent: false, state: 'upstream_closed', closed_upstream: ['W1'], dispatches: 0, seconds: null,
        dropped: true, dropped_why: 'upstream W1 dropped', task: 'the follow-up', acceptance: 'n/a' }),
      pkg('W4', { stage: 'running', dispatch_id: did(4) }),
    ], layers: [['W1', 'W4'], ['W3']] });
    svc.plans.mockResolvedValue([dropped]);
    svc.runs.mockResolvedValue({ runs: [row(did(1), { state: 'stopped', stage: 'closed', why: 'discarded' }), row(did(4))],
      asks: [], answered: [] } as never);
    render(<PlanCard block={block({ notSent: [{ wp: 'W3', detail: '', maybeSent: false }] })} sessionId={SID} />);
    await screen.findByTestId('so-plan-graph');
    await waitFor(() => expect(screen.getByTestId('plan-card-verdict').textContent).toBe('Every package left is out · W3 will not go out'));
    expect(within(node('W3')).getByTestId('so-pg-word').textContent).toBe('upstream W1 discarded');
    expect(within(node('W3')).getByTestId('so-pg-word').dataset.tone).toBe('muted');
    fireEvent.click(node('W3'));
    const d = screen.getByTestId('plan-card-detail');
    expect(d.textContent).toContain('upstream W1 discarded');
    expect(d.textContent).not.toContain(i18n.t('swarmOut.plan.notSent'));
  });
});
