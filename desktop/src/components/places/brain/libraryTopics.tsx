/** libraryTopics — the whole library by topic, as the folders it is kept in: the live tree of
 *  `Knowledge/` (layout/LibraryTree), a file opening beside the page.
 *
 *  @exports LibraryTopics */
import { useMemo, useState } from 'react';
import { LibraryTree } from '../../layout/LibraryTree';
import { usePageCanvas } from '../PageCanvas';
import { useMore, type More } from './betterParts';

export function LibraryTopics({ more }: { more: More }) {
  const { file, open } = usePageCanvas();
  const [paths, setPaths] = useState<string[]>([]);
  useMore(more, useMemo(() => paths.map((path) => ({ path })), [paths]));
  return (
    <div className="bv-tree bv-pad" data-testid="library-topics">
      <LibraryTree onFileOpen={(path) => open({ path })} openPath={file?.path} onListed={setPaths} />
    </div>
  );
}
