/**
 * PipelineEval — how the pipelines did (the second tab of the Runs view's last 7 days).
 * Questions: does it read one verdict against the 15 days before, four numbers with their
 * change, the runs someone stepped into (each opening its card) and a table by Brain, with what
 * nothing records said as such (never 0); does cost compare like with like; do recorded stage
 * times draw the minutes per stage, and is there no chart without them?
 */
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import i18n from '../../i18n';
import { PipelineEval } from './PipelineEval';
import { allRows, type PipelineRow } from './pipelineRows';

beforeAll(async () => { await i18n.changeLanguage('en'); });
afterEach(cleanup);

const run = (o: Record<string, unknown>) => ({
  id: 'run_x', requirement: 'Req', status: 'completed', profile: 'full', progress: '8/8', cycleTimeMin: 20,
  tokensActual: null, createdAt: '2026-10-31T10:00:00Z', updatedAt: '2026-10-31T10:20:00Z', pauseKind: null,
  needsYou: false, landedAs: null, checkpointReason: null, ownerSessionId: 'owner-1', notLanded: false,
  reportPath: null, auditCard: null, finishedAt: '2026-10-31T10:20:00Z', activeS: null, billedTokens: 2_000_000,
  costUsd: null, humanDecisions: 0, interventions: { answers: 0, corrections: 0, rescues: 0, total: 0 },
  landing: 'landed', notLandedReason: null, rework: 0, audit: [], ...o,
}) as never;
const NOW = Date.parse('2026-11-01T12:00:00Z');
const onOpen = vi.fn();
const show = (rows: PipelineRow[]) => render(<PipelineEval rows={rows} now={NOW} onOpen={onOpen} />);

describe('PipelineEval', () => {
  it('recorded stage times draw the minutes per stage; none recorded, no chart', () => {
    show(allRows([{ project: 'P', runs: [run({ id: 't', stageTimeline: {
      build: { enteredAt: '2026-10-31T10:00:00Z', activeS: 900, waitS: 0 }, review: { enteredAt: '2026-10-31T10:15:00Z', activeS: 300, waitS: 120 } } })] }], []));
    const time = screen.getByTestId('pipeline-time');
    expect(within(time).getByTestId('pipeline-time-build').textContent).toContain('15 min');
    expect(within(time).getByTestId('pipeline-time-review').textContent).toContain('7 min');
    cleanup();
    show(allRows([{ project: 'P', runs: [run({ id: 'u' })] }], []));
    expect(screen.queryByTestId('pipeline-time')).toBeNull();
  });

  it('cost compares like with like; a change too small to show is the same', () => {
    const at = (d: number) => new Date(NOW - d * 86400_000).toISOString();
    const iv0 = { answers: 0, corrections: 0, rescues: 0, total: 0 };
    const rows = allRows([{ project: 'SwarmAI', runs: [
      // the last 15 days have dollars, the 15 before only tokens: compared in tokens
      run({ id: 'c1', createdAt: at(1), costUsd: 2, billedTokens: 4_000_000, interventions: iv0, knowledge: { used: 10, new: 1.04 } }),
      run({ id: 'p1', createdAt: at(20), costUsd: null, billedTokens: 2_000_000, interventions: iv0, knowledge: { used: 10, new: 1.0 } }),
    ] }], []);
    show(rows);
    expect(screen.getByTestId('pipeline-eval-cost-value').textContent).toBe('4.0M');
    expect(screen.getByTestId('pipeline-eval-cost-change').textContent).toContain('100%');
    expect(screen.getByTestId('pipeline-eval-cost-change').textContent).toContain('2.0M');
    expect(screen.getByTestId('pipeline-eval-cost-change').textContent).toContain('(worse)');
    // 1.00 → 1.04 written back: too small to show as 0.0, so as its percent
    const kc = screen.getByTestId('pipeline-eval-knowledge-change');
    expect(kc.textContent).toContain('4%');
    expect(kc.textContent).not.toContain('0.0 ');
    expect(kc.textContent).toContain('written back');
  });

  it('one verdict against the 15 days before, four numbers, who stepped in, by Brain', () => {
    const at = (d: number) => new Date(NOW - d * 86400_000).toISOString();
    const fin = (id: string, d: number, total: number, o: Record<string, unknown> = {}) => run({ id, requirement: id, createdAt: at(d),
      costUsd: null, interventions: { answers: total ? 1 : 0, corrections: total > 1 ? total - 1 : 0, rescues: 0, total }, ...o });
    const rows = allRows([
      { project: 'SwarmAI', runs: [fin('n1', 1, 0, { cycleTimeMin: 30 }), fin('n2', 2, 0, { cycleTimeMin: 50 }), fin('n3', 3, 2, { cycleTimeMin: 40 }),
        fin('p1', 20, 1, { cycleTimeMin: 20 }), fin('p2', 21, 1, { cycleTimeMin: 20 })] },
      { project: 'AIDLC', runs: [fin('a1', 4, 0)] },
    ], []);
    show(rows);
    // 3 of the last 15 days' 4 finished runs nobody stepped into; 0 of 2 before
    expect(screen.getByTestId('pipeline-eval-rate').textContent).toBe('75%');
    expect(screen.getByTestId('pipeline-eval-rate-of').textContent).toMatch(/^3 \/ 4 runs · 95% range \d+–\d+%$/);
    expect(screen.getByTestId('pipeline-eval-rate-was').textContent).toContain('75 points');
    expect(screen.getAllByTestId('pipeline-eval-day')).toHaveLength(30);
    // what nothing records says so, never 0; a time that grew reads as worse
    expect(screen.getByTestId('pipeline-eval-knowledge-value').textContent).toBe('not recorded');
    expect(screen.getByTestId('pipeline-eval-cost-value').textContent).toContain('M');           // tokens recorded, $ not
    expect(screen.getByTestId('pipeline-eval-cycle-change').getAttribute('data-good')).toBe('false');
    expect(screen.getByTestId('pipeline-eval-started-change').getAttribute('data-good')).toBe('true');
    // the run someone stepped into, how, and it opens its card
    const st = screen.getByTestId('pipeline-eval-stepped-n3');
    expect(within(st).getByTestId('pipeline-eval-how').textContent).toContain('answered 1 time');
    expect(within(st).getByTestId('pipeline-eval-how').textContent).toContain('corrected 1 time');
    expect(screen.queryByTestId('pipeline-eval-stepped-p1')).toBeNull();                        // before the 15 days
    expect(screen.getAllByTestId('pipeline-eval-brain').map((r) => r.firstElementChild?.textContent)).toEqual(['SwarmAI', 'AIDLC']);
    expect(screen.getByTestId('pipeline-eval').textContent).not.toMatch(/S7|①|Human on the loop/);
    fireEvent.click(st);
    expect(onOpen).toHaveBeenCalledWith('n3');
  });
});
