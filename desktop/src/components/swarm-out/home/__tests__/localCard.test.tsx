/**
 * A pipeline of this machine from the Runs view: its card (layout/PipelineRunCard) over the page.
 * Questions: do its commands come from the backend and go through the run's own routes; does
 * answering continue in its session; do previous and next walk what waits on the person; does
 * a settled one leave that walk?
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

const api = vi.hoisted(() => ({ analytics: vi.fn(), view: vi.fn(), resume: vi.fn(), answer: vi.fn(), landed: vi.fn(), patch: vi.fn(), go: vi.fn() }));
vi.mock('../../../../services/pipelines', () => ({
  pipelinesService: { fetchAnalytics: () => api.analytics(), fetchRunView: (id: string) => api.view(id), fetchActivePipelines: () => Promise.resolve([]),
    resumeRun: (id: string) => api.resume(id), answerDecision: (id: string, req: string, opt: string) => api.answer(id, req, opt),
    confirmLanded: (id: string, c: Record<string, string>) => api.landed(id, c) },
}));
vi.mock('../../../../services/api', async (orig) => ({ ...(await orig<typeof import('../../../../services/api')>()), default: { patch: (url: string) => api.patch(url) } }));
vi.mock('../../../../services/swarmOut', () => ({ swarmOutService: { runs: async () => ({ runs: [], asks: [], answered: [], errors: [] }), plans: async () => [] } }));
vi.mock('../../../layout/continueInSession', () => ({ continueInSession: (...a: unknown[]) => api.go(...a) }));

import i18n from '../../../../i18n';
import { NOW } from '../../list/__tests__/testRuns';
import { RunBoard } from '../../RunBoard';
import { _resetSharedPolls } from '../../runsPoll';
import { analytics, local, localAsks, localStopped } from './homeRuns';

const VIEW = (o: Record<string, unknown> = {}) => ({
  summary: localAsks('run_ask'),
  detail: {
    id: 'run_ask', project: 'SwarmAI', requirement: 'Pick storage', status: 'paused', profile: 'full', cycleTimeMin: null,
    reportMd: '', reportPath: null, reflectLessons: ['a lesson'], commits: [], checkpointReason: null, pauseKind: 'decision',
    ownerSessionId: 'owner-1', needsYou: true, landedAs: null, createdAt: '2026-10-31T10:00:00Z', updatedAt: '',
    auditCard: null, continuePrompt: 'Continue pipeline run run_ask (project SwarmAI)',
    decision: { requestId: 'q1', kind: null, question: 'Which storage?', whyEvidenceInsufficient: null,
      options: [{ id: 'a', choice: 'files', consequence: 'simple', reversible: true, risk: 'low' }] },
  },
  stages: [{ name: 'evaluate', status: 'completed', attempts: 1 }, { name: 'build', status: 'open', attempts: 2 }],
  interventions: { answers: [], corrections: [{ at: '2026-10-31T10:05:00', text: 'use the other table' }], rescues: [] },
  acceptance: [{ id: 'R1.1', text: 'a stored row → it reads back' }],
  actions: [{ key: 'answer', primary: true }, { key: 'cancel', primary: false }, { key: 'open_session', primary: false }],
  ...o,
});

beforeEach(async () => {
  await i18n.changeLanguage('en');
  _resetSharedPolls();
  api.analytics.mockResolvedValue(analytics({ SwarmAI: [localAsks('run_ask'), localStopped('run_stop'), local('run_drop', { status: 'abandoned', needsYou: true })] }));
  api.view.mockResolvedValue(VIEW());
  api.resume.mockResolvedValue({ ownerSessionId: 'owner-1' });
  api.answer.mockResolvedValue({ ownerSessionId: 'owner-1' });
  api.landed.mockResolvedValue({ '': 'abc1234' });
  api.patch.mockResolvedValue({});
  api.go.mockResolvedValue(true);
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

const open = async () => {
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><RunBoard now={NOW} /></QueryClientProvider>);
  await screen.findAllByTestId('sh-wait');
};
const press = (id: string) => fireEvent.click(screen.getAllByTestId('sh-wait').find((e) => e.dataset.key === id)!.querySelector('[data-testid="sh-wait-open"]')!);

describe('a pipeline of this machine', () => {
  it('a local row opens its big card; answering continues in its session', async () => {
    await open();
    press('run_ask');
    await waitFor(() => expect(screen.getByTestId('pipeline-card-commands')).toBeInTheDocument());
    expect(api.view).toHaveBeenCalledWith('run_ask');
    expect(screen.getByTestId('pipeline-card-acceptance').textContent).toContain('a stored row → it reads back');
    expect(screen.getByTestId('pipeline-card-position').textContent).toContain('1 / 3');
    expect(screen.getByTestId('pipeline-card-cmd-cancel')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('pipeline-card-tab-autonomy'));
    expect(screen.getByTestId('pipeline-card-autonomy').textContent).toContain('use the other table');
    fireEvent.click(screen.getByTestId('pipeline-card-option-a'));
    await waitFor(() => expect(api.answer).toHaveBeenCalledWith('run_ask', 'q1', 'a'));
    await waitFor(() => expect(api.go).toHaveBeenCalled());
    expect(api.go.mock.calls[0][0]).toBe('owner-1');
    expect(api.go.mock.calls[0][1]).toContain('I answered decision q1');
    expect(api.go.mock.calls[0][1]).toContain('Continue pipeline run run_ask');
    await waitFor(() => expect(screen.queryByTestId('pipeline-card')).toBeNull());
  });

  it('resume, cancel and confirm landed go through the run\'s routes', async () => {
    api.go.mockResolvedValue(false);
    await open();
    api.view.mockResolvedValue(VIEW({ actions: [{ key: 'resume', primary: true }, { key: 'cancel', primary: false }] }));
    press('run_ask');
    await waitFor(() => expect(screen.getByTestId('pipeline-card-cmd-cancel')).toBeInTheDocument());
    expect(screen.getByTestId('pipeline-card-position').textContent).toContain('1 / 3');
    fireEvent.click(screen.getByTestId('pipeline-card-cmd-cancel'));
    await waitFor(() => expect(api.patch).toHaveBeenCalledWith('/pipelines/run_ask/cancel'));
    // settled: it leaves the J / K order, and its commands stay off until fresh ones come
    await waitFor(() => expect(screen.queryByTestId('pipeline-card-position')).toBeNull());
    expect((screen.getByTestId('pipeline-card-cmd-resume') as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByTestId('pipeline-card-close'));

    press('run_ask');
    await waitFor(() => expect(screen.getByTestId('pipeline-card-cmd-resume')).toBeInTheDocument());
    fireEvent.click(screen.getByTestId('pipeline-card-cmd-resume'));
    await waitFor(() => expect(api.resume).toHaveBeenCalledWith('run_ask'));
    await waitFor(() => expect(screen.getByTestId('pipeline-card-note')).toBeInTheDocument());   // no tab took it: says where
    fireEvent.click(screen.getByTestId('pipeline-card-close'));

    api.view.mockResolvedValue(VIEW({ actions: [{ key: 'confirm_landed', primary: true }],
      detail: { ...VIEW().detail, id: 'run_drop', decision: null } }));
    fireEvent.click(screen.getByTestId('sh-still'));
    fireEvent.click(screen.getByTestId('sh-still-run'));
    await waitFor(() => expect(screen.getByTestId('pipeline-card-cmd-confirm_landed')).toBeInTheDocument());
    fireEvent.click(screen.getByTestId('pipeline-card-cmd-confirm_landed'));
    const box = screen.getByTestId('pipeline-card-confirm-input') as HTMLTextAreaElement;
    expect(box.rows).toBeGreaterThanOrEqual(4);                        // a big box for what the person writes
    const submit = screen.getByTestId('pipeline-card-confirm-submit') as HTMLButtonElement;
    fireEvent.change(box, { target: { value: 'not a commit' } });
    expect(submit.disabled).toBe(true);
    fireEvent.change(box, { target: { value: 'repo=abc1234' } });
    fireEvent.click(submit);
    await waitFor(() => expect(api.landed).toHaveBeenCalledWith('run_drop', { repo: 'abc1234' }));
  });
});
