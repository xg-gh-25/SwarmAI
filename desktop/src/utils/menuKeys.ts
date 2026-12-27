/**
 * menuKeys — the arrow keys of a `role="menu"`: up and down go round its items, Home and End
 * to the first and the last. Enter and Space choose the focused item (it is a button), Escape
 * belongs to the layer stack (hooks/useLayer).
 *
 * @exports menuItems, moveInMenu
 */
import type { KeyboardEvent } from 'react';

export const menuItems = (root: HTMLElement | null): HTMLElement[] =>
  Array.from(root?.querySelectorAll<HTMLElement>('[role="menuitem"]:not(:disabled)') ?? []);

/** Moves the focus among `items` for a navigation key and marks it handled. */
export function moveInMenu(e: KeyboardEvent, items: HTMLElement[]): void {
  const n = items.length;
  const i = items.indexOf(document.activeElement as HTMLElement);
  const next = e.key === 'ArrowDown' ? (i + 1) % n : e.key === 'ArrowUp' ? (i - 1 + n) % n
    : e.key === 'Home' ? 0 : e.key === 'End' ? n - 1 : -1;
  if (next < 0 || !n) return;
  e.preventDefault();
  items[next]?.focus();
}
