/**
 * FileWalk — the files of the shown pane in the order they are listed: ↑ and ↓ open the one
 * before or after the file beside the page. Rendered by the shown pane only, because a hidden
 * one stays mounted.
 *
 * @exports FileWalk
 */
import { useMemo } from 'react';
import { usePageFileOrder } from '../places/PageCanvas';

export function FileWalk({ paths }: { paths: string[] }) {
  usePageFileOrder(useMemo(() => paths.map((path) => ({ path })), [paths]));
  return null;
}
