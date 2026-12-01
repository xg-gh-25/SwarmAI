/**
 * overlayCrumbs — the breadcrumb a surface puts in the overlay header after its title
 * (design docs/design/2026-12-01-bots-entry.md §5A): `Bots › Inbox Bot › 等你回复`.
 *
 * OverlayHost owns the crumbs (state, cleared when another overlay opens) and provides
 * the setter; a surface calls `useOverlayCrumbs(crumbs)` with what it shows now. A
 * surface that sets none keeps the header as it was (its mode badge and title). Only the
 * labels decide when the header updates; a crumb's `onClick` should call state setters,
 * which are stable.
 *
 * @exports Crumb, OverlayCrumbsContext, useOverlayCrumbs
 */
import { createContext, useContext, useEffect, useRef } from 'react';

export interface Crumb {
  label: string;
  /** Go to this level; the last crumb (where you are) has none. */
  onClick?: () => void;
  testid?: string;
}

export const OverlayCrumbsContext = createContext<((crumbs: Crumb[] | null) => void) | null>(null);

/** Show *crumbs* after the overlay's title while the calling surface is mounted. */
export function useOverlayCrumbs(crumbs: Crumb[] | null): void {
  const set = useContext(OverlayCrumbsContext);
  const latest = useRef(crumbs);
  latest.current = crumbs;
  const key = crumbs ? `c:${crumbs.map((c) => c.label).join('\u0000')}` : '';
  useEffect(() => { set?.(latest.current); }, [set, key]);
  useEffect(() => () => set?.(null), [set]);
}
