/**
 * RefRunCard — the big card of a dispatch an id in a reply names (RefName), opened the way
 * a plan card's package is: RunOverlay on the shared runs poll. AssistantMessageView loads it
 * on the first click (it brings the Swarm Out panel's modules) and holds it. A run that poll does not
 * have yet is asked for once; one it still does not list (or a daemon that does not
 * answer) opens Swarm Out instead, so a click never does nothing. `onShown`: the card is on
 * the screen. A run that leaves the answer while its card is open only closes the card.
 *
 * @exports RefRunCard
 */
import { useEffect, useRef } from 'react';
import { getOverlayCtxBridge } from '../../../components/layout/overlayRegistry';
import { reloadRuns, useSharedRuns } from '../../../components/swarm-out/runsPoll';
import { TimedOverlay } from './TimedOverlay';

const WAIT_MS = 8_000;

export function RefRunCard({ dispatchId, onShown, onClose }: { dispatchId: string; onShown: () => void; onClose: () => void }) {
  const { data, failed } = useSharedRuns(true);
  const first = useRef(data);
  const failedBefore = useRef(failed);     // a poll that failed before the click says nothing of now
  const listed = !!data?.runs.some((r) => r.dispatch_id === dispatchId);
  const shown = useRef(false);
  const leave = useRef(() => {});
  leave.current = () => { if (!shown.current) getOverlayCtxBridge().showSwarmOut?.(); onClose(); };
  useEffect(() => {
    if (listed) { shown.current = true; onShown(); return undefined; }
    if (!failed) failedBefore.current = false;
    if ((failed && !failedBefore.current) || (data && data !== first.current)) { leave.current(); return undefined; }
    if (data || failed) reloadRuns();       // an answer older than the dispatch, or none
    const timer = setTimeout(() => leave.current(), WAIT_MS);
    return () => clearTimeout(timer);
  }, [listed, data, failed, onShown]);
  if (!data || !listed) return null;
  return (
    <TimedOverlay runs={data.runs} asks={data.asks ?? []} answered={data.answered ?? []} order={[dispatchId]} walk="runs"
      id={dispatchId} onSelect={() => undefined} onSettled={() => undefined} onClose={onClose} onReload={reloadRuns} />
  );
}
