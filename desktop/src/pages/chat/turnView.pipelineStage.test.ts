/**
 * turnView — backend-observed pipeline stage rows.
 *
 * What is tested:
 * - a `pipeline_stage` content block (written by the backend from run.json,
 *   core/pipeline_stage_events.py) becomes a `stage` unit: never folded, in content
 *   order, splitting the surrounding process into two segments.
 */
import { describe, it, expect } from 'vitest';
import type { ContentBlock, PipelineStageContent } from '../../types';
import { deriveTurnView } from './turnView';

const tu = (id: string, summary = 'Running: ls'): ContentBlock =>
  ({ type: 'tool_use', id, name: 'Bash', summary, category: 'bash' }) as ContentBlock;
const tx = (text: string): ContentBlock => ({ type: 'text', text }) as ContentBlock;
const stage = (over: Partial<PipelineStageContent> = {}): PipelineStageContent => ({
  type: 'pipeline_stage', runId: 'run_t1', stage: 'build', status: 'completed', ordinal: 5,
  position: 4, total: 8, profile: 'full', next: 'review', nextOrdinal: 6,
  gate: { name: 'GATE 1', verdict: 'WARN' }, summary: null, at: '2026-10-17T22:00:00+08:00',
  ...over,
});

describe('deriveTurnView — pipeline_stage blocks', () => {
  it('a stage block is its own unit between two process segments', () => {
    const view = deriveTurnView([tu('a'), stage(), tu('b'), tx('done')], false);
    expect(view.units.map((u) => u.kind)).toEqual(['process', 'stage', 'process', 'outcome']);
    const s = view.units[1];
    expect(s.kind === 'stage' && s.block.stage).toBe('build');
    // not counted as a step of either segment
    const steps = view.units.filter((u) => u.kind === 'process')
      .flatMap((u) => (u.kind === 'process' ? u.steps : []));
    expect(steps.every((st) => st.kind === 'tool')).toBe(true);
  });

  it('a stage block after the last tool call is still a stage, not the answer', () => {
    const view = deriveTurnView([tu('a'), stage({ stage: 'reflect', ordinal: 10, next: null, nextOrdinal: null })], false);
    expect(view.units.map((u) => u.kind)).toEqual(['process', 'stage']);
    expect(view.copyText).toBe('');
  });

  it('several stage rows keep content order', () => {
    const view = deriveTurnView([
      stage({ stage: 'think', ordinal: 2, next: 'plan', nextOrdinal: 3 }),
      tu('a'),
      stage({ stage: 'plan', ordinal: 3, next: 'build', nextOrdinal: 5 }),
    ], false);
    const stages = view.units.flatMap((u) => (u.kind === 'stage' ? [u.block.stage] : []));
    expect(stages).toEqual(['think', 'plan']);
  });
});
