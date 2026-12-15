/**
 * The Swarm Out run card's shared parts (design docs/design/2026-10-28-swarm-out-run-results.md):
 * ``Dot`` (a status dot in a tone), ``Stats`` (a run's facts as cells, read by the run's
 * big card, RunOverlay) and ``RunTitle`` (a title that opens the run's Hive session).
 * The Swarm Out run view itself is RunBoard.
 *
 * Status colours follow ./tone (green done or free, blue running, amber needs you or
 * did not finish, red failed, grey unknown): only the dot and the status word are
 * coloured. Labels come from the locale files (swarmOut.*); everything a Hive wrote is
 * data, never translated, and shown as plain text.
 */

import { type RunStat } from './live';
import { dotStyle, TONE_VAR, type Tone } from './tone';


/** A small status dot in a tone (./tone). */
export function Dot({ tone, className = '' }: { tone: Tone; className?: string }) {
  return <span aria-hidden className={`inline-block w-[7px] h-[7px] rounded-full flex-shrink-0 ${className}`} style={dotStyle(tone)} data-tone={tone} />;
}

/** The card's facts as cells (label over value), wrapping to as many columns as fit; a
 *  strong cell (the total cost, the billed tokens) reads a size up. */
export function Stats({ stats, testId = 'swarm-out-run-numbers', min = 104 }: { stats: RunStat[]; testId?: string; min?: number }) {
  return (
    <dl className="mt-2 mb-0 grid gap-x-3 gap-y-1.5 pt-2 border-t border-[var(--color-border)]"
      style={{ gridTemplateColumns: `repeat(auto-fill, minmax(${min}px, 1fr))` }} data-testid={testId}>
      {stats.map((x) => (
        <div key={x.key} className="min-w-0" title={x.title} data-testid={`swarm-out-stat-${x.key}`}>
          <dt className="text-[10.5px] text-[var(--color-text-dim)] truncate">{x.label}</dt>
          <dd className={`m-0 tabular-nums truncate ${x.strong ? 'text-[14px] font-semibold' : 'text-[12.5px]'}`}
            style={x.tone ? { color: TONE_VAR[x.tone] } : undefined}>{x.value}</dd>
          {x.sub && <dd className="m-0 text-[10.5px] truncate" style={{ color: TONE_VAR[x.tone ?? 'unknown'] }}>{x.sub}</dd>}
        </div>
      ))}
    </dl>
  );
}
