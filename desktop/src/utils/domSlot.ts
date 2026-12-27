/**
 * domSlot — a place in the page one component leaves open for another, elsewhere in the
 * tree, to fill by a portal.
 *
 * The owner renders `<div ref={slot.ref} />`; the filler reads `slot.use()` (the element,
 * or null while there is none) and portals into it, or renders in its own place when there
 * is none. The filler keeps its state and its data; only where it is drawn moves. Used
 * where a page's own controls belong in a header that another component owns.
 *
 * @exports DomSlot, createDomSlot
 */
import { useSyncExternalStore } from 'react';

export interface DomSlot {
  /** For the owner's element. */
  ref: (el: HTMLElement | null) => void;
  /** The element now, for the filler. */
  use: () => HTMLElement | null;
}

export function createDomSlot(): DomSlot {
  let el: HTMLElement | null = null;
  const listeners = new Set<() => void>();
  const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; };
  const get = () => el;
  return {
    ref: (next) => { if (next !== el) { el = next; listeners.forEach((l) => l()); } },
    // a hook: called unconditionally by the component that uses the slot
    use: () => useSyncExternalStore(subscribe, get, get),
  };
}
