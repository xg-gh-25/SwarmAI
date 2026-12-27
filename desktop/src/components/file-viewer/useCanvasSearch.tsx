/**
 * useCanvasSearch — the Canvas header's search: its button, its panel, and what they read.
 *
 * - This chat's outputs are the Canvas list's rows. The earlier ones are the Outputs page's own
 *   list (GET /artifacts/products, one cached read for both), searched by its own rule
 *   (layout/outcomes `fileMatches`): with nothing typed the newest things Swarm made, typed
 *   every file of the workspace, never one this chat already lists.
 * - Opening goes through `swarm:open-file`: an earlier output shows as a file being looked at
 *   (the Browsing row) and is not added to this chat's outputs.
 * - It is open for one view: another chat tab, another Canvas tab or a folded Canvas closes it.
 *   Escape, the button and an opened file close it and give the focus back to the button.
 * - A Hive's session has no search: its files are on the Hive, not on this machine.
 *
 * @exports useCanvasSearch, EARLIER_SHOWN
 */
import { useCallback, useContext, useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react';
import { QueryClientContext, type QueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { CanvasOutputSearch, type EarlierHits, type OutputHit } from './CanvasOutputSearch';
import { clockOf } from './CanvasOutputRail';
import { orderOutputs, outputRowOpenDetail } from '../../hooks/railSsot';
import { useEscape } from '../../hooks/useLayer';
import type { GroupedReferencedFiles } from '../../hooks/useReferencedFiles';
import { isHiveTab } from '../../pages/chat/swarmOut';
import { isRemote } from '../../services/remoteSession';
import type { Product } from '../../services/radar';
import { OPEN_FILE_EVENT } from '../common/MarkdownRenderer';
import { byNewest, dayKey, dayName, fileMatches, madeIn, nameFiles } from '../layout/outcomes';
import { overlayQuery } from '../layout/overlayQueries';

/** How many earlier outputs are listed; past it the list says how many there are. */
export const EARLIER_SHOWN = 50;

/** The Outputs page's list: asked again when it is older than the page allows, or empty (the
 *  first fill of a new workspace runs behind the first read). A failed read of a list we
 *  already hold keeps it, as the page does. */
async function readProducts(client: QueryClient): Promise<Product[]> {
  const options = overlayQuery.artifactsProducts();
  const held = client.getQueryData<Product[]>(options.queryKey);
  try {
    return await client.fetchQuery({ ...options, staleTime: held?.length ? options.staleTime : 0 });
  } catch (e) {
    if (held?.length) return held;
    throw e;
  }
}

export function useCanvasSearch({ files, tabId, canvasTab, visible, sessionId }: {
  files: GroupedReferencedFiles;
  tabId: string | undefined;
  canvasTab: string;
  /** the full panel is on screen (not folded to its strip) */
  visible: boolean;
  sessionId?: string | null;
}): { button: ReactNode; panel: ReactNode; /** closes it, focus untouched */ dismiss: () => void } {
  const { t, i18n } = useTranslation();
  const client = useContext(QueryClientContext);
  const id = useId();
  const button = useRef<HTMLButtonElement>(null);
  const area = useRef<HTMLDivElement>(null);
  const available = !!client && visible && tabId !== undefined && !isHiveTab(tabId) && !isRemote(sessionId);
  // open for one view only (see the header); compared while rendering, so no frame shows it
  // elsewhere. Not the session: a new chat gets its id while the person may be typing here
  const view = `${tabId}|${canvasTab}`;
  const [openFor, setOpenFor] = useState<string | null>(null);
  const open = available && openFor === view;
  useEffect(() => { if (!open) setOpenFor(null); }, [open, view]);
  const close = useCallback(() => {
    setOpenFor(null);
    // someone typing elsewhere (the chat box) keeps the focus; <body> is where a pressed
    // button leaves it in WebKit
    const at = document.activeElement;
    if (!at || at === document.body || area.current?.contains(at)) button.current?.focus();
  }, []);
  const dismiss = useCallback(() => setOpenFor(null), []);
  useEscape(open, close, area);

  const rows = useMemo(() => orderOutputs(files), [files]);
  const named = useMemo(() => {
    const names = nameFiles(rows);
    return rows.map((file, i) => ({ file, ...names[i] }));
  }, [rows]);

  const own = useCallback((query: string): OutputHit[] => named
    .filter(({ file }) => !file.deleted && fileMatches(file, query))
    .map(({ file, name, apart }) => ({ key: `own:${file.path}`, name, path: file.path, apart, when: clockOf(file.firstSeen) })), [named]);

  const leftOut = useMemo(() => rows.map((f) => f.path).sort().join('\n'), [rows]);
  const earlier = useCallback(async (query: string): Promise<EarlierHits> => {
    const mine = new Set(rows.map((f) => f.path));
    const all = (await readProducts(client!)).filter((p) => !mine.has(p.path)
      && (query ? fileMatches(p, query) : p.role === 'Deliverables')).sort(byNewest);
    const listed = all.slice(0, EARLIER_SHOWN);
    // Files of one name from different places are told apart by the place; the folder is
    // said only for two of one place, so each place is named by itself.
    const byPlace = new Map<string, Product[]>();
    for (const p of listed) {
      const made = madeIn(p.path);
      const brain = made.brain ?? t('ui.ArtifactsOverlay.general');
      const place = made.run ? t('ui.ArtifactsOverlay.fromHive', { brain }) : brain;
      byPlace.set(place, [...(byPlace.get(place) ?? []), p]);
    }
    const said = new Map([...byPlace].flatMap(([place, ps]) => {
      const names = nameFiles(ps);
      return ps.map((p, i) => [p, { ...names[i], where: place }] as const);
    }));
    const now = Date.now();
    return {
      total: all.length,
      hits: listed.map((p) => ({ key: p.path, path: p.path, ...said.get(p)!, when: dayName(dayKey(p.lastTouched), now, t, i18n.language) })),
    };
  }, [client, rows, t, i18n.language]);

  const onOpen = useCallback((hit: OutputHit) => {
    const row = rows.find((f) => `own:${f.path}` === hit.key);
    document.dispatchEvent(new CustomEvent(OPEN_FILE_EVENT, { detail: {
      ...(row ? outputRowOpenDetail(row.path, row.change, row.absolutePath, row.baseRef, row.sessionId) : outputRowOpenDetail(hit.path, undefined)),
      tabId,
    } }));
    close();
  }, [rows, tabId, close]);

  const label = t('ui.CanvasOutputSearch.open');
  return {
    dismiss,
    button: available ? (
      <button ref={button} type="button" onClick={() => (open ? close() : setOpenFor(view))}
        className={`icon-btn focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--color-text)] hover:bg-[var(--color-hover)] hover:text-[var(--color-text)] transition-colors ${open ? 'bg-[var(--color-hover)] text-[var(--color-text)]' : 'text-[var(--color-text-muted)]'}`}
        title={label} aria-label={label} aria-expanded={open} aria-controls={open ? id : undefined} data-testid="canvas-search-button">
        <span aria-hidden className="material-symbols-outlined icon-sm">search</span>
      </button>
    ) : null,
    panel: open ? (
      <div ref={area}>
        <CanvasOutputSearch id={id} own={own} earlier={earlier} leftOut={leftOut} onOpen={onOpen} onClose={close} />
      </div>
    ) : null,
  };
}
