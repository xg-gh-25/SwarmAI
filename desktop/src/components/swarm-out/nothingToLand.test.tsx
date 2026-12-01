/**
 * A task that delivers commits came back with none (backend core/swarm_out_settle
 * ``nothing_to_land``): nothing can be accepted, so the card never says "Awaiting
 * acceptance" or "waiting for the agent's verdict", and the dispatch track never shows
 * LAND passed: the run stands at RETURN, stopped, and re-run (or discard) is the way on.
 * The same holds once it is discarded (closed: the track ends at RETURN, not at JUDGE).
 */
import { describe, it, expect, vi, beforeAll } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import type { SwarmOutAction, SwarmOutRun } from '../../services/swarmOut';
import { RunOverlay } from './RunOverlay';
import { dispatchTrack } from './track';
import i18n from '../../i18n';

beforeAll(async () => { await i18n.changeLanguage('en'); });

vi.mock('../../services/swarmOut', () => ({
  swarmOutService: {
    accept: vi.fn(async () => undefined), manualLanded: vi.fn(async () => undefined),
    rerun: vi.fn(async () => undefined), stop: vi.fn(async () => undefined),
    discard: vi.fn(async () => ({ discarded: true, stopped: true })), answerAsk: vi.fn(),
    result: vi.fn(() => new Promise(() => {})), answer: vi.fn(), rerunSending: vi.fn(async () => null),
    swarmRun: vi.fn(async () => { throw new Error('not read'); }),
    returnPrepare: vi.fn(), returnLand: vi.fn(), refresh: vi.fn(),
  },
}));

const NOW = Date.parse('2026-12-01T01:00:00Z');
const A = (key: SwarmOutAction['key'], primary = false): SwarmOutAction => ({ key, primary });

function nothingBack(over: Partial<SwarmOutRun> = {}): SwarmOutRun {
  return {
    dispatch_id: 'so_b5e646681b31', hive_id: 'h1', hive: 'elastic', session_id: 'hs2',
    title: 'gaps leave the DDD', origin: 'swarm-out', sent_at: '2026-11-30T20:00:00Z',
    state: 'stopped', state_reason: 'idle', result_status: 'ok',
    project_agent: { brain: 'SwarmAI', mode: 'code-change', revision: 'r1', profile: 'full', returns: 'commits',
      execution: 'pipeline' },
    result: { ended: 'completed', provisional: false, ended_at: '2026-12-01T00:30:00Z', turns: 1,
      work: { repos: [{ dir: 'Hive/work/x/repos/swarmai', commits_total: 0, files: [], commits: [] }], files: [],
        human: { approved: 0, denied: 0, unanswered: 0, answered_questions: 0, said: 0 },
        steps: { total: 4, failed: 0, agents: 0, by_tool: {} }, changes: [], files_omitted: 0 },
      pipeline: null, checks: null, execution_check: null } as unknown as SwarmOutRun['result'],
    stage: 'stopped', why: 'nothing_to_land', actions: [A('rerun', true), A('open_session'), A('discard')],
    settle: { code: 'none', why_not: ['nothing_back', 'lessons'], settled: null },
    funnel: { gates: [], current: null, ask: null, reruns: 1 }, person_decisions: 0, needs_person: null,
    ...over,
  } as SwarmOutRun;
}

const card = (r: SwarmOutRun) => render(<RunOverlay runs={[r]} asks={[]} order={[r.dispatch_id]} id={r.dispatch_id} now={NOW}
  onSelect={vi.fn()} onSettled={vi.fn()} onClose={vi.fn()} onFileOpened={vi.fn()} onReload={vi.fn()} />);

const states = () => within(screen.getByTestId('swarm-out-card-track')).getAllByTestId('swarm-out-card-station')
  .map((s) => [s.dataset.station, s.dataset.state]);

describe('a commits run with nothing back', () => {
  it('the card of a commits run with nothing back never shows LAND passed or awaiting acceptance', () => {
    const r = nothingBack();
    // no live session answers for it: it is the person's to re-run or discard
    expect(dispatchTrack(r)).toEqual({ at: 'return', kind: 'you' });
    const view = card(r);
    expect(states()).toEqual([['sent', 'passed'], ['on_hive', 'passed'], ['return', 'here'], ['land', 'ahead'],
      ['judge', 'ahead']]);
    const text = document.body.textContent ?? '';
    expect(text).not.toContain('Awaiting acceptance');
    expect(text).not.toContain("waiting for the agent's verdict");
    expect(screen.getByTestId('swarm-out-review-stage').textContent).toContain('nothing came back to land');
    expect(screen.getByTestId('swarm-out-review-why-not').textContent).toContain('nothing came back to land');
    // re-run leads, discard is there, nothing to accept
    expect(screen.getByTestId('swarm-out-cmd-rerun').dataset.primary).toBe('true');
    expect(screen.queryByTestId('swarm-out-cmd-accept')).toBeNull();
    expect(screen.getByTestId('swarm-out-cmd-discard')).toBeTruthy();
    view.unmount();
    // the dispatching agent has it: still at RETURN, never past it
    expect(dispatchTrack(nothingBack({ needs_person: false }))).toEqual({ at: 'return', kind: 'judge' });
    // discarded: the track ends at RETURN, LAND and JUDGE not passed
    const closed = nothingBack({ stage: 'closed', why: 'discarded', actions: [],
      settle: { code: 'none', why_not: [], settled: { at: '2026-12-01T00:40:00Z', outcome: 'abandoned' } } as SwarmOutRun['settle'] });
    expect(dispatchTrack(closed)).toEqual({ at: 'return', kind: 'done' });
    card(closed);
    expect(states()).toEqual([['sent', 'passed'], ['on_hive', 'passed'], ['return', 'passed'], ['land', 'ahead'],
      ['judge', 'ahead']]);
  });
});
