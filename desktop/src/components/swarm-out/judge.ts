/**
 * Autonomy Judge rules (pure): the tag state and the one-sentence summary shown by
 * JudgeTag. The state is the worst verdict, not an average — any BLOCK makes the run
 * BLOCK (Run Isolation and Quality are hard constraints), otherwise the number of
 * WARNs, otherwise PASS; N/A and PENDING do not count.
 */
import { type Verdict } from './shapes';

export type JudgeState = 'PASS' | 'WARN' | 'BLOCK';

export function judgeState(verdicts: readonly Verdict[]): { state: JudgeState; warns: number } {
  const warns = verdicts.filter((v) => v === 'WARN').length;
  if (verdicts.includes('BLOCK')) return { state: 'BLOCK', warns };
  return { state: warns > 0 ? 'WARN' : 'PASS', warns };
}
