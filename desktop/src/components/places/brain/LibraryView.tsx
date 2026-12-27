/** LibraryView — a view of the Brain page (docs/design/2026-12-27-places.md). For now the content
 *  it had as a page of its own. */
import { lazy } from 'react';
import { OVERLAY_CHUNK } from '../../layout/overlayChunks';

const LibraryContent = lazy(() => OVERLAY_CHUNK.library().then((m) => ({ default: m.LibraryContent })));

export function LibraryView() {
  return <LibraryContent />;
}
