/**
 * useBeside — the file of an outcome beside the page: what is said about it, and what a click
 * on a card does.
 *
 * An opened file carries its outcome's name, its other files, the line under its name (About)
 * and the way to its chat. All of it is worked out again here whenever another file is open or
 * its outcome changed, so it is the same whichever way it was opened: a card, ↑ and ↓, a link
 * in a report, a row in Settings, or the last time this page was here. The chat's name comes a
 * moment later.
 *
 * By folder a file keeps its own name: there the person looks at files.
 *
 * @exports useBeside
 */
import { useCallback, useEffect, useMemo, useRef } from 'react';
import type { Product } from '../../../services/radar';
import { usePageCanvas } from '../PageCanvas';
import { pageFiles, usePageFile, type PageFile } from '../pageFiles';
import { About } from './About';
import { useMaker } from './chat';
import { outcomeOf, partsOf, type Made } from './model';

export function useBeside({ made, rows, folders, goToChat }: {
  made: Made[]; rows: Product[]; folders: boolean; goToChat: (o: Made, file?: string) => void;
}) {
  const { file, open, close } = usePageCanvas();
  const { side } = usePageFile('outputs');
  const path = file?.path ?? null;

  /** `at`: one of its files; a page of a deck is listed among them while it is open */
  const fileOf = useCallback((o: Made, at: string): PageFile => {
    const show = (p: string) => pageFiles.open('outputs', fileOf(o, p));
    return { path: at, title: o.title, parts: partsOf(o, at), about: <About key={o.key} o={o} onFile={show} onChat={() => goToChat(o, at)} /> };
  }, [goToChat]);

  const its = useMemo(() => (path ? outcomeOf(path, made, rows) : undefined), [path, made, rows]);
  const { name } = useMaker(its);
  // said again when it says something else, not whenever the list was read again
  const says = useMemo(() => (its ? JSON.stringify(its) : ''), [its]);
  const latest = useRef(its);
  latest.current = its;
  useEffect(() => {
    const o = latest.current;
    if (!path || (!o && !folders)) return;
    const { title, parts, about } = o && !folders ? fileOf(o, path) : { title: undefined, parts: undefined, about: undefined };
    pageFiles.say('outputs', path, { title, parts, about, from: o && name ? { label: name, open: () => goToChat(o, path) } : undefined });
  }, [path, says, name, folders, fileOf, goToChat]);

  /** A card is a switch: with any of its files open it closes that. */
  const toggle = useCallback((o: Made) => {
    if (!o.opens) return;
    const cur = pageFiles.of('outputs');
    if (cur.file && cur.side !== 'folded' && outcomeOf(cur.file.path, made, rows)?.key === o.key) close(); else open(fileOf(o, o.opens));
  }, [open, close, fileOf, made, rows]);
  const toggleFile = useCallback((p: Product) => {
    const o = outcomeOf(p.path, made, rows);
    if (!o) return;
    // a line is a switch for its own file: another file of the same outcome is gone to
    if (pageFiles.of('outputs').file?.path === p.path) open(fileOf(o, p.path)); else pageFiles.open('outputs', fileOf(o, p.path));
  }, [open, fileOf, made, rows]);

  return { path, openKey: its?.key ?? null, side: file ? side : null, fileOf, toggle, toggleFile, close };
}
