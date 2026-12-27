/**
 * RowMenu — the menu of a row in a repository's tree, drawn over the window. It takes the focus, ↑ ↓ walk it, Escape
 * and Tab close it; it stays inside the window. `onClose(true)`: the person is done with it by
 * the keyboard or by choosing, so the focus goes back to the tree.
 *
 * @exports RowMenu
 */
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useEscape } from '../../hooks/useLayer';

export function RowMenu({ x, y, label, items, onClose }: {
  x: number; y: number; label: string; items: Array<{ key: string; label: string; onSelect: () => void }>; onClose: (back: boolean) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [at, setAt] = useState({ left: x, top: y });
  useLayoutEffect(() => {
    const box = ref.current?.getBoundingClientRect();
    if (box) setAt({ left: Math.max(8, Math.min(x, window.innerWidth - box.width - 8)), top: Math.max(8, Math.min(y, window.innerHeight - box.height - 8)) });
    ref.current?.querySelector('button')?.focus();
  }, [x, y]);
  useEffect(() => {
    const off = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) onClose(false); };
    window.addEventListener('mousedown', off);
    return () => window.removeEventListener('mousedown', off);
  }, [onClose]);
  useEscape(true, () => onClose(true), ref);
  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Tab') { e.preventDefault(); onClose(true); return; }
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    e.preventDefault();
    const all = [...(ref.current?.querySelectorAll('button') ?? [])];
    const now = all.indexOf(document.activeElement as HTMLButtonElement);
    all[(now + (e.key === 'ArrowDown' ? 1 : all.length - 1)) % all.length]?.focus();
  };
  return createPortal(
    <div ref={ref} role="menu" aria-label={label} style={at} onKeyDown={onKeyDown}
      className="fixed z-50 min-w-[160px] py-1 rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] shadow-lg text-small">
      {items.map((i) => (
        <button key={i.key} type="button" role="menuitem" className="w-full text-left px-3 py-1.5 hover:bg-[var(--color-hover)] focus-visible:bg-[var(--color-hover)]"
          onClick={() => { onClose(true); i.onSelect(); }}>{i.label}</button>
      ))}
    </div>, document.body);
}
