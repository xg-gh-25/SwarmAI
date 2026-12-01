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
import type { OpenRun } from '../../../services/swarmOut';
import type { BackgroundAgent } from '../../../stores/backgroundAgentsStore';
import { swarmOutService } from '../../../services/swarmOut';
import { closeVerdict, confirmAsk, confirmClose, evaluateClose, heldByRefusal, readRunsForClose, tabWork, type CloseEvaluation, type CloseState, type CloseWork } from '../closeTabWork';

vi.mock('../../../services/swarmOut', () => ({ swarmOutService: { openRuns: vi.fn(), handOver: vi.fn(async () => ({ moved: [] })) } }));

const SID = 's-aaa111';
const HEIR = 's-swarmout';

/** one open run of the session, as the backend lists it (open_runs_of) */
function run(id: string, over: Partial<OpenRun> = {}): OpenRun {
  return { dispatch_id: id, title: `task ${id}`, part_of_pipeline: false, ...over };
}
const runs = (...rs: OpenRun[]): OpenRun[] => rs;
const agent = (status: BackgroundAgent['status'], description = 'review X'): BackgroundAgent =>
  ({ toolUseId: `t-${Math.random()}`, description, status });
const idle: CloseWork = { streaming: false, agents: [], runs: [], leadRuns: [], runsUnknown: false };

describe('tabWork', () => {
  it("takes the backend's open runs as they are, parts of a Swarm Run apart", () => {
    const w = tabWork({ sessionId: SID, streaming: false, agents: [], runs: runs(
      run('so_open'),
      run('so_part', { part_of_pipeline: true }),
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
  it("reads the session's open runs from the backend", async () => {
    const asked: string[] = [];
    expect(await readRunsForClose(SID, async (sid) => { asked.push(sid); return { runs: fresh }; }, 50)).toBe(fresh);
    expect(asked).toEqual([SID]);
  });
  it('a failed read is not known', async () => {
    expect(await readRunsForClose(SID, async () => { throw new Error('down'); }, 50)).toBeNull();
  });
  it('a read that hangs is not known after the hang guard', async () => {
    expect(await readRunsForClose(SID, () => new Promise(() => {}), 20)).toBeNull();
  });
});

describe('heldByRefusal', () => {
  it('a refused delete whose runs this read cannot see stays refused, said', () => {
    const work = { ...idle, runsUnknown: true };
    expect(heldByRefusal({ sessionId: SID, work, verdict: { kind: 'confirm' } }).verdict)
      .toEqual({ kind: 'block', reason: 'refused' });
    expect(heldByRefusal({ sessionId: SID, work: idle, verdict: { kind: 'close' } }).verdict)
      .toEqual({ kind: 'block', reason: 'refused' });
    const shown = { sessionId: SID, work: idle, verdict: { kind: 'handover' as const, to: HEIR } };
    expect(heldByRefusal(shown)).toBe(shown);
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

  it('a delete the backend refuses for runs brings the dialog back with the runs of now', async () => {
    const refusal = new Error('409');
    const { d } = deps([evOf({}), withRuns], {
      close: vi.fn(async () => { throw refusal; }),
      refusedForRuns: (e) => e === refusal,
    });
    expect(await confirmClose({ kind: 'confirm' }, d)).toMatchObject({ kind: 'ask', failed: 'left',
      ev: { verdict: { kind: 'handover' } } });
  });

  it('a refused delete whose runs this read cannot see is held, not offered again', async () => {
    const refusal = new Error('409');
    const { d } = deps([evOf({}), evOf({ runsUnknown: true })], {
      close: vi.fn(async () => { throw refusal; }),
      refusedForRuns: (e) => e === refusal,
    });
    expect(await confirmClose({ kind: 'confirm' }, d)).toMatchObject({ kind: 'ask',
      ev: { verdict: { kind: 'block', reason: 'refused' } } });
  });

  it('a final step that fails for another reason is not taken for a refusal', async () => {
    const { d } = deps([evOf({})], { close: vi.fn(async () => { throw new Error('500'); }), refusedForRuns: () => false });
    await expect(confirmClose({ kind: 'confirm' }, d)).rejects.toThrow('500');
  });

  it('a tab closed meanwhile is not closed again', async () => {
    const { d } = deps([evOf({})], { tabOpen: () => false });
    expect(await confirmClose({ kind: 'confirm' }, d)).toEqual({ kind: 'gone' });
    expect(d.close).not.toHaveBeenCalled();
  });
});

describe('confirmAsk', () => {
  it('a delete hands the runs over as a delete, reads only the runs, and ends with the delete', async () => {
    const runsNow = [runs(run('so_1')), runs()];
    let n = 0;
    vi.mocked(swarmOutService.openRuns).mockImplementation(async () => ({ runs: runsNow[Math.min(n++, 1)] }));
    const deleteSession = vi.fn(async () => {});
    const closeTab = vi.fn();
    const out = await confirmAsk({ action: 'delete', tabId: '', sessionId: SID }, { kind: 'handover', to: HEIR }, {
      closeState: () => { throw new Error('a delete reads no tab'); },
      deleteState: (sid) => ({ sessionId: sid, streaming: false, agents: [], heir: HEIR }),
      tabOpen: () => false,
      stillWorking: () => true,
      closeTab,
      deleteSession,
    });
    expect(out).toEqual({ kind: 'closed' });
    expect(swarmOutService.handOver).toHaveBeenCalledWith(SID, HEIR, 'session_deleted');
    expect(deleteSession).toHaveBeenCalledWith(SID);
    expect(closeTab).not.toHaveBeenCalled();
  });
});
