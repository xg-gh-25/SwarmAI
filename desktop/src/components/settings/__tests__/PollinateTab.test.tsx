/**
 * How well what Pollinate makes passes its own checks, on the Quality page: the first-pass
 * share against the days before, four numbers, which checks fail most, what the guard
 * stopped; one of those opens its work on Outputs. No work: nothing is measured or asked for.
 */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const svc = vi.hoisted(() => ({ fetchWorks: vi.fn(), fetchEval: vi.fn() }));
vi.mock('../../../services/pollinate', async (importOriginal) => ({ ...await importOriginal<object>(), pollinateService: svc }));
import { pageFiles } from '../../places/pageFiles';
import { ApiError } from '../../../services/api';
import { workToCamel } from '../../../services/pollinate';
import { PollinateTab } from '../PollinateTab';

const DECK = workToCamel({ path: 'Projects/P/assets/deck', in_workspace: true, kind: 'deck', title: 'Roadmap', brain: 'P', main_output: 'Projects/P/assets/deck/out/deck.html' });
const EVAL = {
  days: 15, rate: { cur: { passed: 17, revisions: 25, pct: 68 }, prev: { passed: 7, revisions: 17, pct: 41 } },
  daily: Array.from({ length: 30 }, (_, i) => ({ date: `d${i}`, firstPass: i % 3, later: 0, notPassed: 0 })),
  worksChanged: { cur: 9, prev: 3 }, versionsMedian: { cur: 4, prev: 6 }, personVersions: { cur: 7, prev: 11 }, guardBlocks: { cur: 3, prev: 5 },
  checkHits: [{ check: 'font_floor', count: 11, topTitle: 'Roadmap', topCount: 5 }],
  guardList: [{ path: DECK.path, title: 'Roadmap', version: 'v005', at: null, violations: ['page 9 changed'] }],
};
const onOutputs = vi.fn();
const show = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><PollinateTab onOutputs={onOutputs} /></QueryClientProvider>);
beforeEach(() => { onOutputs.mockReset(); svc.fetchWorks.mockReset().mockResolvedValue({ works: [DECK], skipped: 0 }); svc.fetchEval.mockReset().mockResolvedValue(EVAL); });
afterEach(() => { cleanup(); act(() => pageFiles.reset()); });

describe('PollinateTab', () => {
  it('shows the first-pass rate against the days before, four numbers and the checks that fail most', async () => {
    show();
    const rate = await screen.findByTestId('pollinate-eval-rate');
    expect(rate).toHaveTextContent('68% · 17 / 25');
    expect(screen.getByTestId('pollinate-eval')).toHaveTextContent('41%');
    expect(screen.getAllByTestId('pollinate-eval-number')).toHaveLength(4);
    expect(screen.getByTestId('pollinate-eval-hits')).toHaveTextContent('font_floor');
  });

  it('what the guard stopped is never in the attention colour, and opens its work on Outputs', async () => {
    show();
    const guard = await screen.findByTestId('pollinate-eval-guard');
    expect(guard.innerHTML).not.toMatch(/status-warning|status-error/);
    fireEvent.click(screen.getByTestId('pollinate-guard-open'));
    expect(onOutputs).toHaveBeenCalled();
    expect(pageFiles.of('outputs').file?.path).toBe(DECK.mainOutput);
  });

  it('one with no file to show, or gone, is told and leads nowhere', async () => {
    svc.fetchWorks.mockResolvedValue({ works: [{ ...DECK, mainOutput: null }], skipped: 0 });
    svc.fetchEval.mockResolvedValue({ ...EVAL, guardList: [EVAL.guardList[0], { ...EVAL.guardList[0], path: 'gone', title: 'Gone' }] });
    show();
    expect(await screen.findAllByTestId('pollinate-guard')).toHaveLength(2);
    expect(screen.queryByTestId('pollinate-guard-open')).toBeNull();
  });

  it('with no work: says so, and asks for nothing', async () => {
    svc.fetchWorks.mockResolvedValue({ works: [], skipped: 0 });
    show();
    expect(await screen.findByTestId('pollinate-eval-empty')).toBeInTheDocument();
    expect(svc.fetchEval).not.toHaveBeenCalled();
  });

  it('a refusal and an outage are told apart, and tried again', async () => {
    svc.fetchEval.mockReset().mockRejectedValueOnce(new ApiError({ code: 'VALIDATION_FAILED', message: 'bad' }, 422)).mockResolvedValue(EVAL);
    show();
    const err = await screen.findByTestId('pollinate-eval-error');
    expect(err).toHaveTextContent('HTTP 422');
    expect(err).not.toHaveTextContent('backend may be unavailable');
    fireEvent.click(screen.getByTestId('pollinate-eval-retry'));
    expect(await screen.findByTestId('pollinate-eval-rate')).toBeInTheDocument();
  });
});
