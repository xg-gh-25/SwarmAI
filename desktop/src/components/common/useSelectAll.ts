/**
 * useSelectAll — select all in a view that is one part of the app: all of the view, and nothing
 * round it. The browser's own takes every word of the window, the navigation and the chat too.
 *
 * It answers the command and not the key, so the menu's "Select All" does the same. The browser
 * says of it that a selection starts on the page itself; in a text field it starts there, which
 * is left alone.
 *
 * What is selected is the box and not what is in it now: blocks that come on the page while one
 * scrolls (longMarkdown) are selected as well, and a click ends it like any selection.
 *
 * @exports useSelectAll, isAllOf
 */
import { useEffect, type RefObject } from 'react';

/** Whether *range* is what select all made of *box*. */
export const isAllOf = (range: AbstractRange, box: Node | null): boolean => !!box && range.startContainer === box && range.endContainer === box;

/** *box*: what is selected, when the focus is in *owner* or the selection in the box. */
export function useSelectAll(box: RefObject<HTMLElement | null>, owner: RefObject<HTMLElement | null>, on: boolean): void {
  useEffect(() => {
    if (!on) return undefined;
    const onStart = (e: Event) => {
      const el = box.current;
      const sel = window.getSelection();
      if (!el || !sel || e.defaultPrevented || (e.target !== document.body && e.target !== document.documentElement)) return;
      // the focus says which part is meant; a caret that was left here does not, words that are selected do
      const at = document.activeElement;
      const nowhere = !at || at === document.body;
      if (!owner.current?.contains(at) && !(el.contains(sel.anchorNode) && (nowhere || !sel.isCollapsed))) return;
      e.preventDefault();
      const range = document.createRange();
      range.selectNodeContents(el);
      sel.removeAllRanges();
      sel.addRange(range);
    };
    document.addEventListener('selectstart', onStart);
    return () => document.removeEventListener('selectstart', onStart);
  }, [box, owner, on]);
}
