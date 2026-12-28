/**
 * Autonomy Judge rules (pure): a pipeline run's state on its record.
 * The state is the worst verdict, not an average — any BLOCK makes the run
 * BLOCK (Run Isolation and Quality are hard constraints), otherwise the number of
 * WARNs, otherwise PASS; N/A and PENDING do not count.
 */
import { type Verdict } from './shapes';

export type JudgeState = 'PASS' | 'WARN' | 'BLOCK';

export function judgeState(verdicts: readonly Verdict[]): JudgeState {
  return verdicts.includes('BLOCK') ? 'BLOCK' : verdicts.includes('WARN') ? 'WARN' : 'PASS';
}
