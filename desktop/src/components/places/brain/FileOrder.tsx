/**
 * FileOrder — says which documents ↑ and ↓ walk while it is on the page (usePageFileOrder).
 * What takes the page's place (the search) says its own: a view renders this only beside the
 * list it stands for, never above both, or the one that leaves would clear the other's.
 *
 * @exports FileOrder
 */
import type { PageFile } from '../pageFiles';
import { usePageFileOrder } from '../PageCanvas';

export function FileOrder({ files }: { files: PageFile[] }) {
  usePageFileOrder(files);
  return null;
}
