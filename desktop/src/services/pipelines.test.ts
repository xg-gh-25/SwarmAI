/** Tests Pipeline API snake_case to camelCase mapping. */
import { describe, expect, it, vi } from 'vitest';

const { apiPatch, apiGet } = vi.hoisted(() => ({ apiPatch: vi.fn(), apiGet: vi.fn() }));
vi.mock('./api', () => ({ default: { patch: apiPatch, get: apiGet } }));

import { pipelineToCamelCase, pipelinesService, runSummaryToCamel } from './pipelines';

describe('pipelineToCamelCase', () => {
  it('maps the renderer-owned audit card', () => {
    const run = pipelineToCamelCase({
      id: 'run_x', project: 'P', requirement: 'x', status: 'completed',
      progress: '6/6', updated_at: '2026-10-22T00:00:00Z',
      audit_card: 'Run Audit · run_x',
    });
    expect(run.auditCard).toBe('Run Audit · run_x');
  });
});


describe('pipelinesService.resumeRun', () => {
  it('calls the protocol-aware resume endpoint', async () => {
    apiPatch.mockResolvedValueOnce({});
    await pipelinesService.resumeRun('run_v1');
    expect(apiPatch).toHaveBeenCalledWith('/pipelines/run_v1/resume');
  });
});

describe('runSummaryToCamel — the Project Agent kind of work', () => {
  it('reads agent_mode, null when the run records none', () => {
    expect(runSummaryToCamel({ id: 'run_a', agent_mode: 'code-change' }).agentMode).toBe('code-change');
    expect(runSummaryToCamel({ id: 'run_a', agent_mode: null }).agentMode).toBeNull();
    expect(runSummaryToCamel({ id: 'run_a' }).agentMode).toBeNull();
  });
});

describe('pipelinesService.fetchRunView — feature checks', () => {
  it('reads a row whose screenshots were cleared', async () => {
    const row = { feature: 'f', walk: 'w', project: 'regular', result: 'pass', preExisting: false };
    apiGet.mockResolvedValueOnce({ data: {
      summary: { id: 'run_x' }, detail: { id: 'run_x' },
      featureChecks: [{ repo: 'app', blocking: true, rows: [
        { ...row, files: [], cleared: true }, { ...row, files: ['/r/0-shot.png'] }] }],
    } });
    const view = await pipelinesService.fetchRunView('run_x');
    expect(view?.featureChecks[0].rows.map((r) => r.cleared)).toEqual([true, false]);
  });
});

describe('pipelinesService.fetchAnalytics', () => {
  it('a failed read throws: it is never "no runs"', async () => {
    apiGet.mockRejectedValueOnce(new Error('down'));
    await expect(pipelinesService.fetchAnalytics()).rejects.toThrow('down');
    apiGet.mockResolvedValueOnce({ data: {} });
    expect((await pipelinesService.fetchAnalytics()).byProject).toEqual([]);
  });
});
