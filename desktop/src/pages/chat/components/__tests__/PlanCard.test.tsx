/**
 * The plan card in a chat (contract docs/design/2026-12-28-swarm-out-and-settings.md, "The
 * plan card in a chat"). Questions:
 *  - does it name runs and never show an id, whatever the call did, each outcome in its tone;
 *  - is only the newest card of a plan open, an earlier one a line that opens what its call
 *    sent, and does a later card's sending reach the list;
 *  - does it fold while this chat's Canvas shows Hive Runs, and when everything is done;
 *  - is every notice still there: why a run did not go out, not sure it did, files not sent,
 *    a plan or runs that cannot be read, a preview without buttons or answers;
 *  - does what the person is in the middle of survive a fold (a pop-up, an answer), and does a
 *    streamed token never draw the card?
 */
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import type { ReactNode } from 'react';
import i18n from '../../../../i18n';
import { swarmOutService, type DispatchPlanPackage, type DispatchPlanView, type SwarmOutRun } from '../../../../services/swarmOut';
import type { SwarmOutPlanContent } from '../../../../types';
import * as poll from '../../../../components/swarm-out/runsPoll';
import { setOverlayCtxBridge } from '../../../../components/layout/overlayRegistry';
import { publishCanvasRuns } from '../../../../utils/canvasRuns';
import { ChatTabContext } from '../../chatTabContext';
import { PlanCardsContext, type PlanCardPlace } from '../../planCards';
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
  swarmOutService: { runs: vi.fn(), plans: vi.fn(), fleet: vi.fn(), swarmRun: vi.fn(), answer: vi.fn() },
}));
vi.mock('../../../../components/swarm-out/runsPoll', async (orig) => {
  const m = await orig<typeof import('../../../../components/swarm-out/runsPoll')>();
  return { ...m, usePlanView: vi.fn(m.usePlanView) };
});

const svc = vi.mocked(swarmOutService);
const SID = 's-abc123';
const TAB = 'tab-1';
const PID = 'pl_b009c299';
const CARD = 'pc_5d1e0a9c3b72';
const did = (n: number) => `so_${String(n).padStart(12, '0')}`;
const NAMES: Record<string, string> = { W1: 'Version store', W2: 'Comments kept', W3: 'Restart check', W4: 'Edit in place', W5: 'Readable names', W6: 'Search outputs', W7: 'Send out' };

beforeAll(async () => { await i18n.changeLanguage('en'); });
beforeEach(() => {
  vi.clearAllMocks();
  overlays.length = 0;
  poll._resetSharedPolls();
  act(() => publishCanvasRuns(TAB, null));
});

function pkg(wp: string, over: Partial<DispatchPlanPackage>): DispatchPlanPackage {
  return { wp, title: NAMES[wp], after: [], layer: 0, dispatches: 1, sent: true, state: 'sent', seconds: 1080, ...over };
}
function plan(over: Partial<DispatchPlanView> = {}): DispatchPlanView {
  const packages = [
    pkg('W1', { state: 'done', stage: 'accepted', dispatch_id: did(1), seconds: 2520, returns: 'commits' }),
    pkg('W2', { stage: 'needs_answer', dispatch_id: did(2) }),
    pkg('W3', { after: ['W1', 'W2'], layer: 1, sent: false, state: 'waiting', waits_for: ['W2'], dispatches: 0, seconds: null,
      task: 'run the restart regression', acceptance: 'two tests, one red without it' }),
    pkg('W4', { stage: 'running', dispatch_id: did(4) }),
    pkg('W5', { after: ['W4'], layer: 1, sent: false, state: 'waiting', waits_for: ['W4'], dispatches: 0, seconds: null, task: 'names' }),
    pkg('W6', { after: ['W1'], layer: 1, stage: 'awaiting', dispatch_id: did(6), early: ['W1'] }),
    pkg('W7', { stage: 'needs_answer', dispatch_id: did(7) }),
  ];
  return { kind: 'plan', plan: PID, title: 'Trust boundary r6', owner: SID, done: false, ready: [], notes: [], text: '',
    layers: [['W1', 'W2', 'W4', 'W7'], ['W3', 'W5', 'W6']], longest: { chain: [], seconds: 4320 }, packages, ...over };
}
function row(n: number, over: Partial<SwarmOutRun> = {}): SwarmOutRun {
  return { dispatch_id: did(n), hive_id: 'h1', hive: 'explorer', session_id: `hs-${n}`, title: `W${n} · ${NAMES[`W${n}`]}`, origin: 'swarm-out',
    sent_at: new Date(Date.now() - 600_000).toISOString(), state: 'running', stage: 'running', actions: [], result: null, dispatched_from: SID,
    owner_session: SID, plan: PID, wp: `W${n}`, needs_person: false, settle: { code: 'none', why_not: [], settled: null }, ...over } as SwarmOutRun;
}
const ROWS = () => [
  row(1, { state: 'stopped', stage: 'accepted', settle: { code: 'landed', why_not: [], settled: null } as never }),
  row(2, { state: 'waiting', stage: 'needs_answer', needs_person: true }),    // waits for the person
  row(4),
  row(6, { state: 'stopped', stage: 'awaiting' }),                             // Swarm reviews it
  row(7, { state: 'waiting', stage: 'needs_answer' }),                         // Swarm answers it
];
const ASK = { hive_id: 'h1', session_id: 'hs-2', request_id: 'rq-1', kind: 'question', phase: 'waiting', asked_at: new Date().toISOString(),
  questions: [{ question: 'Keep both formats?', header: 'Format', multiSelect: false, options: [{ label: 'Both', description: '' }, { label: 'One', description: '' }] }] };

function block(over: Partial<SwarmOutPlanContent> = {}): SwarmOutPlanContent {
  return { type: 'swarm_out_plan', cardId: CARD, planId: PID, title: 'Trust boundary r6', did: 'sent',
    sent: [{ wp: 'W2', dispatchId: did(2), attempt: 1 }, { wp: 'W4', dispatchId: did(4), attempt: 1 }],
    notSent: [], dirty: [], compact: false, at: '2026-11-30T15:20:04+08:00', ...over };
}
function serve(p: DispatchPlanView | null = plan(), runs: SwarmOutRun[] | null = ROWS(), asks: unknown[] = []) {
  if (p) svc.plans.mockResolvedValue([p]); else svc.plans.mockRejectedValue(new Error('400: name one session'));
  if (runs) svc.runs.mockResolvedValue({ runs, asks, answered: [] } as never); else svc.runs.mockRejectedValue(new Error('down'));
}
interface Opts { readOnly?: boolean; places?: Record<string, PlanCardPlace>; session?: string }
function Frame({ children, readOnly, places }: Opts & { children: ReactNode }) {
  return (
    <ChatTabContext.Provider value={TAB}><ReadOnlyContext.Provider value={!!readOnly}>
      <PlanCardsContext.Provider value={places ? new Map(Object.entries(places)) : null}>{children}</PlanCardsContext.Provider>
    </ReadOnlyContext.Provider></ChatTabContext.Provider>
  );
}
const card = (b: SwarmOutPlanContent, o: Opts = {}) => <Frame {...o}><PlanCard block={b} sessionId={o.session ?? SID} /></Frame>;
async function shown(b = block(), o: Opts = {}) {
  const ui = render(card(b, o));
  await screen.findByTestId('rl-list');
  return ui;
}
const run = (n: number) => screen.getAllByTestId('rl-run').find((e) => e.dataset.n === String(n)) as HTMLElement;
const dids = (root: HTMLElement = document.body) => within(root).getAllByTestId('plan-card-did').map((e) => [e.dataset.kind, e.querySelector('b')!.textContent + (e.querySelector('.pc-names')?.textContent ?? '')]);
/** nothing a person reads names a package, a plan or a dispatch by its id */
const noIds = (root: HTMLElement) => {
  const read = [root.textContent, ...[...root.querySelectorAll('[title], [aria-label]')].flatMap((e) => [e.getAttribute('title'), e.getAttribute('aria-label')])].join(' ');
  expect(read).not.toMatch(/\bW\d|pl_[0-9a-f]|so_[0-9a-f]/);
};

describe('the newest card of a plan', () => {
  it('says what the call sent by name, then the task: its title, its counts and its runs in steps', async () => {
    serve();
    const { container } = await shown();
    expect(svc.plans).toHaveBeenCalledWith({ plan: PID });
    expect(dids()).toEqual([['sent', 'Sent 2: Comments kept; Edit in place']]);
    expect(screen.getByTestId('plan-card-title').textContent).toBe('Trust boundary r6');
    expect(screen.getByTestId('plan-card-side').textContent).toBe('7 runs');
    expect(screen.getByTestId('rl-tally').textContent).toContain('1 waits for you');
    expect(screen.getAllByTestId('rl-step-head')).toHaveLength(2);
    expect(screen.getAllByTestId('rl-run')).toHaveLength(7);
    noIds(container);
  });

  it('is the person’s for the run that waits for them only, never for one Swarm handles', async () => {
    serve();
    await shown();
    expect(screen.getAllByTestId('rl-run').filter((e) => e.dataset.state === 'you').map((e) => e.dataset.n)).toEqual(['2']);
    expect([run(6).dataset.state, run(7).dataset.state]).toEqual(['review', 'asked']);
  });

  it('opens a run that went out in the pop-up, walking the plan’s runs in their order', async () => {
    serve();
    await shown();
    fireEvent.click(within(run(4)).getByTestId('rl-row'));
    expect(screen.getByTestId('run-overlay').dataset.id).toBe(did(4));
    const last = overlays[overlays.length - 1];
    expect(last.order).toEqual([did(1), did(2), did(4), did(6), did(7)]);
    expect(last.places?.get(did(4))).toEqual({ plan: 'Trust boundary r6', wp: 'W4' });
  });

  it('shows the task and acceptance of a run not sent in place', async () => {
    serve();
    await shown();
    fireEvent.click(within(run(3)).getByTestId('rl-row'));
    expect(within(run(3)).getByTestId('rl-task').textContent).toContain('run the restart regression');
    expect(within(run(3)).getByTestId('rl-task').textContent).toContain('two tests, one red without it');
    expect(screen.queryByTestId('run-overlay')).toBeNull();
  });

  it('leads to the Canvas only from the chat that answers for the plan', async () => {
    serve();
    const { unmount } = await shown();
    expect(screen.getByTestId('plan-card-canvas')).toBeTruthy();
    unmount();
    await shown(block(), { session: 'another' });
    expect(screen.queryByTestId('plan-card-canvas')).toBeNull();
  });

  it('has no button and answers nothing in a read-only preview, and still opens a run', async () => {
    serve(plan(), ROWS(), [ASK]);
    await shown(block(), { readOnly: true });
    expect(run(2).dataset.state).toBe('you');
    expect(screen.queryByTestId('swarm-out-ask')).toBeNull();
    expect(screen.queryByTestId('plan-card-canvas')).toBeNull();
    expect(screen.queryByTestId('plan-card-swarm-out')).toBeNull();
    fireEvent.click(within(run(4)).getByTestId('rl-row'));
    expect(screen.getByTestId('run-overlay')).toBeTruthy();
  });

  it('is its row alone for a task of one run', async () => {
    serve(plan({ packages: [pkg('W4', { stage: 'running', dispatch_id: did(4) })] }), [row(4)]);
    await shown(block({ sent: [{ wp: 'W4', dispatchId: did(4), attempt: 1 }] }));
    expect(screen.queryByTestId('plan-card-title')).toBeNull();
    expect(screen.getAllByTestId('rl-run')).toHaveLength(1);
  });

  it('never draws again for a streamed token', async () => {
    serve();
    const b = block();
    const { rerender } = render(<PlanCard block={b} sessionId={SID} />);
    await screen.findByTestId('rl-list');
    const calls = vi.mocked(poll.usePlanView).mock.calls.length;
    for (let i = 0; i < 200; i++) rerender(<PlanCard block={{ ...b }} sessionId={SID} />);
    expect(vi.mocked(poll.usePlanView).mock.calls.length).toBe(calls);
  });
});

describe('what the call did', () => {
  const only = async (over: Partial<SwarmOutPlanContent>) => {
    serve();
    const ui = await shown(block({ sent: [], ...over }));
    const said = dids();
    noIds(ui.container);
    ui.unmount();
    return said;
  };
  it('says each outcome in its words and tone, by name', async () => {
    expect(await only({ did: 'wrote' })).toEqual([['wrote', 'Plan written, nothing sent yet']]);
    expect(await only({ did: 'rewrote' })).toEqual([['rewrote', 'Plan rewritten']]);
    expect(await only({ sent: [{ wp: 'W4', dispatchId: did(4), attempt: 2 }] })).toEqual([['again', 'Sent 1 again: Edit in place (try 2)']]);
    expect(await only({ notSent: [{ wp: 'W3', detail: '', maybeSent: false }] })).toEqual([['failed', '1 did not go out: Restart check']]);
    expect(await only({ did: 'unsure', sent: [{ wp: 'W4', dispatchId: did(4), attempt: 1 }] })).toEqual([['unsure', 'Not sure it went out: Edit in place']]);
    expect(await only({ did: 'unsure' })).toEqual([['unsure', 'Not sure it went out']]);
  });

  it('says every outcome of a call that had several, the unsure one first', async () => {
    expect(await only({
      sent: [{ wp: 'W2', dispatchId: did(2), attempt: 1 }, { wp: 'W4', dispatchId: did(4), attempt: 2 }],
      notSent: [{ wp: 'W3', detail: 'no Hive', maybeSent: false }, { wp: 'W5', detail: '', maybeSent: true }],
    })).toEqual([
      ['unsure', 'Not sure it went out: Readable names'],
      ['sent', 'Sent 2: Comments kept; Edit in place (try 2)'],
      ['failed', '1 did not go out: Restart check'],
    ]);
  });

  it('keeps the names whole on hover', async () => {
    serve();
    await shown();
    expect(screen.getByTestId('plan-card-did').title).toBe('Comments kept; Edit in place');
  });

  it('says why a run did not go out, once for one reason, until it goes out or is discarded', async () => {
    const left = (wp: string, detail: string) => ({ wp, detail, maybeSent: false });
    serve();
    const ui = await shown(block({ notSent: [left('W3', 'every machine is full'), left('W5', 'every machine is full'), left('W4', 'was full before')] }));
    expect(screen.getAllByTestId('plan-card-failed').map((e) => e.lastChild!.textContent)).toEqual(['Restart check; Readable names: every machine is full']);
    ui.unmount();
    const p = plan();
    p.packages[2] = { ...p.packages[2], state: 'upstream_closed', closed_upstream: ['W2'], dropped: true, dropped_why: 'upstream W2 dropped' };
    serve(p);
    poll._resetSharedPolls();
    const again = await shown(block({ notSent: [left('W3', 'every machine is full')] }));
    expect(screen.queryByTestId('plan-card-failed')).toBeNull();
    expect(run(3).dataset.state).toBe('never');
    // whether it went out all the same is still worth a look
    again.unmount();
    await shown(block({ notSent: [{ wp: 'W3', detail: '', maybeSent: true }] }));
    expect(screen.getByTestId('plan-card-unsure').textContent).toContain('Restart check');
  });

  it('advises to look before sending again a run it is not sure of, until the plan has it', async () => {
    serve();
    await shown(block({ notSent: [{ wp: 'W3', detail: '', maybeSent: true }, { wp: 'W4', detail: '', maybeSent: true }] }));
    expect(screen.getAllByTestId('plan-card-unsure').map((e) => e.lastChild!.textContent)).toEqual(['Restart check: Look in Swarm Out before sending it again.']);
  });

  it('still says why, and to look first, when a run that had gone out before is sent again', async () => {
    const at = '2026-11-30T15:20:04+08:00';
    const tries = (sent_at: string) => [{ dispatch_id: did(4), sent_at, hive: 'h', stage: null, ended: null }];
    const p = plan();
    p.packages[3] = { ...p.packages[3], attempts: tries('2026-11-30T06:00:00Z') };            // before this call
    p.packages[1] = { ...p.packages[1], attempts: tries('2026-11-30T09:00:00Z') };            // after it
    serve(p);
    await shown(block({ at, sent: [], notSent: [{ wp: 'W4', detail: 'every machine is full', maybeSent: false }, { wp: 'W2', detail: 'was full', maybeSent: false },
      { wp: 'W4', detail: '', maybeSent: true }] }));
    expect(screen.getAllByTestId('plan-card-failed').map((e) => e.lastChild!.textContent)).toEqual(['Edit in place: every machine is full']);
    expect(screen.getAllByTestId('plan-card-unsure')).toHaveLength(1);
  });

  it('says files here that were not sent, by name', async () => {
    serve();
    await shown(block({ dirty: [{ wp: 'W4', count: 2 }, { wp: 'W2', count: 1 }] }));
    expect(screen.getAllByTestId('plan-card-files').map((e) => e.lastChild!.textContent))
      .toEqual(['Edit in place: 2 uncommitted files here were not sent', 'Comments kept: 1 uncommitted file here was not sent']);
  });

  it('says the same number of files once, for all the runs it is about', async () => {
    serve();
    await shown(block({ dirty: [{ wp: 'W4', count: 2 }, { wp: 'W2', count: 2 }, { wp: 'W1', count: 1 }] }));
    expect(screen.getAllByTestId('plan-card-files').map((e) => e.lastChild!.textContent!.replace(/^[^:]*: /, '')))
      .toEqual(['2 uncommitted files here were not sent', '1 uncommitted file here was not sent']);
    expect(screen.getAllByTestId('plan-card-files')[0].textContent).toContain('2 runs');
  });
});

describe('what cannot be read', () => {
  it('names what was sent from the runs when the plan cannot be read, and reads it again on demand', async () => {
    serve(null);
    const { container } = render(card(block()));
    await waitFor(() => expect(screen.getByTestId('plan-card-unread').textContent).toContain('This task\'s list cannot be read'));
    await waitFor(() => expect(dids()).toEqual([['sent', 'Sent 2: Comments kept; Edit in place']]));
    expect(screen.getByTestId('plan-card-title').textContent).toBe('Trust boundary r6');
    noIds(container);
    serve();
    fireEvent.click(within(screen.getByTestId('plan-card-unread')).getByRole('button'));
    await screen.findByTestId('rl-list');
    expect(screen.queryByTestId('plan-card-unread')).toBeNull();
  });

  it('counts the runs and names no id when nothing names them', async () => {
    serve(null, []);
    const left = (wp: string) => ({ wp, detail: 'every machine is full', maybeSent: false });
    const { container } = render(card(block({ title: PID, notSent: [left('W3'), left('W5')] })));
    await screen.findByTestId('plan-card-unread');
    expect(dids()).toEqual([['sent', 'Sent 2'], ['failed', '2 did not go out']]);
    expect(screen.getByTestId('plan-card-failed').lastChild!.textContent).toBe('2 runs: every machine is full');
    expect(screen.getByTestId('plan-card-title').textContent).toBe('A task of 2 runs');
    noIds(container);
  });

  it('waits for the runs before it says where they stand, and says so when they cannot be read', async () => {
    svc.plans.mockResolvedValue([plan()]);
    svc.runs.mockReturnValue(new Promise(() => {}));
    const ui = render(card(block()));
    await waitFor(() => expect(dids()[0][1]).toContain('Comments kept'));
    expect(screen.getByTestId('plan-card-loading')).toBeTruthy();
    expect(screen.queryByTestId('rl-list')).toBeNull();
    ui.unmount();
    poll._resetSharedPolls();
    serve(plan(), null);
    await shown();
    serve();
    fireEvent.click(within(screen.getByTestId('plan-card-stale')).getByRole('button'));
    await waitFor(() => expect(screen.queryByTestId('plan-card-stale')).toBeNull());
  });
});

describe('an earlier card', () => {
  it('is one line that opens what its call sent, as it is now', async () => {
    serve();
    const { container } = render(card(block({ dirty: [{ wp: 'W4', count: 2 }], notSent: [{ wp: 'W3', detail: 'every machine is full', maybeSent: false }] }), { places: { [CARD]: 'before' } }));
    await waitFor(() => expect(dids()).toEqual([['sent', 'Sent 2: Comments kept; Edit in place'], ['failed', '1 did not go out'], ['files', '2 files not sent']]));
    expect(screen.queryByTestId('rl-list')).toBeNull();
    expect(screen.queryByTestId('plan-card-files')).toBeNull();
    const line = screen.getByRole('button', { expanded: false });
    fireEvent.click(line);
    await screen.findByTestId('rl-list');
    expect(screen.getAllByTestId('rl-run').map((e) => e.dataset.n)).toEqual(['2', '3', '4']);
    expect(screen.getByTestId('plan-card-files')).toBeTruthy();
    expect(screen.getByTestId('plan-card-failed').textContent).toContain('every machine is full');
    noIds(container);
    fireEvent.click(line);
    expect(screen.queryByTestId('rl-list')).toBeNull();
  });

  it('is not held by an answer that was given before', async () => {
    serve(plan(), ROWS(), [ASK]);
    const b = block();
    const { rerender } = await shown(b, { places: { [CARD]: 'open' } });
    fireEvent.click(within(await screen.findByTestId('swarm-out-ask')).getByText('One'));
    serve(plan(), ROWS(), []);
    act(() => poll.reloadRuns());
    await waitFor(() => expect(screen.queryByTestId('swarm-out-ask')).toBeNull());
    serve(plan(), ROWS(), [{ ...ASK, request_id: 'rq-2' }]);
    act(() => poll.reloadRuns());
    await screen.findByTestId('swarm-out-ask');
    rerender(card(b, { places: { [CARD]: 'before' } }));
    expect(screen.queryByTestId('rl-list')).toBeNull();
  });

  it('asks no question a second time: the list’s card does', async () => {
    serve(plan(), ROWS(), [ASK]);
    render(card(block(), { places: { [CARD]: 'before' } }));
    fireEvent.click(await screen.findByRole('button', { expanded: false }));
    await waitFor(() => expect(run(2).dataset.state).toBe('you'));
    expect(within(run(2)).getByTestId('rl-state').textContent).toContain('Asks you');     // the same word as the list's
    expect(screen.queryByTestId('swarm-out-ask')).toBeNull();
    fireEvent.click(within(run(2)).getByTestId('rl-decide'));           // its pop-up asks it
    expect(screen.getByTestId('run-overlay').dataset.id).toBe(did(2));
    expect(screen.getByTestId('plan-card').dataset.shape).toBe('line');
  });

  it('says to look before sending again although its call names no run', async () => {
    serve();
    render(card(block({ did: 'unsure', sent: [] }), { places: { [CARD]: 'before' } }));
    fireEvent.click(await screen.findByRole('button', { expanded: false }));
    expect(screen.getByTestId('plan-card-unsure').textContent).toContain('Look in Swarm Out before sending it again.');
  });

  it('asks for no runs while it is closed', async () => {
    serve();
    render(card(block(), { places: { [CARD]: 'before' } }));
    await waitFor(() => expect(dids()[0][1]).toContain('Comments kept'));
    expect(svc.runs).not.toHaveBeenCalled();
  });

  it('is no button when its call sent nothing', async () => {
    serve();
    render(card(block({ did: 'wrote', sent: [] }), { places: { [CARD]: 'before' } }));
    expect(screen.getByTestId('plan-card-bar').tagName).toBe('DIV');
  });

  it('says the list is above when it is the second card of its turn', async () => {
    serve();
    const { unmount } = render(card(block({ compact: true })));
    expect(screen.getByTestId('plan-card-above').textContent).toBe('The list is above');
    unmount();
    render(card(block({ compact: true }), { places: { [CARD]: 'before' } }));   // a later turn has the list
    expect(screen.queryByTestId('plan-card-above')).toBeNull();
  });

  it('brings a second try of a run to the list above it', async () => {
    const twice = plan();
    const first = { dispatch_id: did(4), sent_at: '2026-11-30T06:00:00Z', hive: 'h', stage: null, ended: null };
    twice.packages[3] = { ...twice.packages[3], attempts: [first] };
    serve(twice);
    await shown();
    render(card(block({ cardId: 'pc_000000000002', compact: true, sent: [{ wp: 'W4', dispatchId: did(40), attempt: 2 }] })));
    await waitFor(() => expect(svc.plans).toHaveBeenCalledTimes(2));
  });

  it('brings what its call sent to the list above it', async () => {
    const unsent = plan({ packages: plan().packages.map((p) => ({ ...p, sent: false, state: 'ready' as const, dispatch_id: null })) });
    serve(unsent, []);
    await shown(block({ did: 'wrote', sent: [] }));
    expect(run(4).dataset.state).toBe('ready');
    serve();
    render(card(block({ cardId: 'pc_000000000002', compact: true })));
    await waitFor(() => expect(run(4).dataset.state).toBe('run'));
    expect(svc.plans).toHaveBeenCalledTimes(2);
  });

  it('folds when a newer card arrives, and keeps the pop-up opened from it', async () => {
    serve();
    const b = block();
    const { rerender } = await shown(b, { places: { [CARD]: 'open' } });
    fireEvent.click(within(run(4)).getByTestId('rl-row'));
    rerender(card(b, { places: { [CARD]: 'before', pc_2: 'open' } }));
    expect(screen.queryByTestId('rl-list')).toBeNull();
    expect(screen.getByTestId('run-overlay').dataset.id).toBe(did(4));
  });

  it('gives the focus to its line when the row that had it goes', async () => {
    serve();
    const b = block();
    const { rerender } = await shown(b, { places: { [CARD]: 'open' } });
    act(() => within(run(4)).getByTestId('rl-row').focus());
    rerender(card(b, { places: { [CARD]: 'before' } }));
    expect(document.activeElement).toBe(screen.getByTestId('plan-card-bar'));
  });

  it('takes no focus that was elsewhere', async () => {
    serve();
    const b = block();
    const { rerender } = await shown(b, { places: { [CARD]: 'open' } });
    rerender(card(b, { places: { [CARD]: 'before' } }));
    expect(document.activeElement).toBe(document.body);
  });

  it('leaves the focus where the person took it after the button they pressed was gone', async () => {
    serve(null);
    const b = block();
    const ui = render(<><textarea aria-label="message" />{card(b, { places: { [CARD]: 'open' } })}</>);
    const again = within(await screen.findByTestId('plan-card-unread')).getByRole('button');
    act(() => again.focus());
    serve();
    fireEvent.click(again);
    await screen.findByTestId('rl-list');                                       // the button went with the focus
    act(() => screen.getByLabelText('message').focus());
    ui.rerender(<><textarea aria-label="message" />{card(b, { places: { [CARD]: 'before' } })}</>);
    expect(document.activeElement).toBe(screen.getByLabelText('message'));
  });

  it('is held by the question an answer was begun to, not by another run’s', async () => {
    const rows = ROWS();
    rows[2] = row(4, { state: 'waiting', stage: 'needs_answer', needs_person: true });
    const other = { ...ASK, session_id: 'hs-4', request_id: 'rq-4' };
    serve(plan(), rows, [ASK, other]);
    const b = block();
    const { rerender } = await shown(b, { places: { [CARD]: 'open' } });
    fireEvent.click(within(within(run(2)).getByTestId('swarm-out-ask')).getByText('One'));
    rerender(card(b, { places: { [CARD]: 'before' } }));
    expect(within(run(2)).getByTestId('swarm-out-ask')).toBeTruthy();
    serve(plan(), rows, [{ ...ASK, phase: 'taken', chosen: 'One' }, other]);
    act(() => poll.reloadRuns());
    await waitFor(() => expect(screen.queryByTestId('rl-list')).toBeNull());
  });

  it('keeps an answer begun to one question when another one is answered', async () => {
    const rows = ROWS();
    rows[2] = row(4, { state: 'waiting', stage: 'needs_answer', needs_person: true });
    const other = { ...ASK, session_id: 'hs-4', request_id: 'rq-4' };
    serve(plan(), rows, [ASK, other]);
    const b = block();
    const { rerender } = await shown(b, { places: { [CARD]: 'open' } });
    const ask = (n: number) => within(run(n)).getByTestId('swarm-out-ask');
    fireEvent.click(within(ask(2)).getByText('One'));
    rerender(card(b, { places: { [CARD]: 'before' } }));
    fireEvent.click(within(ask(4)).getByText('Both'));                          // begun while the card is held
    const begun = ask(2);
    serve(plan(), rows, [ASK, { ...other, phase: 'taken', chosen: 'Both' }]);
    await act(async () => { poll.reloadRuns(); });
    expect(ask(2)).toBe(begun);
    serve(plan(), rows, [{ ...ASK, phase: 'taken', chosen: 'One' }, other]);
    await act(async () => { poll.reloadRuns(); });
    expect(ask(4)).toBeTruthy();
    serve(plan(), rows, []);
    await act(async () => { poll.reloadRuns(); });
    expect(screen.queryByTestId('rl-list')).toBeNull();
  });

  it('keeps a half-given answer on the screen until its question is settled, then folds', async () => {
    serve(plan(), ROWS(), [ASK]);
    const b = block();
    const { rerender } = await shown(b, { places: { [CARD]: 'open' } });
    const ask = await screen.findByTestId('swarm-out-ask');
    fireEvent.click(within(ask).getByText('One'));
    rerender(card(b, { places: { [CARD]: 'before' } }));
    expect(screen.getByTestId('swarm-out-ask')).toBe(ask);
    serve(plan(), ROWS(), [{ ...ASK, phase: 'taken', chosen: 'One' }]);
    act(() => poll.reloadRuns());
    await waitFor(() => expect(screen.queryByTestId('rl-list')).toBeNull());
  });
});

describe('while this chat’s Canvas shows Hive Runs', () => {
  it('is its title and counts and says where the list is, and comes back when the Canvas goes', async () => {
    const showSwarmOut = vi.fn();
    setOverlayCtxBridge({ showSwarmOut } as never);
    serve();
    await shown();
    act(() => publishCanvasRuns(TAB, SID));
    expect(screen.queryByTestId('rl-list')).toBeNull();
    expect(screen.getByTestId('plan-card-in-canvas').textContent).toBe('The list is in the Canvas at the right');
    expect(screen.getByTestId('plan-card-title').textContent).toBe('Trust boundary r6');
    expect(screen.getByTestId('rl-tally')).toBeTruthy();
    expect(screen.queryByTestId('plan-card-canvas')).toBeNull();
    fireEvent.click(screen.getByTestId('plan-card-swarm-out'));
    expect(showSwarmOut).toHaveBeenCalled();
    setOverlayCtxBridge({} as never);
    act(() => publishCanvasRuns(TAB, null));
    expect(screen.getByTestId('rl-list')).toBeTruthy();
    expect(screen.queryByTestId('plan-card-in-canvas')).toBeNull();
  });

  it('stays open for another tab’s Canvas and for a plan this chat does not answer for', async () => {
    serve();
    const { unmount } = await shown();
    act(() => { publishCanvasRuns('tab-2', SID); publishCanvasRuns(TAB, 'other'); });
    expect(screen.getByTestId('rl-list')).toBeTruthy();
    unmount();
    act(() => { publishCanvasRuns('tab-2', null); publishCanvasRuns(TAB, 'another'); });
    await shown(block(), { session: 'another' });
    expect(screen.queryByTestId('plan-card-in-canvas')).toBeNull();
  });
});

describe('when everything is done', () => {
  const END = new Date(Date.now() - 60_000);
  const done = () => plan({ done: true, packages: [
    pkg('W1', { state: 'done', stage: 'accepted', dispatch_id: did(1), returns: 'commits' }),
    pkg('W2', { state: 'closed', stage: 'closed', dispatch_id: did(2), dropped: true, dropped_why: 'done another way' })] });
  const ended = () => [
    row(1, { state: 'stopped', stage: 'accepted', settle: { code: 'landed', why_not: [], settled: null } as never, result: { ended_at: END.toISOString() } as never }),
    row(2, { state: 'stopped', stage: 'closed', why: 'discarded', result: { ended_at: new Date(+END - 9e6).toISOString() } as never })];

  it('is title, counts and when it ended; the list on demand', async () => {
    serve(done(), ended());
    render(card(block()));
    const side = await screen.findByTestId('plan-card-side');
    expect(side.textContent).toBe(`Done · ${String(END.getHours()).padStart(2, '0')}:${String(END.getMinutes()).padStart(2, '0')}`);
    expect(screen.getByTestId('rl-tally').textContent).toBe('1 merged1 discarded');
    expect(screen.queryByTestId('rl-list')).toBeNull();
    const more = screen.getByTestId('plan-card-runs');
    expect(more).toBe(screen.getByRole('button', { name: 'Show the 2 runs' }));
    fireEvent.click(more);
    expect(screen.getAllByTestId('rl-run')).toHaveLength(2);
    // what the person opened stays open when the plan is read again
    await act(async () => { poll.reloadRuns(); poll.reloadPlan(PID); });
    expect(screen.getAllByTestId('rl-run')).toHaveLength(2);
  });

  it('folds by itself when the last run ends', async () => {
    serve();
    await shown();
    serve(done(), ended());
    await act(async () => { poll.reloadRuns(); poll.reloadPlan(PID); });
    await waitFor(() => expect(screen.queryByTestId('rl-list')).toBeNull());
    expect(screen.getByTestId('plan-card-runs')).toBeTruthy();
  });

  it('does not say "done" of a task whose every run was discarded', async () => {
    const p = done();
    p.packages = [p.packages[1]];
    serve(p, [ended()[1]]);
    render(card(block()));
    expect((await screen.findByTestId('plan-card-side')).textContent).toMatch(/^Ended · /);
  });

  it('keeps its own list for a task older than what the Canvas lists', async () => {
    const old = new Date(Date.now() - 5 * 86_400_000).toISOString();            // the Canvas lists three days
    serve(done(), ended().map((r) => ({ ...r, sent_at: old, result: { ended_at: old } as never, settle: { ...r.settle, settled: { at: old } } as never })));
    act(() => publishCanvasRuns(TAB, SID));
    render(card(block()));
    await screen.findByTestId('plan-card-side');
    expect(screen.queryByTestId('plan-card-in-canvas')).toBeNull();
    fireEvent.click(screen.getByTestId('plan-card-runs'));
    expect(screen.getAllByTestId('rl-run')).toHaveLength(2);
  });
});

it('reads in Chinese', async () => {
  serve();
  await i18n.changeLanguage('zh');
  try {
    const { container } = await shown(block({ dirty: [{ wp: 'W4', count: 2 }] }));
    expect(dids()).toEqual([['sent', '派出 2 件：Comments kept；Edit in place']]);
    expect(screen.getByTestId('plan-card-files').lastChild!.textContent).toBe('Edit in place：这台电脑上有 2 个文件没提交，没有带过去');
    expect(container.textContent).not.toMatch(/swarmOut\./);
  } finally { await i18n.changeLanguage('en'); }
});
