/**
 * betterParts — the small pieces the three views of the Brain page share (MemoryView,
 * LibraryView, BetterView). Styles: ./views.css (`bv-`).
 *
 * - `Split`      one bar in parts, each with its colour (a hue of the look, or a tint) and size
 * - `Legend`     what the colours of a bar mean, each with its number
 * - `Choice`     one of a few, each with how many it holds
 * - `Unfold`     the rest of a list, or a part folded away: a chevron that turns
 * - `NumberRow`  a row that ends in its number, a bar before it when it is one of several
 * - `useListed`  the files the page lists, for ↑ ↓ : the page's own, then those of each list
 *                that is open under it (it hands them to `more` with `useMore`)
 * - `useWords`   a search field's words, and the same a moment after the typing stopped
 * - `toast`      the app's own confirmation line
 * - `errorText`  what the server said about a refused request
 *
 * @exports Split, Legend, Part, Choice, Unfold, NumberRow, useListed, useMore, More, useWords, toast, errorText
 */
import './views.css';
import { useCallback, useEffect, useId, useMemo, useState, type ReactNode } from 'react';
import { isApiError } from '../../../services/api';
import { Chevron, Go, type Hue } from '../../look';
import { usePageFileOrder } from '../PageCanvas';
import type { PageFile } from '../pageFiles';

export interface Part { key: string; size: number; hue?: Hue; tint?: string; label?: string; value?: ReactNode }
const colour = (p: Part) => p.tint ?? 'var(--h)';

/** `of`: what the whole bar stands for, when the parts do not fill it. */
export function Split({ parts, of, label, tick, thin, testid }: {
  parts: Part[]; of?: number; label?: string; tick?: number; thin?: boolean; testid?: string;
}) {
  const total = Math.max(of ?? 0, parts.reduce((n, p) => n + p.size, 0)) || 1;
  return (
    <span className="bv-split" data-thin={thin || undefined} role={label ? 'img' : undefined} aria-label={label} aria-hidden={label ? undefined : true} data-testid={testid}>
      <span>{parts.filter((p) => p.size > 0).map((p) => <i key={p.key} data-part={p.key} data-hue={p.hue} style={{ width: `${(p.size / total) * 100}%`, background: colour(p) }} />)}</span>
      {tick != null && <em style={{ left: `${tick * 100}%` }} />}
    </span>
  );
}

export function Legend({ parts, testid }: { parts: Part[]; testid?: string }) {
  return (
    <div className="bv-legend" data-testid={testid}>
      {parts.map((p) => (
        <span key={p.key} data-testid={testid ? `${testid}-${p.key}` : undefined}>
          <i aria-hidden data-hue={p.hue} style={{ background: colour(p) }} />{p.label}{p.value != null && <> <b>{p.value}</b></>}</span>
      ))}
    </div>
  );
}

/** `group`: the testid of the whole, when it is not the one its items start with. */
export function Choice<K extends string>({ value, onChange, items, label, testid, group = testid, disabled }: {
  value: K | null; onChange: (k: K) => void; label: string; testid: string; group?: string; disabled?: boolean;
  items: Array<{ key: K; label: string; n?: number; hue?: Hue }>;
}) {
  return (
    <div className="lk-seg bv-choice" role="group" aria-label={label} data-testid={group}>
      {items.map((x) => (
        <button key={x.key} type="button" aria-pressed={x.key === value} disabled={disabled} data-testid={`${testid}-${x.key}`} onClick={() => onChange(x.key)}>
          {x.label}{x.n != null && <>{' '}<span className="lk-count" data-hue={x.hue}>{x.n.toLocaleString()}</span></>}</button>
      ))}
    </div>
  );
}

/** `open` absent: it brings more of a list and stays as it is. */
export function Unfold({ open, onClick, children, disabled, testid }: { open?: boolean; onClick: () => void; children: ReactNode; disabled?: boolean; testid: string }) {
  return <Go down aria-expanded={open} disabled={disabled} onClick={onClick} data-testid={testid}>{children}</Go>;
}

/** `on`: it is chosen (a row that only leads somewhere has none). */
export function NumberRow({ title, side, bar, n, on, onClick, testid, sideTestid }: {
  title: ReactNode; side?: ReactNode; bar?: ReactNode; n: ReactNode; on?: boolean; onClick: () => void; testid: string; sideTestid?: string;
}) {
  return (
    <button type="button" className="lk-row bv-num text-left" data-bar={bar ? true : undefined} data-open={on || undefined} aria-pressed={on} onClick={onClick} data-testid={testid}>
      <span className="lk-say"><span>{title}</span>{side && <small data-testid={sideTestid}>{side}</small>}</span>
      {bar}<b>{n}</b><Chevron />
    </button>
  );
}

export type More = (list: string, files: PageFile[]) => void;

const sameFiles = (a: PageFile[] | undefined, b: PageFile[]) => a?.length === b.length && a.every((f, i) => f.path === b[i].path);

export function useListed(files: PageFile[]): More {
  const [more, setMore] = useState<Record<string, PageFile[]>>({});
  // a file listed twice (two passages found in it) is one stop for ↑ ↓
  usePageFileOrder(useMemo(() => [...new Map([...files, ...Object.values(more).flat()].map((f) => [f.path, f])).values()], [files, more]));
  // the same files in a new array are no change: a list built while rendering must not render again
  return useCallback((list, next) => setMore((was) => (sameFiles(was[list] ?? [], next) ? was : { ...was, [list]: next })), []);
}

/** In a list that comes and goes (a quiet one, what a search found): its files, for as long
 *  as it is there. */
export function useMore(more: More, files: PageFile[]): void {
  const list = useId();
  useEffect(() => { more(list, files); }, [more, list, files]);
  useEffect(() => () => more(list, []), [more, list]);
}

export function useWords(ms = 250): { typed: string; words: string; setTyped: (v: string) => void; waiting: boolean } {
  const [typed, set] = useState('');
  const [late, setLate] = useState('');
  const now = typed.trim();
  useEffect(() => {
    const id = setTimeout(() => setLate(now), now ? ms : 0);
    return () => clearTimeout(id);
  }, [now, ms]);
  const setTyped = useCallback((v: string) => set(v), []);
  return { typed, setTyped, words: now ? late : '', waiting: now !== late };
}

export const toast = (message: string, severity: 'info' | 'warning' = 'info') =>
  document.dispatchEvent(new CustomEvent('swarm:toast', { detail: { message, severity } }));

export function errorText(e: unknown): string {
  if (isApiError(e)) return e.response.detail || e.message;
  return (e as { message?: string })?.message ?? String(e);
}
