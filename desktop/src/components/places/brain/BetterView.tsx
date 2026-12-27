/** BetterView — "is it getting better", a view of the Brain page (docs/design/2026-12-27-places.md).
 *  For now the Health page it had; what was learned is still a page of its own. */
import { lazy } from 'react';
import { OVERLAY_CHUNK } from '../../layout/overlayChunks';
import type { DispatchPrompt } from '../../layout/overlayRegistry';
import type { OverlayId } from '../../layout/overlayIds';

const HealthContent = lazy(() => OVERLAY_CHUNK.health().then((m) => ({ default: m.HealthContent })));

/** `onDispatch`, `close`: a learned unit is taken to a chat (CognitiveDistillationFlow). */
export interface BetterViewProps { onDispatch: DispatchPrompt; close: () => void; onOpen: (id: OverlayId) => void }

export function BetterView({ onOpen }: BetterViewProps) {
  return <HealthContent onOpen={onOpen} />;
}
