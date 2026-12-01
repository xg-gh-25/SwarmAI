/**
 * The close of a chat tab that still works (pages/chat/closeTabWork): what it reads, the
 * verdict, and what the person's confirmation does. The invariants:
 * - a session's open Hive runs never close with the tab silently: they are handed to the
 *   Swarm Out tab's session first, or the close is refused;
 * - a Swarm Run's parts are never handed over: the close is refused;
 * - the tab closes only once its session answers for no open run: after a hand-over that
 *   moved them all; a failed, hung or partial one keeps the tab;
 * - the confirmation acts on the judgment of now, never on what the dialog showed;
 * - a runs read that does not answer never makes every tab unclosable.
 */
import { describe, it, expect, vi } from 'vitest';
import type { SwarmOutRun, SwarmOutRuns } from '../../../services/swarmOut';
import type { BackgroundAgent } from '../../../stores/backgroundAgentsStore';
import { closeVerdict, confirmClose, evaluateClose, readRunsForClose, tabWork, type CloseEvaluation, type CloseState, type CloseWork } from '../closeTabWork';

vi.mock('../../../services/swarmOut', () => ({ swarmOutService: { runs: vi.fn() } }));

const SID = 's-aaa111';
const HEIR = 's-swarmout';

function run(id: string, over: Partial<SwarmOutRun> = {}): SwarmOutRun {
  return {
    dispatch_id: id, title: `task ${id}`, owner_session: SID, dispatched_from: SID,
    settle: { code: 'none', why_not: ['nothing_back'], settled: null },
    ...over,
  } as unknown as SwarmOutRun;
}
const runs = (...rs: SwarmOutRun[]): SwarmOutRuns => ({ runs: rs, asks: [], errors: [] } as unknown as SwarmOutRuns);
const agent = (status: BackgroundAgent['status'], description = 'review X'): BackgroundAgent =>
  ({ toolUseId: `t-${Math.random()}`, description, status });
const idle: CloseWork = { streaming: false, agents: [], runs: [], leadRuns: [], runsUnknown: false };

describe('tabWork', () => {
  it('lists only the open runs this session answers for, parts of a Swarm Run apart', () => {
    const w = tabWork({ sessionId: SID, streaming: false, agents: [], runs: runs(
      run('so_open'),
      run('so_landed', { settle: { code: 'landed', why_not: [], settled: { at: 'x' } } as SwarmOutRun['settle'] }),
      run('so_other', { owner_session: 's-other', dispatched_from: 's-other' }),
      run('so_handed', { owner_session: 's-new', dispatched_from: SID }),   // handed over already
      run('so_part', { parent_run: 'run_0123456789ab' }),
    ) });
    expect(w.runs.map((r) => r.dispatchId)).toEqual(['so_open']);
    expect(w.leadRuns.map((r) => r.dispatchId)).toEqual(['so_part']);
    expect(w.runsUnknown).toBe(false);
  });

  it('counts running background agents only', () => {
    const w = tabWork({ sessionId: SID, streaming: true, agents: [agent('running', 'a'), agent('completed', 'b'), agent('lost', 'c')], runs: runs() });
    expect(w.agents).toEqual(['a']);
    expect(w.streaming).toBe(true);
  });

  it('a tab with no session has no runs and needs no runs answer', () => {
    expect(tabWork({ sessionId: undefined, streaming: false, agents: [], runs: null })).toEqual(idle);
  });

  it('a session tab with no runs answer says the runs are not known', () => {
    expect(tabWork({ sessionId: SID, streaming: false, agents: [], runs: null }).runsUnknown).toBe(true);
  });
});

describe('closeVerdict', () => {
  it('an idle tab closes', () => {
    expect(closeVerdict(idle, HEIR, SID)).toEqual({ kind: 'close' });
  });
  it('a stream, running agents or unknown runs are confirmed', () => {
    expect(closeVerdict({ ...idle, streaming: true }, HEIR, SID).kind).toBe('confirm');
    expect(closeVerdict({ ...idle, agents: ['a'] }, HEIR, SID).kind).toBe('confirm');
    expect(closeVerdict({ ...idle, runsUnknown: true }, HEIR, SID).kind).toBe('confirm');
  });
  it('open runs go to the Swarm Out session, even while streaming', () => {
    const w = { ...idle, streaming: true, runs: [{ dispatchId: 'so_1', title: 't' }] };
    expect(closeVerdict(w, HEIR, SID)).toEqual({ kind: 'handover', to: HEIR });
  });
  it('open runs with no Swarm Out session to take them: refused', () => {
    const w = { ...idle, runs: [{ dispatchId: 'so_1', title: 't' }] };
    expect(closeVerdict(w, undefined, SID)).toEqual({ kind: 'block', reason: 'no_heir' });
    expect(closeVerdict(w, SID, SID)).toEqual({ kind: 'block', reason: 'no_heir' });
  });
  it("a Swarm Run's parts are never handed over: refused, whatever else holds", () => {
    const w = { ...idle, runs: [{ dispatchId: 'so_1', title: 't' }], leadRuns: [{ dispatchId: 'so_2', title: 'p' }] };
    expect(closeVerdict(w, HEIR, SID)).toEqual({ kind: 'block', reason: 'lead' });
  });
});

describe('readRunsForClose', () => {
  const fresh = runs(run('so_fresh'));
  const cached = runs(run('so_cached'));
  it('reads fresh', async () => {
    expect(await readRunsForClose(async () => fresh, () => cached, 50)).toBe(fresh);
  });
  it('a failed read falls back to the cached answer, else null', async () => {
    expect(await readRunsForClose(async () => { throw new Error('down'); }, () => cached, 50)).toBe(cached);
    expect(await readRunsForClose(async () => { throw new Error('down'); }, () => null, 50)).toBeNull();
  });
  it('a read that hangs falls back after the hang guard', async () => {
    expect(await readRunsForClose(() => new Promise<SwarmOutRuns>(() => {}), () => cached, 20)).toBe(cached);
  });
});

describe('evaluateClose', () => {
  const st = (over: Partial<CloseState> = {}): CloseState => ({ sessionId: SID, streaming: false, agents: [], heir: HEIR, ...over });

  it('judges the tab as it is once the runs answered', async () => {
    let now = st();
    const ev = await evaluateClose(() => now, async () => { now = st({ streaming: true }); return runs(run('so_1')); });
    expect(ev.verdict).toEqual({ kind: 'handover', to: HEIR });
    expect(ev.work.streaming).toBe(true);
  });

  it('a tab that got its session during the read is read again for that session', async () => {
    let now = st({ sessionId: undefined });
    const reads: string[] = [];
    const ev = await evaluateClose(() => now, async () => {
      reads.push(now.sessionId ?? '-');
      return runs(run('so_1'));
    });
    expect(reads).toEqual([]);                 // no session, nothing read
    expect(ev.verdict.kind).toBe('close');
    now = st({ sessionId: 's-old' });
    const ev2 = await evaluateClose(() => now, async () => {
      reads.push(now.sessionId ?? '-');
      now = st();                              // the tab moved to SID meanwhile
      return runs(run('so_1'));
    });
    expect(reads).toEqual(['s-old', SID]);
    expect(ev2.sessionId).toBe(SID);
    expect(ev2.verdict.kind).toBe('handover');
  });

  it('the heir is the Swarm Out session of now', async () => {
    const ev = await evaluateClose(() => st({ heir: 's-new-heir' }), async () => runs(run('so_1')));
    expect(ev.verdict).toEqual({ kind: 'handover', to: 's-new-heir' });
  });
});

describe('confirmClose', () => {
  const evOf = (w: Partial<CloseWork>, heir: string = HEIR): CloseEvaluation => {
    const work = { ...idle, ...w };
    return { sessionId: SID, work, verdict: closeVerdict(work, heir, SID) };
  };
  const withRuns = evOf({ runs: [{ dispatchId: 'so_1', title: 't' }] });
  const deps = (evals: CloseEvaluation[], over: Partial<Parameters<typeof confirmClose>[1]> = {}) => {
    const order: string[] = [];
    let n = 0;
    return {
      order,
      d: {
        evaluate: vi.fn(async () => evals[Math.min(n++, evals.length - 1)]),
        handOver: vi.fn(async () => { order.push('handOver'); }),
        tabOpen: () => true,
        stillWorking: () => false,
        close: vi.fn((_sid: string | undefined, force: boolean) => { order.push(`close:${force}`); }),
        ...over,
      },
    };
  };

  it('hands the runs over first, reads again, then closes', async () => {
    const { order, d } = deps([withRuns, evOf({})]);
    expect(await confirmClose({ kind: 'handover', to: HEIR }, d)).toEqual({ kind: 'closed' });
    expect(d.handOver).toHaveBeenCalledWith(SID, HEIR);
    expect(order).toEqual(['handOver', 'close:false']);
  });

  it('runs that did not move keep the tab, said', async () => {
    const { d } = deps([withRuns, withRuns]);
    const out = await confirmClose({ kind: 'handover', to: HEIR }, d);
    expect(out).toMatchObject({ kind: 'ask', failed: 'left' });
    expect(d.close).not.toHaveBeenCalled();
  });

  it('a hand-over that fails keeps the tab, said', async () => {
    const { d } = deps([withRuns, withRuns], { handOver: vi.fn(async () => { throw new Error('400'); }) });
    expect(await confirmClose({ kind: 'handover', to: HEIR }, d)).toMatchObject({ kind: 'ask', failed: 'handover' });
    expect(d.close).not.toHaveBeenCalled();
  });

  it('a hand-over that hangs counts as failed after its guard', async () => {
    const { d } = deps([withRuns, withRuns], { handOver: () => new Promise(() => {}), handOverHangMs: 20 });
    expect(await confirmClose({ kind: 'handover', to: HEIR }, d)).toMatchObject({ kind: 'ask', failed: 'handover' });
  });

  it('a hand-over the server finished although its answer was lost still closes', async () => {
    const { d } = deps([withRuns, evOf({})], { handOver: vi.fn(async () => { throw new Error('lost'); }) });
    expect(await confirmClose({ kind: 'handover', to: HEIR }, d)).toEqual({ kind: 'closed' });
  });

  it('runs sent while a "close anyway" dialog was open are shown, not closed over', async () => {
    const { d } = deps([withRuns]);
    expect(await confirmClose({ kind: 'confirm' }, d)).toMatchObject({ kind: 'ask', ev: { verdict: { kind: 'handover' } } });
    expect(d.close).not.toHaveBeenCalled();
    expect(d.handOver).not.toHaveBeenCalled();
  });

  it('a refusal that holds now closes nothing', async () => {
    const { d } = deps([evOf({ runs: [{ dispatchId: 'so_1', title: 't' }] }, '')]);
    expect(await confirmClose({ kind: 'handover', to: HEIR }, d)).toMatchObject({ kind: 'ask', ev: { verdict: { kind: 'block' } } });
    expect(d.handOver).not.toHaveBeenCalled();
  });

  it('stops what still runs at the confirmation, not what ran when the dialog opened', async () => {
    const a = deps([evOf({ streaming: true })], { stillWorking: () => true });
    await confirmClose({ kind: 'confirm' }, a.d);
    expect(a.order).toEqual(['close:true']);
    const b = deps([evOf({})], { stillWorking: () => false });
    await confirmClose({ kind: 'confirm' }, b.d);
    expect(b.order).toEqual(['close:false']);
  });

  it('a tab closed meanwhile is not closed again', async () => {
    const { d } = deps([evOf({})], { tabOpen: () => false });
    expect(await confirmClose({ kind: 'confirm' }, d)).toEqual({ kind: 'gone' });
    expect(d.close).not.toHaveBeenCalled();
  });
});
