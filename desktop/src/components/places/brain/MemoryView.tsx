/** MemoryView — a view of the Brain page (docs/design/2026-12-27-places.md). For now the content
 *  it had as a page of its own. */
import { lazy } from 'react';
import { OVERLAY_CHUNK } from '../../layout/overlayChunks';

const CMBrainContent = lazy(() => OVERLAY_CHUNK.context().then((m) => ({ default: m.CMBrainContent })));

export function MemoryView() {
  return <CMBrainContent />;
}
