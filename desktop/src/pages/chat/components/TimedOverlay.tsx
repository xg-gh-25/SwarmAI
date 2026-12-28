/**
 * TimedOverlay — a run's pop-up with its own clock: only an open one ticks (a card in the
 * chat's history does not).
 *
 * Exports: TimedOverlay
 */
import type { ComponentProps } from 'react';
import { RunOverlay } from '../../../components/swarm-out/RunOverlay';
import { useNow } from '../../../hooks/useNow';

export function TimedOverlay(props: Omit<ComponentProps<typeof RunOverlay>, 'now'>) {
  return <RunOverlay {...props} now={useNow(true, 30_000)} />;
}
