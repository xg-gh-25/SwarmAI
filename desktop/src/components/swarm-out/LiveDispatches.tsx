/**
 * The Swarm Out run card's shared parts (design docs/design/2026-10-28-swarm-out-run-results.md):
 * ``Stats`` (a run's facts as cells, on its cost
 * record, ./RunRecord; styles: run/run.css).
 * The Swarm Out run view itself is RunBoard.
 *
 * Status colours follow ./tone (green done or free, blue running, amber needs you or
 * did not finish, red failed, grey unknown): only the dot and the status word are
 * coloured. Labels come from the locale files (swarmOut.*); everything a Hive wrote is
 * data, never translated, and shown as plain text.
 */

import { type RunStat } from './live';
import { TONE_VAR } from './tone';

/** The card's facts as cells (label over value), wrapping to as many columns as fit; a
 *  strong cell (the total cost, the billed tokens) reads a size up. */
export function Stats({ stats, testId = 'swarm-out-run-numbers', min = 104 }: { stats: RunStat[]; testId?: string; min?: number }) {
  return (
    <dl className="rp-figures" style={{ gridTemplateColumns: `repeat(auto-fill, minmax(${min}px, 1fr))` }} data-testid={testId}>
      {stats.map((x) => (
        <div key={x.key} title={x.title} data-testid={`swarm-out-stat-${x.key}`}>
          <dt>{x.label}</dt>
          <dd data-strong={x.strong || undefined} style={x.tone ? { color: TONE_VAR[x.tone] } : undefined}>{x.value}</dd>
          {x.sub && <dd style={x.tone ? { color: TONE_VAR[x.tone] } : undefined}>{x.sub}</dd>}
        </div>
      ))}
    </dl>
  );
}
